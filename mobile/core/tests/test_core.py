"""Tests the shared library against the private desktop of ../../tools/test-desktop.sh.

    python3 -m unittest discover mobile/core/tests

Environment: FARVIEW_LIBRARY (libfarview.so), FARVIEW_DESKTOP (its folder), FARVIEW_PORT.
"""

import base64
import json
import os
import pty
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BUILD = ROOT / "mobile/.build"
os.environ.setdefault("FARVIEW_LIBRARY", str(BUILD / "core/libfarview.so"))
sys.path.insert(0, str(ROOT))

from farview import session as farview  # noqa: E402
from farview.session import (  # noqa: E402
    CERTIFICATE_REFUSED,
    CLOSED,
    LEFT,
    LOGIN_REFUSED,
    MIDDLE,
    RIGHT,
    UNREACHABLE,
)

DESKTOP = Path(os.environ.get("FARVIEW_DESKTOP", BUILD / "desktop"))
PORT = int(os.environ.get("FARVIEW_PORT", 3390))
KEYBOARD = "br"  # the default of test-desktop.sh
ESCAPE, CONTROL, KEY_A, KEY_C, KEY_V, BACKSPACE = 0x01, 0x1D, 0x1E, 0x2E, 0x2F, 0x0E


def password_of_desktop() -> str:
    return (DESKTOP / "password").read_text().strip()


class Session(farview.Session):
    def __init__(
        self, port: int = PORT, password: "str | None" = None, accept: bool = True
    ) -> None:
        self.fingerprints: list = []

        def trust(fingerprint: str) -> bool:
            self.fingerprints.append(fingerprint)
            return accept

        if password is None:
            password = password_of_desktop()
        super().__init__("127.0.0.1", port, "test", password, KEYBOARD, trust)

    def pixel(self, x: int, y: int) -> tuple:
        start = (y * self.size[0] + x) * 4
        return tuple(self.pixels[start : start + 3])

    def is_red(self, x: int, y: int) -> bool:
        """Nearly, because the picture is compressed with some loss."""
        red, green, blue = self.pixel(x, y)
        return red > 240 and green < 15 and blue < 15

    def tap(self, scancode: int) -> None:
        self.library.fv_key(self.handle, scancode, True)
        self.library.fv_key(self.handle, scancode, False)

    def shortcut(self, scancode: int) -> None:
        self.library.fv_key(self.handle, CONTROL, True)
        self.tap(scancode)
        self.library.fv_key(self.handle, CONTROL, False)


def desktop() -> dict:
    return json.loads((DESKTOP / "app.json").read_text())


def eventually(value: object, seconds: float = 8) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if value():
            return True
        time.sleep(0.05)
    return False


