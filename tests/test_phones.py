"""Tests for USB-connected Android and iOS phones and the multi-screen overview."""

import base64
import io
import json
import os
import plistlib
import pty
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path

import test_agents
from test_agents import BLUE, GREEN, RED, AgentCase, Picture
from test_farview import COMMAND


def setUpModule() -> None:
    if not hasattr(test_agents, "library"):
        test_agents.setUpModule()


sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from farview.imaging import (  # noqa: E402
    LONGEST_SIDE,
    MOST_PIXELS,
    OverviewTile,
    compose_overview,
    decode_png_rgb,
    encode_png,
    encode_ppm,
)
from farview.viewer import (  # noqa: E402
    FpsMeter,
    _rdp_frame,
    _read_ppm_frame,
    default_fps_for,
    format_fps,
    step_fps,
)

ANDROID_SERIAL = "ANDROIDTEST01"
IOS_UDID = "00008101-0000000000000001"


def make_test_png(
    width: int,
    height: int,
    left_color: tuple[int, int, int] = RED,
    right_color: tuple[int, int, int] = BLUE,
    bit_depth: int = 8,
    rgba: bool = False,
) -> bytes:
    """Makes a two-tone PNG (left half left_color, right half right_color) for pixel assertions."""
    if bit_depth == 8 and not rgba:
        rgb = bytearray(width * height * 3)
        half = width // 2
        row = bytes(left_color) * half + bytes(right_color) * (width - half)
        for y in range(height):
            rgb[y * width * 3 : (y + 1) * width * 3] = row
        return encode_png(bytes(rgb), width, height)

    color_type = 6 if rgba else 2
    rows = bytearray()
    half = width // 2
    for _ in range(height):
        rows.append(0)
        for x in range(width):
            r, g, b = left_color if x < half else right_color
            if bit_depth == 16:
                rows.extend(struct.pack(">HHH", r * 257, g * 257, b * 257))
                if rgba:
                    rows.extend(struct.pack(">H", 65535))
            else:
                rows.extend((r, g, b, 255) if rgba else (r, g, b))

    def chunk(kind: bytes, body: bytes) -> bytes:
        check = zlib.crc32(kind + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", check)

    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 1))
        + chunk(b"IEND", b"")
    )


FAKE_ADB = """#!/usr/bin/python3
import os, pathlib, sys

log = pathlib.Path(os.environ["LOG"] + ".adb")
with log.open("a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")

args = sys.argv[1:]
if args and args[0] == "-s":
    serial = args[1]
    args = args[2:]
else:
    serial = ""

state = os.environ.get("FAKE_ADB_STATE", "device")
actual = os.environ.get("FAKE_ADB_SERIAL", "ANDROIDTEST01")
connected_file = pathlib.Path(os.environ["LOG"] + ".adb-connected")

if args[:1] == ["connect"] and len(args) == 2:
    if os.environ.get("FAKE_ADB_CONNECT_FAIL") == "1":
        print(f"cannot connect to {args[1]}: Connection refused")
        sys.exit(0)
    connected_file.write_text(args[1])
    print(f"connected to {args[1]}")
    sys.exit(0)

if args == ["devices"]:
    print("List of devices attached")
    if state != "none":
        print(f"{actual}\\t{state}")
    if connected_file.exists():
        print(f"{connected_file.read_text().strip()}\\tdevice")
    sys.exit(0)

if args == ["exec-out", "screencap", "-p"]:
    connected = connected_file.read_text().strip() if connected_file.exists() else ""
    valid_serials = {s for s in (actual if state == "device" else "", connected) if s}
    if not valid_serials or (serial and serial not in valid_serials):
        sys.exit(1)
    png_path = pathlib.Path(os.environ["FAKE_ANDROID_PNG"])
    sys.stdout.buffer.write(png_path.read_bytes())
    sys.stdout.buffer.flush()
    sys.exit(0)

if args[:2] == ["shell", "input"]:
    if state != "device":
        sys.exit(1)
    sys.exit(0)

sys.exit(1)
"""

