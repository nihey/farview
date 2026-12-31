"""Runs the real command as an agent would, against a computer made up by fake_farview.c."""

import base64
import hashlib
import json
import os
import pty
import re
import struct
import subprocess
import tempfile
import time
import unittest
import zlib
from pathlib import Path

from test_farview import COMMAND, SECRET, AnsweringCase

HERE = Path(__file__).resolve().parent
RED, GREEN, BLUE = (255, 0, 0), (0, 255, 0), (0, 0, 255)
# The computer shows 2000x1000, which is more than agents see well.
SHOWN = (1516, 758)


def setUpModule() -> None:
    global library
    folder = tempfile.TemporaryDirectory(prefix="farview-fake-")
    unittest.addModuleCleanup(folder.cleanup)
    library = Path(folder.name) / "libfarview.so"
    subprocess.run(
        ["cc", "-shared", "-fPIC", "-Wall", "-Werror", "-o", library]
        + [HERE / "fake_farview.c", HERE.parent / "mobile/core/picture.c", "-lpthread", "-lm"],
        check=True,
    )


class Picture:
    """Just enough of PNG to look at the pixels."""

    def __init__(self, data: bytes) -> None:
        assert data[:8] == b"\x89PNG\r\n\x1a\n", data[:8]
        chunks, position = {}, 8
        while position < len(data):
            (length,), kind = (
                struct.unpack(">I", data[position : position + 4]),
                data[position + 4 : position + 8],
            )
            body = data[position + 8 : position + 8 + length]
            (check,) = struct.unpack(">I", data[position + 8 + length : position + 12 + length])
            assert check == zlib.crc32(kind + body), kind
            chunks[kind] = body
            position += 12 + length
        width, height, *form = struct.unpack(">IIBBBBB", chunks[b"IHDR"])
        assert form == [8, 2, 0, 0, 0], form
        self.size = (width, height)
        raw, stride = zlib.decompress(chunks[b"IDAT"]), width * 3
        assert len(raw) == height * (stride + 1)
        self.rows, above = [], bytearray(stride)
        for start in range(0, len(raw), stride + 1):
            row = bytearray(raw[start + 1 : start + 1 + stride])
            for i in range(stride):
                left = row[i - 3] if i >= 3 else 0
                row[i] = (row[i] + {0: 0, 1: left, 2: above[i]}[raw[start]]) & 0xFF
            self.rows.append(row)
            above = row

    def at(self, x: int, y: int) -> tuple:
        return tuple(self.rows[y][x * 3 : x * 3 + 3])


class AgentCase(AnsweringCase):
    def setUp(self) -> None:
        super().setUp()
        self.fingerprint = hashlib.sha256(self.certificate).digest().hex(":")
        self.environment = {"FARVIEW_LIBRARY": str(library), "FAKE_CERTIFICATE": self.fingerprint}
        self.write_machines(
            self.machine("desk", keyboard="br", monitors=2),
            self.machine("other"),
            self.machine("mac", protocol="vnc"),
        )

    def answer(self, computer: str, answer: str) -> subprocess.CompletedProcess:
        """Someone at a terminal is asked whether agents may use the computer."""
        person, terminal = pty.openpty()
        os.write(person, answer.encode() + b"\n")
        try:
            return self.farview(computer, "--agents", "allow", stdin=terminal)
        finally:
            os.close(person)
            os.close(terminal)

    def allow(self, *computers: str) -> None:
        for computer in computers:
            result = self.answer(computer, "y")
            self.assertEqual(result.returncode, 0, result.stderr)

    def done(self) -> list:
        """What the computer was asked to do, without the connection."""
        lines = self.logged("session").splitlines()
        return [line for line in lines if not re.match("open|close$", line)]

    def assert_refused(self, result: subprocess.CompletedProcess, message: str) -> None:
        super().assert_refused(result, message)
        self.assertEqual(self.done(), [])


