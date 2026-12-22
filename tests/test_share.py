"""Runs the real farview-share with a fake screen server. Needs only the standard library."""

import ctypes
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

COMMAND = Path(__file__).resolve().parent.parent / "bin/farview-share"
HELLO = bytes.fromhex("030000130ee000000000000100080003000000")
SECRET = "SecREt01"
# Of "SecREt01", from the test vectors of the NTLM documentation.
SECRET_HASH = "cd06ca7c7e10c99b1d33b7485a2ed808"

# Like the real one: it has two monitors, and answers on the socket it is told to.
FAKE_SERVER = """#!/usr/bin/python3
import os, pathlib, socket, sys, threading
options = dict(each[1:].split(":", 1) for each in sys.argv[1:] if ":" in each)
log = open(os.environ["LOG"] + ".servers", "a", buffering=1)
monitor = int(options["monitors"])
home = pathlib.Path(os.environ["XDG_CONFIG_HOME"])
print("start", monitor, os.getpid(), *sys.argv[1:], file=log)
if monitor > 1:
    sys.exit("no such monitor")
assert (home / "freerdp/shadow/shadow.key").exists() or "NO_SETUP" in os.environ
server = socket.socket(socket.AF_UNIX)
server.bind(options["ipc-socket"])
server.listen()
def serve(client):
    while data := client.recv(4096):
        client.sendall(b"monitor %d got " % monitor + data)
while True:
    threading.Thread(target=serve, args=[server.accept()[0]], daemon=True).start()
"""
FAKE_SYSTEMCTL = """#!/bin/sh
echo "$*" >> "$LOG.systemctl"
"""


def free_ports(count: int) -> int:
    """The first of some neighbouring ports that nobody uses."""
    for first in range(42000, 60000, count):
        held = []
        try:
            for port in range(first, first + count):
                held.append(socket.create_server(("127.0.0.1", port)))
            return first
        except OSError:
            continue
        finally:
            for each in held:
                each.close()
    raise RuntimeError("no free ports")


class ShareCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(prefix="farview-test-")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        (self.dir / "run").mkdir(mode=0o700)
        self.server = self.program("screen-server", FAKE_SERVER)
        self.env = {
            "PATH": f"{self.dir}:/usr/bin:/bin",
            "HOME": str(self.dir),
            "XDG_RUNTIME_DIR": str(self.dir / "run"),
            "LOG": str(self.dir / "log"),
            "NO_SETUP": "1",
        }

    def program(self, name: str, script: str) -> Path:
        path = self.dir / name
        path.write_text(script)
        path.chmod(0o755)
        return path

    def logged(self, kind: str) -> str:
        path = self.dir / f"log.{kind}"
        return path.read_text() if path.exists() else ""

    def eventually(self, condition: object, seconds: float = 5) -> None:
        deadline = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), deadline, "waited too long")
            time.sleep(0.02)


class RunningCase(ShareCase):
    def setUp(self) -> None:
        super().setUp()
        self.port = free_ports(4)
        self.share = self.start()

    def start(self, *options: str) -> subprocess.Popen:
        output = open(self.dir / "output", "w")
        self.addCleanup(output.close)
        process = subprocess.Popen(
            [COMMAND, "--address", "127.0.0.1", "--port", str(self.port)]
            + ["--server", self.server, "--linger", "0.3", *options],
            env=self.env,
            stdout=output,
            stderr=output,
        )
        self.addCleanup(process.wait)
        self.addCleanup(process.terminate)  # not "kill", which would leave its servers behind
        self.eventually(self.listening)
        return process

    def listening(self) -> bool:
        with socket.socket() as knock:
            return knock.connect_ex(("127.0.0.1", self.port)) == 0

    def servers(self) -> list:
        """The monitor and the process of each server started so far."""
        lines = [line.split() for line in self.logged("servers").splitlines()]
        return [(int(line[1]), int(line[2])) for line in lines]

    def running(self) -> list:
        return [pid for _, pid in self.servers() if Path(f"/proc/{pid}/cwd").exists()]

    def visit(self, monitor: int = 1) -> socket.socket:
        visitor = socket.create_connection(("127.0.0.1", self.port + monitor - 1), 5)
        self.addCleanup(visitor.close)
        return visitor

    def greet(self, visitor: socket.socket) -> bytes:
        visitor.sendall(HELLO)
        return visitor.recv(4096)