FAKE_SSH = """#!/usr/bin/python3
import os, pathlib, shlex, subprocess, sys

log = pathlib.Path(os.environ["LOG"] + ".ssh")
args = sys.argv[1:]
# Skip ssh flags up to '--'
if "--" in args:
    idx = args.index("--")
    target_and_cmd = args[idx + 1:]
else:
    target_and_cmd = args
host = target_and_cmd[0]
remote_cmd = target_and_cmd[1:]
with log.open("a") as f:
    f.write(f"HOST={host} CMD={' '.join(remote_cmd)}\\n")

if os.environ.get("FAKE_SSH_FAIL") == "1":
    sys.exit(255)

# Run the remote python3 command locally (simulating a remote Linux box).
if remote_cmd and remote_cmd[0] == "python3":
    if len(remote_cmd) >= 3 and remote_cmd[1] == "-c":
        code = remote_cmd[2].strip('"')
        proc = subprocess.run([sys.executable, "-c", code], stdin=sys.stdin)
        sys.exit(proc.returncode)
    proc = subprocess.run([sys.executable, *remote_cmd[1:]], stdin=sys.stdin)
    sys.exit(proc.returncode)

proc = subprocess.run(remote_cmd, stdin=sys.stdin)
sys.exit(proc.returncode)
"""

FAKE_VIEWER = """#!/usr/bin/python3
import os, pathlib, sys
log = pathlib.Path(os.environ["LOG"] + ".viewer")
with log.open("a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
"""

FAKE_PM3_INIT = ""
FAKE_PM3_EXC = """
class UserspaceTunnelUnavailableError(Exception):
    pass
"""
FAKE_PM3_LOCKDOWN = """
async def create_using_usbmux(serial=None):
    raise RuntimeError("unused")
"""
FAKE_PM3_TUNNEL = """
import os

class FakeRSD:
    def __init__(self, serial):
        self.serial = serial
    async def close(self):
        pass

async def establish_userspace_rsd(serial=None, remotepairing_fallback=False):
    if os.environ.get("FAKE_IOS_FAIL") == "1":
        raise RuntimeError("DeveloperMode disabled")
    return FakeRSD(serial)
"""
FAKE_PM3_DVT_PROVIDER = """
class DvtProvider:
    def __init__(self, rsd):
        self.rsd = rsd
    async def __aenter__(self):
        return self
    async def __aexit__(self, *exc):
        pass
"""
FAKE_PM3_SCREENSHOT = """
import os, pathlib

class Screenshot:
    def __init__(self, dvt):
        self.dvt = dvt
    async def __aenter__(self):
        return self
    async def __aexit__(self, *exc):
        pass
    async def get_screenshot(self):
        return pathlib.Path(os.environ["FAKE_IOS_PNG"]).read_bytes()
"""
FAKE_PM3_LEGACY_SHOT = """
class ScreenshotService:
    def __init__(self, lockdown):
        self.lockdown = lockdown
    async def take_screenshot(self):
        raise RuntimeError("unused")
"""


class FakeUsbmuxd:
    """Minimal Unix socket server speaking the usbmuxd ListDevices plist protocol."""

    def __init__(self, path: Path, serials: list[str]) -> None:
        self.path = path
        self.serials = list(serials)
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(path))
        self.server.listen(5)
        self.server.settimeout(0.2)
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        while not self.stopped.is_set():
            try:
                client, _ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with client:
                hdr = client.recv(16)
                if len(hdr) < 16:
                    continue
                length = struct.unpack("<IIII", hdr)[0] - 16
                if length > 0:
                    client.recv(length)
                payload = plistlib.dumps(
                    {
                        "DeviceList": [
                            {
                                "MessageType": "Attached",
                                "DeviceID": i + 1,
                                "Properties": {
                                    "ConnectionType": "USB",
                                    "SerialNumber": serial,
                                },
                            }
                            for i, serial in enumerate(self.serials)
                        ]
                    }
                )
                client.sendall(struct.pack("<IIII", len(payload) + 16, 1, 8, 1) + payload)

    def close(self) -> None:
        self.stopped.set()
        self.server.close()
        self.thread.join(timeout=2)