class PermissionTest(AgentCase):
    def test_agents_need_permission_first(self) -> None:
        self.assert_refused(
            self.farview("desk", "click", "1", "1"), "DESK.*farview desk --agents allow"
        )
        self.assertEqual(self.logged("session"), "")

    def test_agents_cannot_give_themselves_permission(self) -> None:
        for stdin in (subprocess.DEVNULL, subprocess.PIPE):
            result = self.farview("desk", "--agents", "allow", stdin=stdin)
            self.assert_refused(result, "in a terminal")
        self.assert_refused(self.farview("desk", "click", "1", "1"), "--agents allow")

    def test_takes_no_for_an_answer(self) -> None:
        for answer in ("", "n", "what?"):
            self.assertNotEqual(self.answer("desk", answer).returncode, 0)
        self.assert_refused(self.farview("desk", "click", "1", "1"), "--agents allow")

    def test_shows_the_certificate_it_will_trust(self) -> None:
        result = self.answer("desk", "y")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.fingerprint, result.stdout)
        saved = self.dir / ".local/share/farview/agents.json"
        self.assertEqual(json.loads(saved.read_text()), {"desk": self.fingerprint})
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)

    def test_takes_the_permission_back(self) -> None:
        self.allow("desk", "other")
        self.assertEqual(self.farview("desk", "--agents", "deny").returncode, 0)
        self.assert_refused(self.farview("desk", "click", "1", "1"), "--agents allow")
        self.assertEqual(self.farview("other", "click", "1", "1").returncode, 0)

    def test_stops_before_the_password_when_the_certificate_changed(self) -> None:
        self.allow("desk")
        self.environment["FAKE_CERTIFICATE"] = "aa:bb"
        self.assert_refused(self.farview("desk", "click", "1", "1"), "another certificate")

    def test_cannot_allow_what_agents_cannot_control(self) -> None:
        self.assert_refused(self.farview("mac", "--agents", "allow"), "RDP")


