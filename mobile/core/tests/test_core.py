"""Tests the shared library against the private desktop of ../../tools/test-desktop.sh.

    python3 -m unittest discover mobile/core/tests

Environment: FARVIEW_LIBRARY (libfarview.so), FARVIEW_DESKTOP (its folder), FARVIEW_PORT.
"""

import ctypes
import json
import os
import socket
import subprocess
import threading
import time
import unittest
from ctypes import (
    CFUNCTYPE,
    POINTER,
    Structure,
    c_bool,
    c_char_p,
    c_int,
    c_uint16,
    c_uint32,
    c_void_p,
)
from pathlib import Path

BUILD = Path(__file__).resolve().parents[2] / ".build"
DESKTOP = Path(os.environ.get("FARVIEW_DESKTOP", BUILD / "desktop"))
PORT = int(os.environ.get("FARVIEW_PORT", 3390))
KEYBOARD = b"br"  # the default of test-desktop.sh
CLOSED, UNREACHABLE, LOGIN_REFUSED, CERTIFICATE_REFUSED, LOST = range(5)
LEFT, MIDDLE, RIGHT = 1, 2, 3
ESCAPE, CONTROL, KEY_A, KEY_C, KEY_V, BACKSPACE = 0x01, 0x1D, 0x1E, 0x2E, 0x2F, 0x0E

Certificate = CFUNCTYPE(c_bool, c_void_p, c_char_p)
Rectangle = CFUNCTYPE(None, c_void_p, c_int, c_int, c_int, c_int)
Size = CFUNCTYPE(None, c_void_p, c_int, c_int)
Text = CFUNCTYPE(None, c_void_p, c_char_p)
Ended = CFUNCTYPE(None, c_void_p, c_int)


class Config(Structure):
    _fields_ = [
        ("host", c_char_p),
        ("port", c_uint16),
        ("username", c_char_p),
        ("password", c_char_p),
        ("keyboard", c_char_p),
        ("width", c_uint32),
        ("height", c_uint32),
    ]


class Callbacks(Structure):
    _fields_ = [
        ("certificate", Certificate),
        ("resized", Size),
        ("painted", Rectangle),
        ("clipboard", Text),
        ("ended", Ended),
    ]


def load() -> ctypes.CDLL:
    library = ctypes.CDLL(os.environ.get("FARVIEW_LIBRARY", str(BUILD / "core/libfarview.so")))
    library.fv_open.restype = c_void_p
    library.fv_open.argtypes = [POINTER(Config), POINTER(Callbacks), c_void_p]
    library.fv_close.argtypes = [c_void_p]
    library.fv_read.argtypes = [c_void_p, c_void_p] + [c_int] * 5
    library.fv_move.argtypes = [c_void_p, c_int, c_int]
    library.fv_press.argtypes = [c_void_p, c_int, c_bool, c_int, c_int]
    library.fv_scroll.argtypes = [c_void_p, c_int, c_int]
    library.fv_key.argtypes = [c_void_p, c_int, c_bool]
    library.fv_keyboard.restype = c_char_p
    library.fv_type.argtypes = [c_void_p, c_char_p]
    library.fv_copy.argtypes = [c_void_p, c_char_p]
    return library


class Session:
    def __init__(
        self, port: int = PORT, password: "str | None" = None, accept: bool = True
    ) -> None:
        self.library = load()
        self.accept = accept
        self.fingerprints: list = []
        self.size = (0, 0)
        self.pixels = bytearray()
        self.copied: list = []
        self.end: "int | None" = None
        self.changed = threading.Condition()
        self.callbacks = Callbacks(
            Certificate(self._certificate),
            Size(self._resized),
            Rectangle(self._painted),
            Text(self._clipboard),
            Ended(self._ended),
        )
        if password is None:
            password = (DESKTOP / "password").read_text().strip()
        config = Config(b"127.0.0.1", port, b"test", password.encode(), KEYBOARD, 1280, 800)
        self.handle = self.library.fv_open(config, self.callbacks, None)

    def _certificate(self, _user: object, fingerprint: bytes) -> bool:
        self.fingerprints.append(fingerprint.decode())
        return self.accept

    def _resized(self, _user: object, width: int, height: int) -> None:
        with self.changed:
            self.size = (width, height)
            self.pixels = bytearray(width * height * 4)
            self.changed.notify_all()

    def _painted(self, _user: object, x: int, y: int, width: int, height: int) -> None:
        with self.changed:
            stride = self.size[0] * 4
            target = (ctypes.c_char * len(self.pixels)).from_buffer(self.pixels)
            address = ctypes.addressof(target) + y * stride + x * 4
            self.library.fv_read(self.handle, address, stride, x, y, width, height)
            del target
            self.changed.notify_all()

    def _clipboard(self, _user: object, text: bytes) -> None:
        with self.changed:
            self.copied.append(text.decode())
            self.changed.notify_all()

    def _ended(self, _user: object, reason: int) -> None:
        with self.changed:
            self.end = reason
            self.changed.notify_all()

    def wait(self, condition: object, seconds: float = 15) -> bool:
        with self.changed:
            return self.changed.wait_for(condition, seconds)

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

    def close(self) -> None:
        if self.handle:
            self.library.fv_close(self.handle)
            self.handle = None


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


class DesktopTest(unittest.TestCase):
    session: Session

    @classmethod
    def setUpClass(cls) -> None:
        cls.session = Session()
        session = cls.session
        shown = lambda: session.size[0] and session.is_red(1200, 150)  # noqa: E731
        for _ in range(6):
            if session.wait(shown, 4):
                break
            session.tap(ESCAPE)  # a desktop that has just started shows its overview
        if not shown():
            cls.session.close()
            raise AssertionError(f"no picture: {cls.session.size}, ended {cls.session.end}")
        # A desktop that has just started drops keys until its input method is up.
        deadline = time.monotonic() + 30
        while not desktop()["text"] and time.monotonic() < deadline:
            session.tap(KEY_A)
            time.sleep(0.5)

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


if __name__ == "__main__":
    unittest.main()