class SharingTest(RunningCase):
    def test_shows_each_monitor_on_its_own_port(self) -> None:
        self.assertEqual(self.greet(self.visit(1)), b"monitor 0 got " + HELLO)
        self.assertEqual(self.greet(self.visit(2)), b"monitor 1 got " + HELLO)

    def test_records_nothing_until_someone_speaks_rdp(self) -> None:
        """The apps knock to see whether the computer is on."""
        self.visit().close()
        stranger = self.visit()
        stranger.sendall(b"GET / HTTP/1.1\r\n\r\n")
        self.assertEqual(stranger.recv(100), b"")
        self.assertEqual(self.servers(), [])

    def test_stops_recording_after_the_last_one_leaves(self) -> None:
        first, second = self.visit(), self.visit()
        self.greet(first)
        self.greet(second)
        self.assertEqual(len(self.servers()), 1, "both share one server")
        first.close()
        time.sleep(0.6)
        self.assertEqual(len(self.running()), 1)
        second.close()
        self.eventually(lambda: not self.running())

        self.assertEqual(self.greet(self.visit()), b"monitor 0 got " + HELLO, "and starts again")

    def test_keeps_recording_for_someone_who_returns_at_once(self) -> None:
        visitor = self.visit()
        self.greet(visitor)
        visitor.close()
        self.greet(self.visit())
        time.sleep(0.6)
        self.assertEqual(len(self.servers()), 1)
        self.assertEqual(len(self.running()), 1)

    def test_closes_the_connection_when_there_is_no_such_monitor(self) -> None:
        self.assertEqual(self.greet(self.visit(3)), b"")
        self.assertIn("monitor 3", (self.dir / "output").read_text())
        self.assertEqual(self.greet(self.visit(1)), b"monitor 0 got " + HELLO)

    def test_starts_again_after_the_server_died(self) -> None:
        visitor = self.visit()
        self.greet(visitor)
        os.kill(self.running()[0], signal.SIGKILL)
        self.assertEqual(visitor.recv(100), b"")
        self.assertEqual(self.greet(self.visit()), b"monitor 0 got " + HELLO)

    def test_asks_for_a_login_and_hides_nothing_in_the_arguments(self) -> None:
        self.greet(self.visit())
        arguments = self.logged("servers").split()
        self.assertIn("/sec:nla", arguments)
        self.assertTrue(any(each.startswith("/sam-file:") for each in arguments))
        self.assertFalse(any("bind" in each or "/port" in each for each in arguments))

    def test_stops_the_servers_when_it_stops(self) -> None:
        self.greet(self.visit())
        self.share.terminate()
        self.assertEqual(self.share.wait(5), 0)
        self.eventually(lambda: not self.running())

    def test_turns_away_visitors_from_other_networks(self) -> None:
        self.share.terminate()
        self.share.wait(5)
        self.start("--from", "100.64.0.0/10")
        self.assertEqual(self.greet_refused(), b"")
        self.assertEqual(self.servers(), [])

    def greet_refused(self) -> bytes:
        try:
            return self.greet(self.visit())
        except ConnectionError:
            return b""


class AddressTest(ShareCase):
    def test_says_when_tailscale_is_not_there(self) -> None:
        for script in ("#!/bin/sh\nexit 1\n", "#!/bin/sh\nexit 0\n"):
            self.program("tailscale", script)
            result = subprocess.run(
                [COMMAND, "--server", self.server], env=self.env, capture_output=True, text=True
            )
            self.assertEqual(result.returncode, 1)
            self.assertRegex(result.stderr, "^farview-share: .*Tailscale")

    def test_says_when_the_screen_server_was_not_built(self) -> None:
        result = subprocess.run(
            [COMMAND, "--address", "127.0.0.1"], env=self.env, capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 1)
        self.assertRegex(result.stderr, "^farview-share: .*build-screen-server.sh")