class CommandTest(AgentCase):
    def setUp(self) -> None:
        super().setUp()
        self.allow("desk")

    def act(self, *arguments: str) -> str:
        result = self.farview("desk", *arguments)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_does_several_things_in_order(self) -> None:
        self.act("click", "0", "0", "type", "-m hello", "key", "ctrl+shift+Enter")
        self.assertEqual(
            self.done(),
            ["move 0 0", "press 1 0 0", "release 1 0 0", "type -m hello"]
            + ["key 1d down", "key 2a down", "key 1c down", "key 1c up", "key 2a up", "key 1d up"],
        )
        self.assertIn(f"open 127.0.0.1 {self.port} user br", self.logged("session"))

    def test_waits_until_everything_was_sent(self) -> None:
        self.act("type", "hello")
        self.assertNotIn("too early", self.logged("session"))

    def test_saves_a_picture_of_a_size_that_agents_see_well(self) -> None:
        path = self.dir / "screen.png"
        self.assertEqual(self.act("look", str(path)), f"{path}: {SHOWN[0]}x{SHOWN[1]}\n")
        picture = Picture(path.read_bytes())
        self.assertEqual(picture.size, SHOWN)
        self.assertEqual((picture.at(10, 10), picture.at(1500, 700)), (RED, BLUE))

    def test_clicks_where_the_picture_shows_it(self) -> None:
        path = self.dir / "screen.png"
        self.act("click", "758", "379", "look", str(path))
        self.assertIn("press 1 1000 500", self.done())
        picture = Picture(path.read_bytes())
        self.assertEqual((picture.at(765, 385), picture.at(750, 385)), (GREEN, RED))

    def test_waits_for_the_screen_to_react(self) -> None:
        """A busy computer shows what a click did only after a while."""
        self.environment["FAKE_REACTION_MS"] = "900"
        path = self.dir / "screen.png"
        self.act("click", "758", "379", "look", str(path))
        self.assertEqual(Picture(path.read_bytes()).at(765, 385), GREEN)

    def test_does_not_wait_for_a_blinking_cursor(self) -> None:
        """It fades in and out for ever, so the screen is never quite still."""
        self.environment["FAKE_BLINKING"] = "1"
        started = time.monotonic()
        self.act("key", "a", "look", str(self.dir / "screen.png"))
        self.assertLess(time.monotonic() - started, 2.5)

    def test_waits_until_all_letters_are_there(self) -> None:
        """Each is as small as a cursor, but in another place."""
        self.environment["FAKE_LETTER_MS"] = "250"
        path = self.dir / "screen.png"
        self.act("type", "slideshow", "look", str(path))
        self.assertEqual(Picture(path.read_bytes()).at(130, 15), GREEN)  # the last letter

    def test_zooms_in_without_changing_the_coordinates(self) -> None:
        path = self.dir / "part.png"
        self.act("zoom", "708", "300", "100", "50", str(path))
        picture = Picture(path.read_bytes())
        self.assertEqual(picture.size, (132, 66))  # each pixel of the screen
        self.assertEqual((picture.at(60, 30), picture.at(72, 30)), (RED, BLUE))

    def test_knows_all_ways_to_click_drag_and_scroll(self) -> None:
        self.act("double-click", "0", "0", "right-click", "0", "0", "middle-click", "0", "0")
        presses = [line for line in self.done() if line.startswith("press")]
        self.assertEqual(presses, ["press 1 0 0"] * 2 + ["press 3 0 0", "press 2 0 0"])

    def test_drags(self) -> None:
        self.act("drag", "0", "0", "758", "379")
        done = self.done()
        self.assertEqual(done[:2], ["move 0 0", "press 1 0 0"])
        self.assertEqual(done[-2:], ["move 1000 500", "release 1 1000 500"])
        self.assertGreater(len(done), 8)

    def test_scrolls(self) -> None:
        self.act("scroll", "758", "379", "down", "3", "scroll", "0", "0", "right", "1")
        self.assertEqual(
            self.done(), ["move 1000 500", "scroll 0 -360", "move 0 0", "scroll 120 0"]
        )

    def test_uses_the_clipboard_both_ways(self) -> None:
        self.assertEqual(self.act("key", "ctrl+c", "paste"), "from the computer: é\n")
        self.act("copy", "to the computer")
        self.assertIn("copy to the computer", self.done())

    def test_says_when_the_computer_copied_nothing(self) -> None:
        result = self.farview("desk", "paste")
        self.assertEqual(result.returncode, 1)
        self.assertIn("copied nothing", result.stderr)

    def test_says_when_the_keyboard_lacks_a_character(self) -> None:
        result = self.farview("desk", "type", "5 €")
        self.assertEqual(result.returncode, 1)
        self.assertIn("1 character", result.stderr)

    def test_controls_another_monitor(self) -> None:
        self.write_machines(self.machine("desk", port=self.port - 1, monitors=2))
        self.act("-m", "2", "click", "0", "0")
        self.assertIn(f"open 127.0.0.1 {self.port} user -", self.logged("session"))

    def test_checks_every_action_before_the_first(self) -> None:
        for wrong, message in (
            (["clik", "1", "1"], "no action called clik.*double-click"),
            (["click", "1"], "click X Y"),
            (["click", "one", "1"], "click X Y"),
            (["key", "ctrl+banana"], "no key called banana"),
            (["scroll", "1", "1", "sideways", "1"], "up, down, left or right"),
            (["wait", "9999"], "wait SECONDS"),
        ):
            with self.subTest(wrong=wrong):
                self.assert_refused(self.farview("desk", "click", "0", "0", *wrong), message)
        self.assertEqual(self.logged("session"), "")

    def test_refuses_a_place_outside_the_picture(self) -> None:
        self.assert_refused(self.farview("desk", "click", "1516", "10"), "1516x758")

    def test_explains_why_it_cannot_connect(self) -> None:
        self.write_machines(self.machine("desk", password="wrong"))
        self.assert_refused(self.farview("desk", "click", "0", "0"), "DESK refused.*password")
        self.write_machines(self.machine("desk", port=1))
        self.assert_refused(self.farview("desk", "click", "0", "0"), "DESK is not answering")

    def test_explains_how_to_get_the_library(self) -> None:
        self.environment["FARVIEW_LIBRARY"] = str(self.dir / "none.so")
        self.assert_refused(self.farview("desk", "click", "0", "0"), "build-library.sh")