class PhoneCase(AgentCase):
    def setUp(self) -> None:
        super().setUp()
        self.install("adb", FAKE_ADB)
        self.install("ssh", FAKE_SSH)
        self.viewer = self.dir / "fake-viewer"
        self.viewer.write_text(FAKE_VIEWER)
        self.viewer.chmod(0o755)

        self.android_png = self.dir / "android.png"
        self.android_png.write_bytes(make_test_png(1080, 2400, RED, BLUE))
        self.ios_png = self.dir / "ios.png"
        self.ios_png.write_bytes(make_test_png(300, 600, GREEN, BLUE, bit_depth=16))

        self.usbmux_path = self.dir / "usbmuxd.sock"
        self.usbmux = FakeUsbmuxd(self.usbmux_path, [IOS_UDID])
        self.addCleanup(self.usbmux.close)

        # Fake pymobiledevice3 package on PYTHONPATH so IosSession runs its real helper.
        pm3 = self.dir / "pylibs/pymobiledevice3"
        for rel, content in [
            ("__init__.py", FAKE_PM3_INIT),
            ("exceptions.py", FAKE_PM3_EXC),
            ("lockdown.py", FAKE_PM3_LOCKDOWN),
            ("remote/__init__.py", ""),
            ("remote/userspace_tunnel.py", FAKE_PM3_TUNNEL),
            ("services/__init__.py", ""),
            ("services/screenshot.py", FAKE_PM3_LEGACY_SHOT),
            ("services/dvt/__init__.py", ""),
            ("services/dvt/instruments/__init__.py", ""),
            ("services/dvt/instruments/dvt_provider.py", FAKE_PM3_DVT_PROVIDER),
            ("services/dvt/instruments/screenshot.py", FAKE_PM3_SCREENSHOT),
        ]:
            target = pm3 / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)

        self.environment.update(
            {
                "FARVIEW_VIEWER": str(self.viewer),
                "FARVIEW_USBMUXD": str(self.usbmux_path),
                "FAKE_ANDROID_PNG": str(self.android_png),
                "FAKE_IOS_PNG": str(self.ios_png),
                "FAKE_ADB_SERIAL": ANDROID_SERIAL,
                "FAKE_ADB_STATE": "device",
                "PYTHONPATH": str(self.dir / "pylibs"),
            }
        )
        self.write_machines(
            self.machine("desk", monitors=1),
            {"id": "android", "name": "Android Phone", "protocol": "android"},
            {
                "id": "iphone",
                "name": "Remote iPhone",
                "protocol": "ios",
                "host": "192.0.2.9",
                "username": "alice",
            },
        )


class PhoneListingAndWindowTest(PhoneCase):
    def test_lists_computers_and_usb_phones(self) -> None:
        # Local iOS phone checks usbmuxd directly; remote goes through fake ssh.
        self.write_machines(
            self.machine("desk"),
            {"id": "android", "name": "Android Phone", "protocol": "android"},
            {"id": "iphone", "name": "Local iPhone", "protocol": "ios"},
        )
        listed = self.farview()
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertRegex(listed.stdout, r"desk\s+DESK\s+ready")
        self.assertRegex(listed.stdout, r"android\s+Android Phone\s+ready")
        self.assertRegex(listed.stdout, r"iphone\s+Local iPhone\s+ready")

    def test_marks_unplugged_phone_not_answering(self) -> None:
        self.environment["FAKE_ADB_STATE"] = "none"
        self.usbmux.serials = []
        self.write_machines(
            {"id": "android", "name": "Android Phone", "protocol": "android"},
            {"id": "iphone", "name": "Local iPhone", "protocol": "ios"},
        )
        listed = self.farview()
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertRegex(listed.stdout, r"android\s+Android Phone\s+not answering")
        self.assertRegex(listed.stdout, r"iphone\s+Local iPhone\s+not answering")

    def test_validates_phone_entries_in_machines_json(self) -> None:
        self.write_machines({"id": "bad", "name": "Bad", "protocol": "android", "monitors": 2})
        self.assert_refused(self.farview(), "1 screen")

        self.write_machines({"id": "bad", "name": "Bad", "protocol": "android", "host": "-oProxy"})
        self.assert_refused(self.farview(), '"host" has an invalid value')

        self.write_machines({"id": "bad", "name": "Bad", "protocol": "ios", "port": 99999})
        self.assert_refused(self.farview(), '"port" must be a number')

        self.write_machines({"id": "bad", "name": "Bad", "protocol": "android", "fps": 0})
        self.assert_refused(self.farview(), '"fps" must be a number')

        self.write_machines({"id": "bad", "name": "Bad", "protocol": "android", "fps": 120})
        self.assert_refused(self.farview(), '"fps" must be a number')

    def test_opens_phone_window_and_overview_window(self) -> None:
        result = self.farview("android", "-f", "--fps", "15", cwd="/tmp")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.eventually_viewer("phone android --fullscreen --fps 15.0")

        result = self.farview("--overview", "--fps", "5", cwd="/tmp")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.eventually_viewer("overview --fps 5.0")

        self.assert_refused(self.farview("--overview", "--fps", "0"), "--fps must be")

    def test_reports_immediate_viewer_failure(self) -> None:
        bad_viewer = self.dir / "bad-viewer"
        bad_viewer.write_text("#!/bin/sh\necho 'farview: tkinter is not installed.' >&2\nexit 1\n")
        bad_viewer.chmod(0o755)
        self.environment["FARVIEW_VIEWER"] = str(bad_viewer)
        self.assert_refused(self.farview("android"), "tkinter is not installed")

    def test_refuses_unauthorized_android_before_opening_window(self) -> None:
        self.environment["FAKE_ADB_STATE"] = "unauthorized"
        self.assert_refused(self.farview("android"), "USB debugging prompt")

    def eventually_viewer(self, expected: str) -> None:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if expected in self.logged("viewer").splitlines():
                return
            time.sleep(0.02)
        self.fail(f"viewer was not called with {expected!r}; got {self.logged('viewer')!r}")


