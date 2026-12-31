"""See and (on Android) control phones connected over USB, locally or over SSH.

Android uses adb; iPhone uses usbmuxd for fast discovery and pymobiledevice3's rootless userspace
tunnel for screenshots and live viewing. All host addresses, user names and USB serials stay out
of errors shown to agents.
"""

from __future__ import annotations

import base64
import json
import os
import plistlib
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time

from .imaging import PNG_SIGNATURE, decode_png_rgb, encode_png, png_size, process_png, shrunk
from .machines import FarviewError, not_answering

SSH_TIMEOUT_SECONDS = 5
ADB_TIMEOUT_SECONDS = 15
IOS_START_TIMEOUT_SECONDS = 25
IOS_SNAP_TIMEOUT_SECONDS = 15
ACTION_SETTLE_SECONDS = 0.35
DOUBLE_TAP_SECONDS = 0.08
LONG_PRESS_MS = 700
SWIPE_MS = 300
SCROLL_MS = 250

# Android keyevent codes: https://developer.android.com/reference/android/view/KeyEvent
ANDROID_KEYS = {
    "home": 3,
    "super": 3,
    "win": 3,
    "windows": 3,
    "cmd": 3,
    "meta": 3,
    "back": 4,
    "escape": 4,
    "esc": 4,
    "up": 19,
    "down": 20,
    "left": 21,
    "right": 22,
    "volume_up": 24,
    "volume_down": 25,
    "power": 26,
    "tab": 61,
    "space": 62,
    "enter": 66,
    "return": 66,
    "backspace": 67,
    "menu": 82,
    "pageup": 92,
    "page_up": 92,
    "pagedown": 93,
    "page_down": 93,
    "delete": 112,
    "del": 112,
    "insert": 124,
    "recents": 187,
    "app_switch": 187,
    "wake": 224,
}
ANDROID_CTRL = 113
ANDROID_LETTERS = {chr(ord("a") + i): 29 + i for i in range(26)}
ANDROID_DIGITS = {str(i): 7 + i for i in range(10)}
ANDROID_SHELL_ESCAPE = set("\\\"'$`&|;()<>?*[]~#!{}")

# Pure-stdlib probe that queries /var/run/usbmuxd for connected USB iOS devices.
_USBMUX_LIST_SCRIPT = """\
import plistlib, socket, struct
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(3)
s.connect("/var/run/usbmuxd")
body = plistlib.dumps({"MessageType": "ListDevices", "ClientVersionString": "farview", "ProgName": "farview"})
s.sendall(struct.pack("<IIII", len(body) + 16, 1, 8, 1) + body)
hdr = b""
while len(hdr) < 16:
    chunk = s.recv(16 - len(hdr))
    if not chunk:
        break
    hdr += chunk
if len(hdr) == 16:
    length = struct.unpack("<IIII", hdr)[0] - 16
    raw = b""
    while len(raw) < length:
        chunk = s.recv(length - len(raw))
        if not chunk:
            break
        raw += chunk
    for dev in plistlib.loads(raw).get("DeviceList", []):
        props = dev.get("Properties", {})
        if props.get("ConnectionType") == "USB" and props.get("SerialNumber"):
            print(props["SerialNumber"])
"""