class McpTest(AgentCase):
    def setUp(self) -> None:
        super().setUp()
        self.allow("desk", "other")
        self.start()

    def start(self) -> None:
        """Again, when a test needs it otherwise than setUp made it."""
        self.server = subprocess.Popen(
            [COMMAND, "--mcp"],
            env=self.env(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(self.stop, self.server)
        self.last_id = 0

    def stop(self, server: subprocess.Popen) -> None:
        """Ends as an agent ends it, and must close what is open."""
        if server.poll() is None:
            output, errors = server.communicate(timeout=10)
            self.assertEqual((server.returncode, errors), (0, ""), output)
        server.stdout.close()
        server.stderr.close()

    def send(self, **message: object) -> None:
        self.server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.server.stdin.flush()

    def receive(self) -> dict:
        return json.loads(self.server.stdout.readline())

    def ask(self, method: str, **params: object) -> dict:
        self.last_id += 1
        self.send(id=self.last_id, method=method, params=params)
        answer = self.receive()
        self.assertEqual(answer["id"], self.last_id)
        return answer

    def use(self, tool: str, **arguments: object) -> dict:
        return self.ask("tools/call", name=tool, arguments=arguments)["result"]

    def text(self, result: dict) -> str:
        return "\n".join(part["text"] for part in result["content"] if part["type"] == "text")

    def picture(self, result: dict) -> Picture:
        (image,) = [part for part in result["content"] if part["type"] == "image"]
        self.assertEqual(image["mimeType"], "image/png")
        return Picture(base64.b64decode(image["data"]))

    def test_introduces_itself(self) -> None:
        for version, answered in (("2025-06-18", "2025-06-18"), ("1999-01-01", "2025-06-18")):
            result = self.ask("initialize", protocolVersion=version, capabilities={})["result"]
            self.assertEqual(result["protocolVersion"], answered)
            self.assertEqual(result["serverInfo"]["name"], "farview")
            self.assertIn("tools", result["capabilities"])
        self.send(method="notifications/initialized")
        self.assertEqual(self.ask("ping")["result"], {})
        self.assertEqual(self.ask("resources/list")["error"]["code"], -32601)

    def test_survives_a_line_that_is_not_json(self) -> None:
        self.server.stdin.write("hello\n")
        self.server.stdin.flush()
        self.assertEqual(self.receive()["error"]["code"], -32700)
        self.assertEqual(self.ask("ping")["result"], {})

    def test_describes_every_tool(self) -> None:
        tools = {each["name"]: each for each in self.ask("tools/list")["result"]["tools"]}
        self.assertEqual(
            set(tools),
            {"list_computers", "overview", "look", "click", "move", "drag", "scroll", "type_text"}
            | {"press_keys", "read_clipboard", "write_clipboard", "wait"},
        )
        for tool in tools.values():
            self.assertTrue(tool["description"])
            self.assertEqual(tool["inputSchema"]["type"], "object")
        self.assertTrue(tools["look"]["annotations"]["readOnlyHint"])
        self.assertFalse(tools["click"]["annotations"]["readOnlyHint"])

    def test_lists_only_the_computers_agents_may_use(self) -> None:
        self.farview("other", "--agents", "deny")
        listed = self.text(self.use("list_computers"))
        self.assertRegex(listed, r"desk .*DESK.*2 monitors.*ready")
        self.assertNotIn("OTHER", listed)
        self.assertIn("--agents allow", listed)

    def test_never_tells_the_address_or_the_password(self) -> None:
        told = json.dumps([self.use("list_computers"), self.use("look", computer="desk")])
        for secret in (SECRET, "127.0.0.1", str(self.port)):
            self.assertNotIn(secret, told.replace(self.picture_data(told), ""))

    def picture_data(self, told: str) -> str:
        return re.search(r'"data": "([^"]+)"', told)[1]

    def test_answers_an_action_with_the_picture_after_it(self) -> None:
        result = self.use("click", computer="desk", x=758, y=379)
        self.assertFalse(result.get("isError"), result)
        self.assertEqual(self.picture(result).at(765, 385), GREEN)
        self.assertIn("1516x758", self.text(result))

    def test_leaves_the_picture_out_on_request(self) -> None:
        result = self.use("press_keys", computer="desk", keys="alt+tab", picture=False)
        self.assertEqual([part["type"] for part in result["content"]], ["text"])

    def test_looks_closer(self) -> None:
        area = {"x": 708, "y": 300, "width": 100, "height": 50}
        self.assertEqual(self.picture(self.use("look", computer="desk", area=area)).size, (132, 66))

    def test_has_every_action(self) -> None:
        for tool, arguments, expected in (
            ("click", {"x": 0, "y": 0, "button": "right"}, "press 3 0 0"),
            ("move", {"x": 758, "y": 379}, "move 1000 500"),
            ("drag", {"from_x": 0, "from_y": 0, "to_x": 758, "to_y": 379}, "release 1 1000 500"),
            ("scroll", {"x": 0, "y": 0, "direction": "up", "steps": 2}, "scroll 0 240"),
            ("type_text", {"text": "two\nlines"}, "type two\nlines"),
            ("press_keys", {"keys": "super"}, "key 15b down"),
            ("write_clipboard", {"text": "words"}, "copy words"),
        ):
            with self.subTest(tool=tool):
                result = self.use(tool, computer="desk", picture=False, **arguments)
                self.assertFalse(result.get("isError"), result)
                self.assertIn(expected, self.logged("session"))
        self.use("press_keys", computer="desk", keys="ctrl+c")
        self.assertEqual(
            self.text(self.use("read_clipboard", computer="desk")), "from the computer: é"
        )

    def test_keeps_one_session_open(self) -> None:
        for _ in range(3):
            self.use("move", computer="desk", x=0, y=0, picture=False)
        self.assertEqual(self.logged("session").count("open"), 1)

    def test_connects_again_after_losing_the_computer(self) -> None:
        self.use("type_text", computer="desk", text="unplug")
        self.assertFalse(self.use("look", computer="desk").get("isError"))
        self.assertEqual(self.logged("session").count("open"), 2)

    def test_uses_two_computers_at_the_same_time(self) -> None:
        self.use("look", computer="desk")
        self.use("look", computer="other")
        started = time.monotonic()
        for id, computer in ((101, "desk"), (102, "other")):
            arguments = {"computer": computer, "seconds": 1.5, "picture": False}
            self.send(id=id, method="tools/call", params={"name": "wait", "arguments": arguments})
        self.assertEqual({self.receive()["id"], self.receive()["id"]}, {101, 102})
        self.assertLess(time.monotonic() - started, 2.8)

    def test_answers_everything_before_it_ends(self) -> None:
        """Also when the computer takes long and the agent has already closed its side."""
        self.environment["FAKE_SLOWNESS_MS"] = "6000"
        self.start()
        self.send(
            id=1,
            method="tools/call",
            params={"name": "press_keys", "arguments": {"computer": "desk", "keys": "a"}},
        )
        output, _ = self.server.communicate(timeout=15)
        self.assertNotIn("isError", json.loads(output)["result"])

    def test_leaves_the_computer_when_it_is_told_to_end(self) -> None:
        self.start()
        self.use("look", computer="desk")
        self.server.terminate()
        self.server.wait(timeout=10)
        self.assertIn("close", self.logged("session").splitlines())

    def test_keeps_the_order_on_one_computer(self) -> None:
        for number in range(5):
            arguments = {"computer": "desk", "text": f"n{number}", "picture": False}
            self.send(
                id=200 + number,
                method="tools/call",
                params={"name": "type_text", "arguments": arguments},
            )
        self.assertEqual([self.receive()["id"] for _ in range(5)], [200, 201, 202, 203, 204])
        self.assertEqual(self.done(), [f"type n{number}" for number in range(5)])

    def test_explains_a_mistake_so_the_agent_can_correct_it(self) -> None:
        for tool, arguments, message in (
            ("click", {"computer": "desk", "x": 5000, "y": 1}, "1516x758"),
            ("click", {"computer": "desk", "x": 5}, '"y"'),
            ("click", {"computer": "desk", "x": "5", "y": 1}, '"x"'),
            ("click", {"computer": "nope", "x": 5, "y": 1}, "nope"),
            ("press_keys", {"computer": "desk", "keys": "banana"}, "banana"),
            ("look", {"computer": "desk", "monitor": 3}, "2 monitors"),
            ("fly", {}, "fly"),
        ):
            with self.subTest(tool=tool, arguments=arguments):
                result = self.use(tool, **arguments)
                self.assertTrue(result["isError"])
                self.assertIn(message, self.text(result))
        self.assertEqual(self.done(), [])

    def test_stops_as_soon_as_the_permission_is_taken_back(self) -> None:
        self.use("look", computer="desk")
        self.farview("desk", "--agents", "deny")
        result = self.use("look", computer="desk")
        self.assertTrue(result["isError"])
        self.assertIn("--agents allow", self.text(result))
        self.assertIn("close", self.logged("session").splitlines())


if __name__ == "__main__":
    unittest.main()