class PhoneAgentTest(PhoneCase):
    def setUp(self) -> None:
        super().setUp()
        self.write_machines(
            self.machine("desk"),
            {"id": "android", "name": "Android Phone", "protocol": "android"},
            {
                "id": "remote-android",
                "name": "Remote Android",
                "protocol": "android",
                "host": "192.0.2.9",
                "username": "alice",
            },
            {"id": "iphone", "name": "Local iPhone", "protocol": "ios"},
        )

    def test_phone_requires_terminal_permission_and_pins_serial(self) -> None:
        self.assert_refused(
            self.farview("android", "look", str(self.dir / "a.png")), "--agents allow"
        )
        self.assert_refused(
            self.farview("android", "--agents", "allow", stdin=subprocess.DEVNULL), "in a terminal"
        )
        self.allow("android", "iphone")
        saved = json.loads((self.dir / ".local/share/farview/agents.json").read_text())
        self.assertEqual(saved["android"], f"android:{ANDROID_SERIAL}")
        self.assertEqual(saved["iphone"], f"ios:{IOS_UDID}")

        # Swapping to a different phone serial is refused until re-allowed.
        self.environment["FAKE_ADB_SERIAL"] = "OTHERPHONE99"
        self.assert_refused(
            self.farview("android", "look", str(self.dir / "a.png")), "Another phone is connected"
        )

    def test_android_look_zoom_and_control_over_usb(self) -> None:
        self.allow("android")
        out = self.dir / "phone.png"
        result = self.farview("android", "look", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        pic = Picture(out.read_bytes())
        # 1080x2400 shrunk to MOST_PIXELS / LONGEST_SIDE -> 692x1538 (aspect 1080/2400 = 0.45)
        self.assertLessEqual(max(pic.size), LONGEST_SIDE)
        self.assertLessEqual(pic.size[0] * pic.size[1], MOST_PIXELS)
        self.assertEqual(pic.at(10, 10), RED)
        self.assertEqual(pic.at(pic.size[0] - 10, 10), BLUE)

        # Control actions: click, right-click (long press), drag (swipe), scroll, type, key
        mid_x, mid_y = pic.size[0] // 2, pic.size[1] // 2
        result = self.farview(
            "android",
            "click",
            str(mid_x),
            str(mid_y),
            "right-click",
            "10",
            "10",
            "drag",
            "10",
            "10",
            "100",
            "200",
            "scroll",
            str(mid_x),
            str(mid_y),
            "down",
            "2",
            "type",
            "hi there",
            "key",
            "back",
            "key",
            "ctrl+a",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        adb_log = self.logged("adb")
        expected_x = round(mid_x * 1080 / pic.size[0])
        expected_y = round(mid_y * 2400 / pic.size[1])
        self.assertIn(f"-s {ANDROID_SERIAL} shell input tap {expected_x} {expected_y}", adb_log)
        self.assertIn("shell input swipe", adb_log)
        self.assertIn("shell input text hi%sthere", adb_log)
        self.assertIn("shell input keyevent 4", adb_log)
        self.assertIn("shell input keycombination 113 29", adb_log)

    def test_remote_android_uses_ssh_and_hides_address_on_error(self) -> None:
        self.allow("remote-android")
        out = self.dir / "remote.png"
        result = self.farview("remote-android", "look", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("HOST=192.0.2.9", self.logged("ssh"))
        self.assertTrue(out.exists())

        self.environment["FAKE_SSH_FAIL"] = "1"
        failed = self.farview("remote-android", "look", str(out))
        self.assertNotEqual(failed.returncode, 0)
        self.assertNotIn("192.0.2.9", failed.stderr)
        self.assertNotIn("alice", failed.stderr)
        self.assertNotIn(ANDROID_SERIAL, failed.stderr)

    def test_ios_look_works_and_control_is_refused(self) -> None:
        self.allow("iphone")
        out = self.dir / "ios_out.png"
        result = self.farview("iphone", "look", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        pic = Picture(out.read_bytes())
        self.assertEqual(pic.size, (300, 600))
        self.assertEqual(pic.at(10, 10), GREEN)
        self.assertEqual(pic.at(290, 10), BLUE)

        # Zoom works on iPhone
        zoom_out = self.dir / "ios_zoom.png"
        result = self.farview("iphone", "zoom", "0", "0", "100", "100", str(zoom_out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Picture(zoom_out.read_bytes()).at(50, 50), GREEN)

        # Control actions are refused cleanly as view-only
        self.assert_refused(self.farview("iphone", "click", "10", "10"), "view-only")
        self.assert_refused(self.farview("iphone", "type", "hello"), "view-only")
        self.assert_refused(self.farview("iphone", "key", "enter"), "view-only")

    def test_overview_combines_computer_and_phones_into_one_png(self) -> None:
        self.allow("desk", "android", "iphone")
        out = self.dir / "all.png"
        result = self.farview("--overview", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("desk (DESK)", result.stdout)
        self.assertIn("android (Android Phone)", result.stdout)
        self.assertIn("iphone (Local iPhone)", result.stdout)
        # remote-android was NOT allowed, so it must be hidden and counted.
        self.assertNotIn("Remote Android", result.stdout)
        self.assertIn("1 more that agents may not use", result.stdout)

        pic = Picture(out.read_bytes())
        self.assertLessEqual(max(pic.size), LONGEST_SIDE)
        self.assertLessEqual(pic.size[0] * pic.size[1], MOST_PIXELS)

    def test_mcp_lists_phones_and_serves_overview_tool(self) -> None:
        self.allow("desk", "android", "iphone")
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "list_computers", "arguments": {}},
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "look", "arguments": {"computer": "desk"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "overview", "arguments": {}},
            },
        ]
        proc = subprocess.run(
            [COMMAND, "--mcp"],
            input="\n".join(json.dumps(r) for r in requests) + "\n",
            env=self.env(),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        answers = {
            json.loads(line)["id"]: json.loads(line)
            for line in proc.stdout.splitlines()
            if line.strip()
        }
        listed = answers[2]["result"]["content"][0]["text"]
        self.assertIn("USB Android (control), ready", listed)
        self.assertIn("USB iPhone (view-only), ready", listed)

        overview = answers[4]["result"]
        self.assertFalse(overview.get("isError"), overview)
        self.assertIn("Overview,", overview["content"][0]["text"])
        self.assertIn("android (Android Phone)", overview["content"][0]["text"])
        self.assertIn("iphone (Local iPhone)", overview["content"][0]["text"])
        png_bytes = base64.b64decode(overview["content"][1]["data"])
        self.assertGreater(Picture(png_bytes).size[0], 200)

    def test_wireless_android_auto_connects_and_hides_address(self) -> None:
        wifi_addr = "192.0.2.50:5555"
        self.environment["FAKE_ADB_STATE"] = "none"
        self.write_machines(
            {"id": "wifi", "name": "Wi-Fi Android", "protocol": "android", "serial": wifi_addr}
        )
        listed = self.farview()
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertRegex(listed.stdout, r"wifi\s+Wi-Fi Android\s+ready")
        self.assertIn(f"connect {wifi_addr}", self.logged("adb"))

        self.allow("wifi")
        out = self.dir / "wifi.png"
        result = self.farview("wifi", "look", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(out.exists())

        # Unreachable wireless device fails cleanly without leaking its IP.
        (self.dir / "log.adb-connected").unlink(missing_ok=True)
        self.environment["FAKE_ADB_CONNECT_FAIL"] = "1"
        failed = self.farview("wifi", "look", str(out))
        self.assertNotEqual(failed.returncode, 0)
        self.assertNotIn("192.0.2.50", failed.stderr)


class ImagingAndPpmTest(unittest.TestCase):
    def test_decodes_rgba_and_16bit_png_in_pure_python(self) -> None:
        raw_rgba = make_test_png(20, 10, RED, BLUE, bit_depth=8, rgba=True)
        rgb, w, h = decode_png_rgb(raw_rgba)
        self.assertEqual((w, h), (20, 10))
        self.assertEqual(tuple(rgb[0:3]), RED)
        self.assertEqual(tuple(rgb[19 * 3 : 20 * 3]), BLUE)

        raw_16 = make_test_png(20, 10, GREEN, BLUE, bit_depth=16)
        rgb16, w16, h16 = decode_png_rgb(raw_16)
        self.assertEqual((w16, h16), (20, 10))
        self.assertEqual(tuple(rgb16[0:3]), GREEN)
        self.assertEqual(tuple(rgb16[19 * 3 : 20 * 3]), BLUE)

    def test_composes_overview_with_live_and_offline_tiles(self) -> None:
        tile_rgb = bytes(RED) * (40 * 30)
        png_bytes, (w, h) = compose_overview(
            [
                OverviewTile("desk - Desk", "ready", True, tile_rgb, 40, 30),
                OverviewTile("phone - Phone", "not answering", False),
            ]
        )
        self.assertGreater(w, 400)
        self.assertGreater(h, 200)
        self.assertEqual(Picture(png_bytes).size, (w, h))

    def test_reads_ppm_frames(self) -> None:
        rgb = bytes(RED) * (4 * 3)
        stream = io.BytesIO(encode_ppm(rgb, 4, 3) + encode_ppm(bytes(BLUE) * (2 * 2), 2, 2))
        first = _read_ppm_frame(stream)
        second = _read_ppm_frame(stream)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertEqual(first[1:], (4, 3))
        self.assertEqual(second[1:], (2, 2))
        self.assertIsNone(_read_ppm_frame(stream))

    def test_fps_meter_and_stepping(self) -> None:
        meter = FpsMeter(window=4.0)
        self.assertEqual(meter.fps(0.0), 0.0)
        for i in range(5):
            meter.tick(now=float(i))
        self.assertAlmostEqual(meter.fps(4.0), 1.0, places=2)
        self.assertEqual(format_fps(0.0), "0 fps")
        self.assertEqual(format_fps(1.75), "1.8 fps")
        self.assertEqual(format_fps(24.4), "24 fps")
        self.assertEqual(step_fps(2.0, 1), 5.0)
        self.assertEqual(step_fps(2.0, -1), 1.0)
        self.assertEqual(default_fps_for({"protocol": "android", "fps": 12}, False), 12.0)
        self.assertEqual(default_fps_for({"protocol": "android", "fps": 12}, False, 5.0), 5.0)

    def test_rdp_frame_preserves_png_filtered_rows(self) -> None:
        class FakeSession:
            size = (40, 20)

            def picture(self, _x: int, _y: int, _w: int, _h: int, tw: int, th: int) -> bytes:
                # Filter type 1 (Sub): first pixel is RED, remaining pixels on the row are 0 (same as left).
                row = bytes([1, *RED]) + bytes((tw - 1) * 3)
                return row * th

        class FakeScreen:
            session = FakeSession()

        png_bytes = _rdp_frame(FakeScreen(), 20, 10)
        pic = Picture(png_bytes)
        self.assertEqual(pic.size, (20, 10))
        self.assertEqual(pic.at(0, 0), RED)
        self.assertEqual(pic.at(19, 9), RED)


if __name__ == "__main__":
    unittest.main()