# Persistent helper run inside pymobiledevice3's Python environment.
# Reads lines from stdin: "SNAP <max_dim>" (0 = full resolution) or "QUIT".
# Writes "READY\n", then for each SNAP writes ">III" (length, orig_w, orig_h) + PNG bytes.
_IOS_HELPER_SCRIPT = """\
import asyncio, io, os, struct, sys

async def run(serial):
    from pymobiledevice3.exceptions import UserspaceTunnelUnavailableError
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.remote.userspace_tunnel import establish_userspace_rsd
    from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
    from pymobiledevice3.services.dvt.instruments.screenshot import Screenshot
    from pymobiledevice3.services.screenshot import ScreenshotService

    try:
        from PIL import Image
    except Exception:
        Image = None

    def convert(png_bytes, max_dim):
        if Image is None:
            w, h = struct.unpack(">II", png_bytes[16:24])
            return png_bytes, w, h
        img = Image.open(io.BytesIO(png_bytes))
        orig_w, orig_h = img.size
        if img.mode != "RGB":
            img = img.convert("RGB")
        if max_dim > 0 and max(orig_w, orig_h) > max_dim:
            scale = max_dim / max(orig_w, orig_h)
            img = img.resize(
                (max(1, int(round(orig_w * scale))), max(1, int(round(orig_h * scale)))),
                Image.Resampling.BILINEAR,
            )
        out = io.BytesIO()
        img.save(out, format="PNG", compress_level=1)
        return out.getvalue(), orig_w, orig_h

    async def loop(take_shot):
        sys.stdout.buffer.write(b"READY\\n")
        sys.stdout.buffer.flush()
        reader = sys.stdin
        out = sys.stdout.buffer
        while True:
            line = await asyncio.to_thread(reader.readline)
            if not line:
                break
            parts = line.strip().split()
            if not parts or parts[0] == "QUIT":
                break
            if parts[0] == "SNAP":
                max_dim = int(parts[1]) if len(parts) > 1 else 0
                raw = await take_shot()
                png_bytes, orig_w, orig_h = await asyncio.to_thread(convert, raw, max_dim)
                out.write(struct.pack(">III", len(png_bytes), orig_w, orig_h))
                out.write(png_bytes)
                out.flush()

    try:
        rsd = await establish_userspace_rsd(serial=serial or None, remotepairing_fallback=False)
    except UserspaceTunnelUnavailableError:
        lockdown = await create_using_usbmux(serial=serial or None)
        try:
            svc = ScreenshotService(lockdown)
            await loop(svc.take_screenshot)
        finally:
            await lockdown.close()
        return

    try:
        async with DvtProvider(rsd) as dvt:
            async with Screenshot(dvt) as shot:
                await loop(shot.get_screenshot)
    finally:
        await rsd.close()

serial = sys.argv[1] if len(sys.argv) > 1 else ""
asyncio.run(run(serial))
"""

# Bootstrapper run with plain python3 (locally or over SSH) to locate pymobiledevice3
# without assuming ~/.local/bin is in the non-interactive SSH PATH.
_IOS_BOOTSTRAP_SCRIPT = """\
import os, pathlib, shutil, subprocess, sys

serial = sys.argv[1] if len(sys.argv) > 1 else ""
helper = __HELPER__
extra = [str(pathlib.Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"]
path = os.pathsep.join([os.environ.get("PATH", ""), *extra])

def find_cmd():
    try:
        import pymobiledevice3  # noqa: F401
        return [sys.executable, "-c", helper, serial]
    except Exception:
        pass
    pm3 = shutil.which("pymobiledevice3", path=path)
    if pm3:
        try:
            first = pathlib.Path(pm3).read_text(errors="ignore").splitlines()[0]
            if first.startswith("#!"):
                interp = first[2:].strip().split()
                if interp and pathlib.Path(interp[0]).exists():
                    return [*interp, "-c", helper, serial]
        except OSError:
            pass
    uvx = shutil.which("uvx", path=path)
    if uvx:
        return [uvx, "--from", "pymobiledevice3", "python3", "-c", helper, serial]
    return None

cmd = find_cmd()
if not cmd:
    sys.stderr.write("NO_PYMOBILEDEVICE3\\n")
    sys.exit(127)
os.execv(cmd[0], cmd)
"""

# Runs an arbitrary argv passed as JSON on stdin, avoiding remote shell-quoting differences
# across bash, zsh and fish and keeping typed text out of remote command lines.
_EXEC_JSON_SCRIPT = """\
import json, os, pathlib, subprocess, sys
extra = [str(pathlib.Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"]
env = dict(os.environ)
env["PATH"] = os.pathsep.join([env.get("PATH", ""), *extra])
argv = json.loads(sys.stdin.read())
proc = subprocess.run(argv, env=env)
sys.exit(proc.returncode)
"""


def _ios_bootstrap(serial: str) -> str:
    return f"import sys; sys.argv = ['ios', {serial!r}]\n" + _IOS_BOOTSTRAP_SCRIPT.replace(
        "__HELPER__", repr(_IOS_HELPER_SCRIPT)
    )