class RefusedTest(unittest.TestCase):
    def ends_with(self, reason: int, **options: object) -> Session:
        session = Session(**options)
        self.addCleanup(session.close)
        self.assertTrue(session.wait(lambda: session.end is not None))
        self.assertEqual(session.end, reason)
        self.assertEqual(session.size, (0, 0))
        return session

    def test_says_when_nothing_answers(self) -> None:
        self.ends_with(UNREACHABLE, port=1)

    def test_says_when_the_password_is_wrong(self) -> None:
        self.ends_with(LOGIN_REFUSED, password="wrong")

    def test_asks_about_the_certificate_first(self) -> None:
        session = self.ends_with(CERTIFICATE_REFUSED, accept=False)
        shown = subprocess.run(
            ["openssl", "x509", "-noout", "-fingerprint", "-sha256", "-in", DESKTOP / "tls.crt"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        self.assertEqual(session.fingerprints, [shown.split("=")[1].strip().lower()])

    def test_closes_at_once_while_still_connecting(self) -> None:
        # Accepts the connection and then says nothing, like a computer falling asleep.
        with socket.create_server(("127.0.0.1", 0)) as silent:
            session = Session(port=silent.getsockname()[1])
            time.sleep(0.3)
            started = time.monotonic()
            session.close()
            self.assertLess(time.monotonic() - started, 2)
            self.assertEqual(session.end, CLOSED)


class BusyTest(unittest.TestCase):
    def test_connects_right_after_another_connection(self) -> None:
        """GNOME refuses that for a moment, and apps look whether a computer answers first."""
        for _ in range(2):
            socket.create_connection(("127.0.0.1", PORT), 3).close()
            session = Session()
            connected = session.wait(lambda: session.size[0] or session.end is not None)
            end = session.end
            session.close()
            self.assertTrue(connected)
            self.assertIsNone(end)


def ready_desktop() -> Session:
    """Opens a session and waits until the desktop, which may have just started, takes keys."""
    session = Session()

    def shown() -> bool:
        return bool(session.size[0]) and session.is_red(1200, 150)

    for _ in range(6):
        if session.wait(shown, 4):
            break
        session.tap(ESCAPE)  # a desktop that has just started shows its overview
    if not shown():
        session.close()
        raise AssertionError(f"no picture: {session.size}, ended {session.end}")
    # A desktop that has just started drops keys until its input method is up.
    deadline = time.monotonic() + 30
    while not desktop()["text"] and time.monotonic() < deadline:
        session.tap(KEY_A)
        time.sleep(0.5)
    return session


class DesktopTest(unittest.TestCase):
    session: Session

    @classmethod
    def setUpClass(cls) -> None:
        cls.session = ready_desktop()

    @classmethod
    def tearDownClass(cls) -> None:
        started = time.monotonic()
        cls.session.close()
        assert time.monotonic() - started < 3, "closing took too long"
        assert cls.session.end == CLOSED, cls.session.end

    def click(self, button: int, x: int, y: int) -> None:
        self.session.library.fv_press(self.session.handle, button, True, x, y)
        self.session.library.fv_press(self.session.handle, button, False, x, y)

    def clear(self) -> None:
        self.click(LEFT, 400, 500)
        self.session.shortcut(KEY_A)
        self.session.tap(BACKSPACE)
        self.assertTrue(eventually(lambda: desktop()["text"] == ""), desktop()["text"])

    def test_shows_the_picture_in_the_right_colours_and_size(self) -> None:
        self.assertEqual(self.session.size, (1280, 800))
        self.assertTrue(self.session.is_red(1200, 150), self.session.pixel(1200, 150))
        self.assertGreater(min(self.session.pixel(640, 600)), 240)

    def test_clicks_where_it_should_with_the_right_button(self) -> None:
        for button, x, y in ((LEFT, 300, 60), (MIDDLE, 900, 120), (RIGHT, 1100, 30)):
            before = len(desktop()["clicks"])
            self.click(button, x, y)
            self.assertTrue(eventually(lambda: len(desktop()["clicks"]) > before))
            got = desktop()["clicks"][-1]
            self.assertEqual(got[0], button)
            self.assertAlmostEqual(got[1], x, delta=1)
            self.assertAlmostEqual(got[2], y, delta=1)

    def test_scrolls(self) -> None:
        before = desktop()["scroll"]
        self.session.library.fv_move(self.session.handle, 640, 100)
        self.session.library.fv_scroll(self.session.handle, 0, -240)
        self.assertTrue(eventually(lambda: desktop()["scroll"][1] > before[1]))

    def test_types_accents_and_symbols(self) -> None:
        for text in (
            "coração é ê à Ç ü ñ",
            "?/[}\\@#;:'\"~^`|<>",
            "¢ £ ß ø § ª º",
            "one\ntwo",
        ):
            with self.subTest(text=text):
                self.clear()
                self.session.library.fv_type(self.session.handle, text.encode())
                self.assertTrue(eventually(lambda: desktop()["text"] == text), desktop()["text"])

    def test_counts_what_the_keyboard_does_not_have(self) -> None:
        self.clear()
        missing = self.session.library.fv_type(self.session.handle, "a你b€c".encode())
        self.assertEqual(missing, 2)
        self.assertTrue(eventually(lambda: desktop()["text"] == "abc"), desktop()["text"])

    def test_types_a_long_text_in_order(self) -> None:
        plain = "The quick brown fox, 0123456789; jumps (over) the lazy dog.\n" * 4
        accented = "não é fácil: ação, reação e coração. " * 3
        for text in (plain, accented):
            with self.subTest(text=text[:20]):
                self.clear()
                self.session.library.fv_type(self.session.handle, text.encode())
                self.assertTrue(
                    eventually(lambda: desktop()["text"] == text, 20), desktop()["text"]
                )

    def test_pastes_what_the_phone_copied(self) -> None:
        text = "from the phone: ação 😀\nsecond line"
        self.clear()
        self.session.library.fv_copy(self.session.handle, text.encode())
        self.assertTrue(eventually(lambda: desktop()["clipboard"] == text), desktop()["clipboard"])
        self.session.shortcut(KEY_V)
        self.assertTrue(eventually(lambda: desktop()["text"] == text), desktop()["text"])

    def test_keeps_the_old_clipboard_of_the_computer_to_itself(self) -> None:
        """Connecting must not replace what the person copied on the phone."""
        self.clear()
        self.session.library.fv_type(self.session.handle, b"old")
        self.assertTrue(eventually(lambda: desktop()["text"] == "old"), desktop()["text"])
        self.session.shortcut(KEY_A)
        self.session.shortcut(KEY_C)
        self.assertTrue(self.session.wait(lambda: "old" in self.session.copied))
        self.session.close()
        type(self).session = Session()
        self.assertTrue(self.session.wait(lambda: self.session.size[0]))
        self.assertFalse(self.session.wait(lambda: self.session.copied, 3), self.session.copied)

    def test_receives_what_the_computer_copied(self) -> None:
        text = "from the computer: é"
        self.clear()
        self.session.library.fv_type(self.session.handle, text.encode())
        self.assertTrue(eventually(lambda: desktop()["text"] == text), desktop()["text"])
        self.session.shortcut(KEY_A)
        self.session.shortcut(KEY_C)
        self.assertTrue(self.session.wait(lambda: text in self.session.copied), self.session.copied)


class AgentTest(unittest.TestCase):
    """The whole way of an agent: the command and the MCP server, on the real desktop."""

    @classmethod
    def setUpClass(cls) -> None:
        folder = tempfile.TemporaryDirectory(prefix="farview-agent-")
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        machine = {"id": "desk", "name": "Desk", "protocol": "rdp", "host": "127.0.0.1"}
        login = {"port": PORT, "username": "test", "password": password_of_desktop()}
        machines = cls.folder / "machines.json"
        machines.write_text(json.dumps([{**machine, **login, "keyboard": KEYBOARD}]))
        cls.env = {
            **os.environ,
            "XDG_DATA_HOME": str(cls.folder),
            "FARVIEW_MACHINES": str(machines),
        }
        cls.command = [str(ROOT / "bin/farview")]
        ready_desktop().close()
        person, terminal = pty.openpty()  # a person allows it, at a terminal
        os.write(person, b"y\n")
        cls.farview("desk", "--agents", "allow", stdin=terminal)
        os.close(person)
        os.close(terminal)

    @classmethod
    def farview(cls, *arguments: str, stdin: int = subprocess.DEVNULL) -> str:
        result = subprocess.run(
            cls.command + list(arguments),
            env=cls.env,
            stdin=stdin,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    def test_types_with_one_command(self) -> None:
        text = "um agente: não é fácil?"
        picture = self.folder / "screen.png"
        clear = ["click", "400", "500", "key", "ctrl+a", "key", "backspace"]
        self.farview("desk", *clear, "type", text, "look", str(picture))
        self.assertTrue(eventually(lambda: desktop()["text"] == text), desktop()["text"])
        self.assertGreater(picture.stat().st_size, 2000)
        copied = self.farview(
            "desk", "click", "400", "500", "key", "ctrl+a", "key", "ctrl+c", "paste"
        )
        self.assertEqual(copied, text + "\n")

    def test_works_over_mcp(self) -> None:
        clicks = len(desktop()["clicks"])
        calls = [
            ("click", {"x": 1100, "y": 30, "button": "right"}),
            ("click", {"x": 400, "y": 500}),
            ("press_keys", {"keys": "ctrl+a"}),
            ("write_clipboard", {"text": "colado 😀"}),
            ("press_keys", {"keys": "ctrl+v"}),
        ]
        requests = [
            {
                "jsonrpc": "2.0",
                "id": id,
                "method": "tools/call",
                "params": {"name": name, "arguments": {"computer": "desk", **arguments}},
            }
            for id, (name, arguments) in enumerate(calls)
        ]
        server = subprocess.run(
            self.command + ["--mcp"],
            env=self.env,
            input="".join(json.dumps(each) + "\n" for each in requests),
            capture_output=True,
            text=True,
            timeout=60,
        )
        answers = [json.loads(line)["result"] for line in server.stdout.splitlines()]
        self.assertEqual([each.get("isError") for each in answers], [None] * len(calls), answers)
        self.assertEqual(answers[0]["content"][0]["text"], "Desk, 1280x800")
        image = base64.b64decode(answers[0]["content"][1]["data"])
        self.assertTrue(image.startswith(b"\x89PNG"))
        self.assertTrue(eventually(lambda: desktop()["text"] == "colado 😀"), desktop()["text"])
        got = desktop()["clicks"][clicks]
        self.assertEqual(got[0], RIGHT)
        self.assertAlmostEqual(got[1], 1100, delta=1)
        self.assertAlmostEqual(got[2], 30, delta=1)


if __name__ == "__main__":
    unittest.main()