class WindowAttributes(ctypes.Structure):
    _fields_ = (
        [(name, ctypes.c_int) for name in ("x", "y", "width", "height", "border", "depth")]
        + [("visual", ctypes.c_void_p), ("root", ctypes.c_ulong), ("kind", ctypes.c_int)]
        + [(name, ctypes.c_int) for name in ("bit_gravity", "win_gravity", "backing_store")]
        + [("backing_planes", ctypes.c_ulong), ("backing_pixel", ctypes.c_ulong)]
        + [("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong)]
        + [("map_installed", ctypes.c_int), ("map_state", ctypes.c_int)]
        + [(name, ctypes.c_long) for name in ("all_events", "events", "stopped_events")]
        + [("override_redirect", ctypes.c_int), ("screen", ctypes.c_void_p)]
    )


@unittest.skipUnless(shutil.which("Xvfb"), "needs Xvfb")
class FullScreenTest(RunningCase):
    """GNOME on X11 records black where a full-screen window is on top of everything."""

    def setUp(self) -> None:
        reading, writing = os.pipe()
        xvfb = subprocess.Popen(
            ["Xvfb", "-displayfd", str(writing), "-screen", "0", "640x480x24"],
            pass_fds=[writing],
            stderr=subprocess.DEVNULL,
        )
        os.close(writing)
        self.addCleanup(xvfb.wait)
        self.addCleanup(xvfb.terminate)
        with open(reading) as file:
            self.display = ":" + file.readline().strip()
        super().setUp()

    def start(self, *options: str) -> subprocess.Popen:
        self.env["DISPLAY"] = self.display
        return super().start(*options)

    def windows(self) -> list:
        x11 = ctypes.CDLL("libX11.so.6")
        x11.XOpenDisplay.restype = ctypes.c_void_p
        display = ctypes.c_void_p(x11.XOpenDisplay(self.display.encode()))
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        root = ctypes.c_ulong(x11.XDefaultRootWindow(display))
        other, count = ctypes.c_ulong(), ctypes.c_uint()
        children = ctypes.POINTER(ctypes.c_ulong)()
        x11.XQueryTree(
            display,
            root,
            ctypes.byref(other),
            ctypes.byref(other),
            ctypes.byref(children),
            ctypes.byref(count),
        )
        found = []
        for each in children[: count.value]:
            found.append(WindowAttributes())
            x11.XGetWindowAttributes(display, ctypes.c_ulong(each), ctypes.byref(found[-1]))
        x11.XCloseDisplay(display)
        return found

    def test_keeps_a_window_on_top_while_someone_watches(self) -> None:
        self.assertEqual(self.windows(), [])
        visitor = self.visit()
        self.greet(visitor)
        (window,) = self.windows()
        self.assertEqual(window.kind, 1, "one that only takes input is not enough")
        self.assertTrue(window.override_redirect)
        self.assertEqual(window.map_state, 2)
        self.assertLessEqual(window.x + window.width, 0, "it must not be seen")
        visitor.close()
        self.eventually(lambda: not self.windows())

    def test_leaves_wayland_alone(self) -> None:
        self.env["WAYLAND_DISPLAY"] = "wayland-0"
        self.share.terminate()
        self.share.wait()
        self.start()
        self.greet(self.visit())
        self.assertEqual(self.windows(), [])

    def test_shares_even_when_the_display_does_not_answer(self) -> None:
        self.env["DISPLAY"] = ":9999"
        self.share.terminate()
        self.share.wait()
        super().start()
        self.assertIn(b"monitor 0 got", self.greet(self.visit()))


class SetupTest(ShareCase):
    def setUp(self) -> None:
        super().setUp()
        self.program("systemctl", FAKE_SYSTEMCTL)
        self.config = self.dir / ".config/farview-share"

    def set_up(self, *options: str, password: str = SECRET) -> subprocess.CompletedProcess:
        return subprocess.run(
            [COMMAND, "--setup", "farview", "--server", self.server, *options],
            env=self.env,
            input=password + "\n",
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_saves_the_login_for_this_user_only(self) -> None:
        result = self.set_up()
        self.assertEqual(result.returncode, 0, result.stderr)
        login = self.config / "login"
        self.assertEqual(login.read_text(), f"farview:::{SECRET_HASH}:::\n")
        self.assertEqual(login.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o700)
        self.assertNotIn(SECRET, result.stdout + result.stderr)

    def test_makes_a_certificate_once(self) -> None:
        self.set_up()
        key = self.config / "freerdp/shadow/shadow.key"
        first = key.read_bytes()
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        self.set_up(password="another")
        self.assertEqual(key.read_bytes(), first, "or every phone would warn about it")

    def test_starts_with_the_desktop_from_now_on(self) -> None:
        self.set_up("--address", "192.0.2.7")
        unit = (self.dir / ".config/systemd/user/farview-share.service").read_text()
        self.assertRegex(
            unit, re.compile(r'^ExecStart=.*/bin/farview-share"? .*192\.0\.2\.7', re.M)
        )
        self.assertIn("WantedBy=graphical-session.target", unit)
        calls = self.logged("systemctl")
        self.assertIn("--user daemon-reload", calls)
        self.assertIn("--user enable farview-share.service", calls)
        self.assertIn("--user restart farview-share.service", calls)

    def test_refuses_an_empty_password(self) -> None:
        result = self.set_up(password="")
        self.assertEqual(result.returncode, 1)
        self.assertIn("password", result.stderr)
        self.assertFalse((self.config / "login").exists())


if __name__ == "__main__":
    unittest.main()