def ssh_prefix(machine: dict, timeout: int = SSH_TIMEOUT_SECONDS) -> list[str]:
    ssh = shutil.which("ssh")
    if not ssh:
        raise FarviewError("ssh is not installed.")
    command = [
        ssh,
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={timeout}",
        "-o",
        "LogLevel=ERROR",
    ]
    if machine.get("port"):
        command += ["-p", str(machine["port"])]
    if machine.get("username"):
        command += ["-l", str(machine["username"])]
    command += ["--", str(machine["host"])]
    return command


def _remote_python_c(script: str) -> list[str]:
    """Runs Python source over SSH identically across sh, bash, zsh and fish."""
    encoded = base64.b64encode(script.encode()).decode("ascii")
    loader = f"import base64;exec(base64.b64decode('{encoded}'))"
    return ["python3", "-c", f'"{loader}"']


def _run_remote_argv(
    machine: dict, argv: list[str], timeout: float = ADB_TIMEOUT_SECONDS
) -> subprocess.CompletedProcess:
    """Runs argv directly when local, or through remote python3 over SSH."""
    if not machine.get("host"):
        executable = shutil.which(argv[0])
        if not executable:
            raise FarviewError(f"{argv[0]} is not installed.")
        try:
            return subprocess.run(
                [executable, *argv[1:]],
                capture_output=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            raise FarviewError(f"{machine['name']} did not answer in time.") from None

    command = [*ssh_prefix(machine), *_remote_python_c(_EXEC_JSON_SCRIPT)]
    try:
        return subprocess.run(
            command,
            input=json.dumps(argv).encode(),
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise FarviewError(f"{machine['name']} did not answer in time.") from None


def _run_adb(
    machine: dict, args: list[str], serial: str | None = None, timeout: float = ADB_TIMEOUT_SECONDS
) -> subprocess.CompletedProcess:
    argv = ["adb"]
    if serial:
        argv += ["-s", serial]
    argv += args
    try:
        result = _run_remote_argv(machine, argv, timeout=timeout)
    except FarviewError:
        raise
    except OSError as error:
        raise FarviewError(f"Could not run adb for {machine['name']}: {error.strerror}.") from None
    if result.returncode == 127 or b"No such file or directory: 'adb'" in result.stderr:
        where = "on that computer" if machine.get("host") else "on this computer"
        raise FarviewError(f"adb is not installed {where} for {machine['name']}.")
    return result


def android_devices(machine: dict, timeout: float = SSH_TIMEOUT_SECONDS) -> list[tuple[str, str]]:
    """Connected Android USB devices as [(serial, state), ...]."""
    result = _run_adb(machine, ["devices"], timeout=timeout)
    if result.returncode != 0:
        return []
    devices: list[tuple[str, str]] = []
    for line in result.stdout.decode(errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) >= 2:
            devices.append((parts[0], parts[1]))
    return devices


def ios_devices(machine: dict, timeout: float = SSH_TIMEOUT_SECONDS) -> list[str]:
    """Connected iOS USB device UDIDs via /var/run/usbmuxd."""
    if not machine.get("host"):
        return _ios_devices_local(timeout)
    try:
        result = subprocess.run(
            [*ssh_prefix(machine, int(timeout)), "python3", "-"],
            input=_USBMUX_LIST_SCRIPT.encode(),
            capture_output=True,
            timeout=timeout + 2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    return [
        line.strip() for line in result.stdout.decode(errors="replace").splitlines() if line.strip()
    ]


def _ios_devices_local(timeout: float = SSH_TIMEOUT_SECONDS) -> list[str]:
    sock_path = os.environ.get("FARVIEW_USBMUXD", "/var/run/usbmuxd")
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(sock_path)
    except OSError:
        return []
    with sock:
        try:
            body = plistlib.dumps(
                {
                    "MessageType": "ListDevices",
                    "ClientVersionString": "farview",
                    "ProgName": "farview",
                }
            )
            sock.sendall(struct.pack("<IIII", len(body) + 16, 1, 8, 1) + body)
            header = _recv_exact(sock, 16)
            if len(header) < 16:
                return []
            length = struct.unpack("<IIII", header)[0] - 16
            payload = _recv_exact(sock, length)
            if len(payload) < length:
                return []
            data = plistlib.loads(payload)
        except (OSError, ValueError, plistlib.InvalidFileException):
            return []
    serials = []
    for dev in data.get("DeviceList", []):
        props = dev.get("Properties", {})
        if props.get("ConnectionType") == "USB" and props.get("SerialNumber"):
            serials.append(str(props["SerialNumber"]))
    return serials


def _recv_exact(sock: socket.socket, count: int) -> bytes:
    buf = bytearray()
    while len(buf) < count:
        chunk = sock.recv(count - len(buf))
        if not chunk:
            break
        buf.extend(chunk)
    return bytes(buf)


def is_reachable(machine: dict) -> bool:
    """Whether the configured USB phone is connected and ready."""
    try:
        identify_phone(machine, timeout=SSH_TIMEOUT_SECONDS)
        return True
    except FarviewError:
        return False


def is_adb_tcp(serial: str | None) -> bool:
    """Whether an adb serial is a Wi-Fi / TCP host:port target (e.g. '192.0.2.50:5555')."""
    if not serial or ":" not in serial:
        return False
    host, _, port = serial.rpartition(":")
    return bool(host) and port.isdigit() and 1 <= int(port) <= 65535


def adb_connect(machine: dict, address: str, timeout: float = SSH_TIMEOUT_SECONDS) -> bool:
    """Connects adb to a wireless debugging host:port target."""
    try:
        result = _run_adb(machine, ["connect", address], timeout=timeout)
    except FarviewError:
        return False
    if result.returncode != 0:
        return False
    out = result.stdout.decode(errors="replace").lower()
    return "connected to" in out or "already connected" in out


def identify_phone(machine: dict, timeout: float = SSH_TIMEOUT_SECONDS) -> str:
    """Returns the connected phone's USB/Wi-Fi serial or UDID, or raises FarviewError."""
    wanted = machine.get("serial")
    if machine["protocol"] == "android":
        devices = android_devices(machine, timeout=timeout)
        if wanted:
            for serial, state in devices:
                if serial == wanted:
                    if state == "device":
                        return serial
                    if state == "unauthorized":
                        raise FarviewError(f"Accept the USB debugging prompt on {machine['name']}.")
                    break
            if is_adb_tcp(wanted) and adb_connect(machine, wanted, timeout=timeout):
                devices = android_devices(machine, timeout=timeout)
                for serial, state in devices:
                    if serial == wanted:
                        if state == "device":
                            return serial
                        if state == "unauthorized":
                            raise FarviewError(
                                f"Accept the wireless debugging prompt on {machine['name']}."
                            )
                        raise FarviewError(f"{machine['name']} is {state}.")
            for serial, state in devices:
                if serial == wanted and state != "device":
                    raise FarviewError(f"{machine['name']} is {state}.")
            raise not_answering(machine)
        for serial, state in devices:
            if state == "device":
                return serial
        if any(state == "unauthorized" for _, state in devices):
            raise FarviewError(f"Accept the USB debugging prompt on {machine['name']}.")
        raise not_answering(machine)

    if machine["protocol"] == "ios":
        serials = ios_devices(machine, timeout=timeout)
        if wanted:
            if wanted in serials:
                return wanted
            raise not_answering(machine)
        if serials:
            return serials[0]
        raise not_answering(machine)

    raise FarviewError(f"{machine['name']} is not a USB phone.")


def android_screenshot(machine: dict, serial: str) -> bytes:
    result = _run_adb(machine, ["exec-out", "screencap", "-p"], serial=serial)
    if result.returncode != 0 or not result.stdout.startswith(PNG_SIGNATURE):
        raise FarviewError(
            f"Could not read the screen of {machine['name']}. "
            "Check that it is unlocked and connected over USB."
        )
    return result.stdout


def android_stream_argv(machine: dict, serial: str) -> list[str]:
    """Command that streams raw H.264 video of an Android screen to stdout."""
    adb_args = [
        "adb",
        "-s",
        serial,
        "exec-out",
        "screenrecord",
        "--output-format=h264",
        "--bit-rate",
        "2000000",
        "--time-limit=180",
        "-",
    ]
    if not machine.get("host"):
        adb = shutil.which("adb")
        if not adb:
            raise FarviewError("adb is not installed.")
        return [adb, *adb_args[1:]]
    return [*ssh_prefix(machine), *adb_args]


def _escape_android_text(text: str) -> str:
    """Escapes ASCII text for `adb shell input text`."""
    out = []
    for ch in text:
        if ch == " ":
            out.append("%s")
        elif ch in ANDROID_SHELL_ESCAPE:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _android_key_command(keys: str) -> list[str]:
    """Translates a farview key spec (such as 'enter', 'back', 'ctrl+a') to adb input args."""
    parts = [part.strip().lower() for part in keys.split("+") if part.strip()]
    if keys.endswith("+"):
        parts.append("+")
    if not parts:
        raise FarviewError("No key was given.")

    if len(parts) == 1:
        name = parts[0]
        if name in ANDROID_KEYS:
            return ["shell", "input", "keyevent", str(ANDROID_KEYS[name])]
        if name in ANDROID_LETTERS:
            return ["shell", "input", "keyevent", str(ANDROID_LETTERS[name])]
        if name in ANDROID_DIGITS:
            return ["shell", "input", "keyevent", str(ANDROID_DIGITS[name])]
        raise FarviewError(
            f"There is no phone key called {keys}. Try: enter, back, home, recents, backspace, "
            "tab, space, up, down, left, right, or ctrl+a/c/v/x/z."
        )

    if len(parts) == 2 and parts[0] in ("ctrl", "control"):
        second = parts[1]
        code = ANDROID_LETTERS.get(second) or ANDROID_DIGITS.get(second) or ANDROID_KEYS.get(second)
        if code is not None:
            return ["shell", "input", "keycombination", str(ANDROID_CTRL), str(code)]

    raise FarviewError(f"Key combination {keys} is not supported on Android.")


class IosSession:
    """Persistent rootless screenshot session for an iPhone over USB (local or over SSH)."""

    def __init__(self, machine: dict, serial: str) -> None:
        self.machine = machine
        self.serial = serial
        self.lock = threading.Lock()
        self.process: subprocess.Popen | None = None
        self._start()

    def _start(self) -> None:
        script = _ios_bootstrap(self.serial)
        if not self.machine.get("host"):
            command = [sys.executable, "-c", script]
        else:
            command = [*ssh_prefix(self.machine), *_remote_python_c(script)]

        try:
            self.process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError as error:
            raise FarviewError(
                f"Could not start iPhone capture for {self.machine['name']}: {error.strerror}."
            ) from None

        ready = self._read_line_with_timeout(IOS_START_TIMEOUT_SECONDS)
        if ready != b"READY\n":
            err = self._collect_stderr()
            self.close()
            if "NO_PYMOBILEDEVICE3" in err:
                where = "on that computer" if self.machine.get("host") else "on this computer"
                raise FarviewError(
                    f"Seeing {self.machine['name']} needs pymobiledevice3 {where}. "
                    "Install it with: uv tool install pymobiledevice3 (or pipx install pymobiledevice3)"
                )
            if "DeveloperMode" in err or "developer" in err.lower():
                raise FarviewError(
                    f"Turn on Developer Mode on {self.machine['name']} (Settings > Privacy & Security)."
                )
            raise FarviewError(
                f"Could not connect to {self.machine['name']} over USB. "
                "Check that it is unlocked, trusted and has Developer Mode enabled."
            )

    def _read_line_with_timeout(self, seconds: float) -> bytes:
        assert self.process and self.process.stdout
        result: list[bytes] = []

        def reader() -> None:
            assert self.process and self.process.stdout
            result.append(self.process.stdout.readline())

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        thread.join(seconds)
        return result[0] if result else b""

    def _read_exact(self, stream, count: int) -> bytes:
        buf = bytearray()
        while len(buf) < count:
            try:
                chunk = stream.read(count - len(buf))
            except (OSError, ValueError):
                break
            if not chunk:
                break
            buf.extend(chunk)
        return bytes(buf)

    def _collect_stderr(self) -> str:
        proc = self.process
        if not proc or not proc.stderr:
            return ""
        try:
            proc.terminate()
            _, err = proc.communicate(timeout=2)
            return err.decode(errors="replace")
        except Exception:
            return ""

    @property
    def is_open(self) -> bool:
        proc = self.process
        return proc is not None and proc.poll() is None

    def snapshot(self, max_dim: int = 0) -> tuple[bytes, tuple[int, int]]:
        """Takes one PNG screenshot and returns (png_bytes, (orig_width, orig_height))."""
        with self.lock:
            proc = self.process
            if proc is None or proc.poll() is not None or not proc.stdin or not proc.stdout:
                raise FarviewError(f"The connection to {self.machine['name']} was lost.")
            try:
                proc.stdin.write(f"SNAP {max_dim}\n".encode())
                proc.stdin.flush()
                header = self._read_exact(proc.stdout, 12)
                if len(header) < 12:
                    raise FarviewError(f"The connection to {self.machine['name']} was lost.")
                length, orig_w, orig_h = struct.unpack(">III", header)
                data = self._read_exact(proc.stdout, length)
                if len(data) < length or not data.startswith(PNG_SIGNATURE):
                    raise FarviewError(f"{self.machine['name']} sent an incomplete picture.")
                return data, (orig_w, orig_h)
            except (OSError, ValueError):
                raise FarviewError(f"The connection to {self.machine['name']} was lost.") from None

    def close(self) -> None:
        if not self.process:
            return
        proc = self.process
        self.process = None
        try:
            if proc.stdin and proc.poll() is None:
                proc.stdin.write(b"QUIT\n")
                proc.stdin.flush()
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


class PhoneScreen:
    """Agent/CLI interface to a USB-connected Android or iOS phone, matching Screen's API."""

    def __init__(self, machine: dict, expected_token: str | None = None) -> None:
        self.machine = machine
        self.protocol = machine["protocol"]
        self.serial = identify_phone(machine)
        if expected_token:
            expected_prefix = f"{self.protocol}:"
            if expected_token != f"{expected_prefix}{self.serial}":
                raise FarviewError(
                    f"Another phone is connected in place of {machine['name']}. "
                    f"If its user knows why, they can allow it again: farview {machine['id']} --agents allow"
                )
        self.ios: IosSession | None = None
        self.closed = False
        self.acted = False
        self._cached_png: bytes | None = None
        self._real_size: tuple[int, int] = (0, 0)
        try:
            if self.protocol == "ios":
                self.ios = IosSession(machine, self.serial)
            self._capture_initial()
        except BaseException:
            self.close()
            raise

    def _capture_initial(self) -> None:
        if self.protocol == "android":
            raw = android_screenshot(self.machine, self.serial)
            self._real_size = png_size(raw)
            self._cached_png = raw
        else:
            assert self.ios is not None
            raw, orig = self.ios.snapshot(max_dim=0)
            self._real_size = orig
            self._cached_png = raw

    def close(self) -> None:
        self.closed = True
        if self.ios:
            self.ios.close()
            self.ios = None

    @property
    def is_open(self) -> bool:
        if self.closed:
            return False
        if self.ios:
            return self.ios.is_open
        return True

    @property
    def size(self) -> tuple[int, int]:
        """Of the picture that agents see."""
        return shrunk(*self._real_size)

    def check_place(self, x: int, y: int) -> None:
        width, height = self.size
        if not (0 <= x < width and 0 <= y < height):
            raise FarviewError(
                f"There is no ({x}, {y}) in the picture of {self.machine['name']}, "
                f"which is {width}x{height}."
            )

    def _on_screen(self, x: int, y: int) -> tuple[int, int]:
        self.check_place(x, y)
        (width, height), (real_w, real_h) = self.size, self._real_size
        return round(x * real_w / width), round(y * real_h / height)

    def _ensure_controllable(self) -> None:
        if self.protocol != "android":
            raise FarviewError(
                f"{self.machine['name']} is view-only: iPhones over USB can be seen, not controlled."
            )

    def _fresh_png(self) -> bytes:
        if self._cached_png is not None and not self.acted:
            cached = self._cached_png
            self._cached_png = None
            return cached
        if self.acted:
            time.sleep(ACTION_SETTLE_SECONDS)
            self.acted = False
        self._cached_png = None
        if self.protocol == "android":
            raw = android_screenshot(self.machine, self.serial)
            self._real_size = png_size(raw)
            return raw
        assert self.ios is not None
        raw, orig = self.ios.snapshot(max_dim=0)
        self._real_size = orig
        return raw

    def look(self, area: tuple[int, int, int, int] | None = None) -> tuple[bytes, tuple[int, int]]:
        raw = self._fresh_png()
        if area:
            x, y, width, height = area
            self.check_place(x + width - 1, y + height - 1)
            left, top = self._on_screen(x, y)
            scale = self._real_size[0] / self.size[0]
            cw = min(max(1, round(width * scale)), self._real_size[0] - left)
            ch = min(max(1, round(height * scale)), self._real_size[1] - top)
            target = shrunk(cw, ch)
            return process_png(raw, crop=(left, top, cw, ch), target=target)
        target = shrunk(*self._real_size)
        return process_png(raw, target=target)

    def _adb_input(self, args: list[str]) -> None:
        self._ensure_controllable()
        self.acted = True
        self._cached_png = None
        result = _run_adb(self.machine, args, serial=self.serial)
        if result.returncode != 0:
            raise FarviewError(f"Could not send input to {self.machine['name']}.")

    def move(self, x: int, y: int) -> None:
        self._ensure_controllable()
        raise FarviewError(
            f"{self.machine['name']} is a touch screen and has no mouse pointer. Use click or drag."
        )

    def click(self, x: int, y: int, button: str = "left", count: int = 1) -> None:
        self._ensure_controllable()
        rx, ry = self._on_screen(x, y)
        if button == "right":
            self._adb_input(
                ["shell", "input", "swipe", str(rx), str(ry), str(rx), str(ry), str(LONG_PRESS_MS)]
            )
            return
        if button != "left":
            raise FarviewError(
                f"{self.machine['name']} only supports left click (tap) and right click (long press)."
            )
        for index in range(count):
            if index:
                time.sleep(DOUBLE_TAP_SECONDS)
            self._adb_input(["shell", "input", "tap", str(rx), str(ry)])

    def drag(self, x: int, y: int, to_x: int, to_y: int) -> None:
        self._ensure_controllable()
        x1, y1 = self._on_screen(x, y)
        x2, y2 = self._on_screen(to_x, to_y)
        self._adb_input(
            ["shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(SWIPE_MS)]
        )

    def scroll(self, x: int, y: int, direction: str, steps: int) -> None:
        self._ensure_controllable()
        rx, ry = self._on_screen(x, y)
        real_w, real_h = self._real_size
        # Swipe opposite the desired scroll direction (swiping up moves down the page).
        dist_y = min(int(real_h * 0.7), max(80, int(real_h * 0.12 * steps)))
        dist_x = min(int(real_w * 0.7), max(80, int(real_w * 0.15 * steps)))
        dx, dy = {
            "down": (0, -dist_y),
            "up": (0, dist_y),
            "right": (-dist_x, 0),
            "left": (dist_x, 0),
        }[direction]
        tx = max(1, min(real_w - 2, rx + dx))
        ty = max(1, min(real_h - 2, ry + dy))
        self._adb_input(
            ["shell", "input", "swipe", str(rx), str(ry), str(tx), str(ty), str(SCROLL_MS)]
        )

    def type(self, text: str) -> None:
        self._ensure_controllable()
        if any(ord(ch) < 32 and ch != "\n" or ord(ch) > 126 for ch in text):
            raise FarviewError(f"{self.machine['name']} can only type plain ASCII text over adb.")
        lines = text.split("\n")
        for index, line in enumerate(lines):
            if index:
                self._adb_input(["shell", "input", "keyevent", str(ANDROID_KEYS["enter"])])
            if line:
                # Split around "%s" so literal "%s" is not turned into a space by input text.
                pieces = line.split("%s")
                for p_idx, piece in enumerate(pieces):
                    if p_idx:
                        self._adb_input(["shell", "input", "text", "\\%"])
                        self._adb_input(["shell", "input", "text", "s"])
                    if piece:
                        self._adb_input(["shell", "input", "text", _escape_android_text(piece)])

    def press(self, keys: str) -> None:
        self._ensure_controllable()
        self._adb_input(_android_key_command(keys))

    def write_clipboard(self, text: str) -> None:
        self._ensure_controllable()
        raise FarviewError(f"Clipboard is not available on {self.machine['name']} over USB.")

    def read_clipboard(self) -> str:
        self._ensure_controllable()
        raise FarviewError(f"Clipboard is not available on {self.machine['name']} over USB.")

    def wait(self, seconds: float) -> None:
        time.sleep(seconds)
        self._cached_png = None

    def finish(self) -> None:
        if self.acted:
            time.sleep(ACTION_SETTLE_SECONDS)
            self.acted = False
