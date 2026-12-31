"""Authenticated TLS hub server letting phone apps see every screen this machine sees.

Exposes macOS/VNC screens, USB-connected Android and iPhone screens, live machine stats, and
Android touch/key controls over HTTPS with:
- A self-signed TLS certificate whose SHA-256 fingerprint is pinned during QR pairing
- A 256-bit random Bearer token stored in ~/.config/farview/hub/ (0600)
- Private/Tailscale client network filtering
- Lazy on-demand sessions that auto-close after idle timeout (0% CPU when nobody watches)
"""

from __future__ import annotations

import hashlib
import hmac
import io
import ipaddress
import json
import os
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .agents import allowed
from .imaging import decode_png_rgb, encode_png, encode_png_rows, fit_inside, png_size
from .machines import (
    MACHINES,
    PROJECT,
    FarviewError,
    find_machine,
    is_phone,
    load_machines,
    monitor_of,
)
from .phones import (
    ANDROID_KEYS,
    LONG_PRESS_MS,
    SWIPE_MS,
    IosSession,
    _escape_android_text,
    _run_adb,
    android_screenshot,
    identify_phone,
)
from .screen import Screen
from .stats import MachineStats, StatsStream, format_stats, stats_severity
from .vnc import VncSession

DEFAULT_HUB_PORT = 3399
SESSION_IDLE_SECONDS = 25.0
STATS_IDLE_SECONDS = 35.0
REAP_INTERVAL_SECONDS = 5.0
MIN_FRAME_CACHE_SECONDS = 0.12
SERVICE_NAME = "farview-hub.service"

ALLOWED_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),  # Tailscale CGNAT
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)

SERVICE_UNIT = """\
[Unit]
Description=Farview hub for mobile apps (phones, VNC and live stats)
After=network-online.target

[Service]
ExecStart={command}
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
"""


def _config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def hub_dir() -> Path:
    return _config_home() / "farview/hub"


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(text)


def ensure_hub_credentials(folder: Path | None = None) -> tuple[Path, Path, str]:
    """Creates (if missing) the hub TLS certificate, private key and 256-bit Bearer token."""
    target = folder or hub_dir()
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(target, 0o700)
    cert = target / "hub.crt"
    key = target / "hub.key"
    token_file = target / "hub.token"

    if not (cert.exists() and key.exists()):
        previous = os.umask(0o077)
        try:
            subprocess.run(
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-newkey",
                    "ec",
                    "-pkeyopt",
                    "ec_paramgen_curve:prime256v1",
                    "-nodes",
                    "-days",
                    "3650",
                    "-subj",
                    "/CN=farview-hub",
                    "-keyout",
                    str(key),
                    "-out",
                    str(cert),
                ],
                check=True,
                capture_output=True,
            )
        except (OSError, subprocess.CalledProcessError):
            raise FarviewError(
                "openssl could not create a hub certificate. Is it installed?"
            ) from None
        finally:
            os.umask(previous)

    if token_file.exists():
        token = token_file.read_text().strip()
    else:
        token = secrets.token_urlsafe(32)
        _write_private(token_file, token + "\n")
    return cert, key, token


def hub_fingerprint(cert_path: Path | None = None) -> str:
    """Returns the SHA-256 fingerprint of the hub certificate in aa:bb:... form."""
    path = cert_path or (hub_dir() / "hub.crt")
    pem = path.read_text()
    der = ssl.PEM_cert_to_DER_cert(pem)
    digest = hashlib.sha256(der).hexdigest()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def hub_hosts() -> list[str]:
    """Returns reachable Tailscale and LAN IPv4 addresses for this computer."""
    hosts: list[str] = []
    tailscale = shutil.which("tailscale")
    if tailscale:
        try:
            res = subprocess.run([tailscale, "ip", "-4"], capture_output=True, text=True, timeout=3)
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    addr = line.strip()
                    if addr and addr not in hosts:
                        hosts.append(addr)
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 80))
            local = probe.getsockname()[0]
            if local and not local.startswith("127.") and local not in hosts:
                hosts.append(local)
    except OSError:
        pass
    return hosts


def hub_pairing_info(port: int = DEFAULT_HUB_PORT, folder: Path | None = None) -> dict | None:
    """Returns hub pairing block for QR codes when hub credentials exist on this machine."""
    target = folder or hub_dir()
    cert = target / "hub.crt"
    token_file = target / "hub.token"
    if not (cert.exists() and token_file.exists()):
        return None
    hosts = hub_hosts()
    if not hosts:
        return None
    token = token_file.read_text().strip()
    if not token:
        return None
    return {
        "name": socket.gethostname(),
        "hosts": hosts,
        "port": port,
        "token": token,
        "certificate": hub_fingerprint(cert),
    }


def is_allowed_client(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return any(ip in net for net in ALLOWED_NETWORKS)
    except ValueError:
        return False


def _encode_image(png_bytes: bytes, max_w: int, max_h: int) -> tuple[bytes, str, int, int]:
    """Scales a PNG to fit (max_w, max_h) and encodes as JPEG (if PIL is available) or PNG."""
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(png_bytes))
        orig_w, orig_h = img.size
        if img.mode != "RGB":
            img = img.convert("RGB")
        tw, th = fit_inside(orig_w, orig_h, max_w, max_h)
        if (tw, th) != (orig_w, orig_h):
            img = img.resize((tw, th), Image.Resampling.BILINEAR)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=80, optimize=False)
        return out.getvalue(), "image/jpeg", orig_w, orig_h
    except Exception:
        orig_w, orig_h = png_size(png_bytes)
        tw, th = fit_inside(orig_w, orig_h, max_w, max_h)
        rgb, rw, rh = decode_png_rgb(png_bytes, target=(tw, th))
        return encode_png(rgb, rw, rh, level=1), "image/png", orig_w, orig_h


def _encode_vnc_frame(session: VncSession, max_w: int, max_h: int) -> tuple[bytes, str, int, int]:
    orig_w, orig_h = session.width, session.height
    tw, th = fit_inside(orig_w, orig_h, max_w, max_h)
    try:
        from PIL import Image

        img = Image.frombuffer("RGBX", (orig_w, orig_h), session.pixels, "raw", "RGBX", 0, 1)
        img = img.convert("RGB")
        if (tw, th) != (orig_w, orig_h):
            img = img.resize((tw, th), Image.Resampling.BILINEAR)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=80, optimize=False)
        return out.getvalue(), "image/jpeg", orig_w, orig_h
    except Exception:
        return session.frame_png(max_w, max_h), "image/png", orig_w, orig_h


def _encode_rdp_frame(screen: Screen, max_w: int, max_h: int) -> tuple[bytes, str, int, int]:
    orig_w, orig_h = screen.session.size
    tw, th = fit_inside(orig_w, orig_h, max_w, max_h)
    rows = screen.session.picture(0, 0, orig_w, orig_h, tw, th)
    png_bytes = encode_png_rows(rows, tw, th, level=1)
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(png_bytes))
        if img.mode != "RGB":
            img = img.convert("RGB")
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=80, optimize=False)
        return out.getvalue(), "image/jpeg", orig_w, orig_h
    except Exception:
        return png_bytes, "image/png", orig_w, orig_h


class HubPool:
    """Manages on-demand sessions and stats streams with automatic idle shutdown."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.key_locks: dict[str, threading.Lock] = {}
        self.vnc_sessions: dict[str, tuple[VncSession, float]] = {}
        self.vnc_refused_mtime: dict[str, float] = {}
        self.ios_sessions: dict[str, tuple[IosSession, float]] = {}
        self.rdp_sessions: dict[str, tuple[Screen, float]] = {}
        self.frame_cache: dict[str, tuple[float, bytes, str, int, int]] = {}
        self.stats_streams: dict[str, StatsStream] = {}
        self.machine_stats: dict[str, MachineStats] = {}
        self.last_stats_touch = 0.0
        self.stop_event = threading.Event()
        self.reaper = threading.Thread(target=self._reap_loop, daemon=True)
        self.reaper.start()

    def _lock_for(self, key: str) -> threading.Lock:
        with self.lock:
            lock = self.key_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self.key_locks[key] = lock
            return lock

    def _ensure_stats(self, machines: list[dict]) -> None:
        now = time.monotonic()
        with self.lock:
            self.last_stats_touch = now
            active_ids = {m["id"] for m in machines}
            for mid in list(self.stats_streams):
                if mid not in active_ids:
                    self.stats_streams.pop(mid).close()
                    self.machine_stats.pop(mid, None)
            for machine in machines:
                mid = machine["id"]
                if mid not in self.stats_streams:
                    self.stats_streams[mid] = StatsStream(
                        machine,
                        on_stats=lambda st, m_id=mid: self._on_stats(m_id, st),
                    )

    def _on_stats(self, machine_id: str, stats: MachineStats) -> None:
        with self.lock:
            self.machine_stats[machine_id] = stats

    def list_targets(self) -> list[dict]:
        machines = load_machines()
        self._ensure_stats(machines)
        with self.lock:
            snapshot = dict(self.machine_stats)
        items: list[dict] = []
        for machine in machines:
            mid = machine["id"]
            proto = machine["protocol"]
            st = snapshot.get(mid)
            entry: dict = {
                "id": mid,
                "name": machine["name"],
                "protocol": proto,
                "monitors": 1 if is_phone(machine) else machine.get("monitors", 1),
                "controllable": proto == "android",
            }
            if machine.get("fps") is not None:
                entry["fps"] = machine["fps"]
            if st is not None:
                text = format_stats(st)
                if text:
                    entry["stats"] = {"text": text, "severity": stats_severity(st)}
            items.append(entry)
        return items

    def grab_screen(
        self, machine_id: str, monitor: int, max_w: int, max_h: int
    ) -> tuple[bytes, str, int, int, bool]:
        machine = find_machine(machine_id)
        proto = machine["protocol"]
        cache_key = f"{machine_id}:{monitor}:{max_w}x{max_h}"
        now = time.monotonic()
        with self.lock:
            cached = self.frame_cache.get(cache_key)
            if cached and now - cached[0] < MIN_FRAME_CACHE_SECONDS:
                return cached[1], cached[2], cached[3], cached[4], proto == "android"

        lock = self._lock_for(f"{machine_id}:{monitor}")
        with lock:
            if proto == "vnc":
                data, mime, ow, oh = self._grab_vnc(machine, max_w, max_h)
            elif proto == "android":
                data, mime, ow, oh = self._grab_android(machine, max_w, max_h)
            elif proto == "ios":
                data, mime, ow, oh = self._grab_ios(machine, max_w, max_h)
            elif proto == "rdp":
                data, mime, ow, oh = self._grab_rdp(machine, monitor, max_w, max_h)
            else:
                raise FarviewError(f"Unsupported screen type for {machine['name']}.")

        with self.lock:
            self.frame_cache[cache_key] = (time.monotonic(), data, mime, ow, oh)
        return data, mime, ow, oh, proto == "android"

    def _grab_vnc(self, machine: dict, max_w: int, max_h: int) -> tuple[bytes, str, int, int]:
        mid = machine["id"]
        try:
            mtime = MACHINES.stat().st_mtime
        except OSError:
            mtime = 0.0
        with self.lock:
            refused_at = self.vnc_refused_mtime.get(mid)
            if refused_at is not None and refused_at == mtime:
                raise FarviewError(
                    f"{machine['name']} refused the user name or password in machines.json."
                )
            existing = self.vnc_sessions.get(mid)
            session = existing[0] if existing else None

        try:
            if session is None or not session.is_open:
                session = VncSession(machine)
                with self.lock:
                    self.vnc_refused_mtime.pop(mid, None)
                    self.vnc_sessions[mid] = (session, time.monotonic())
            session.update()
            with self.lock:
                self.vnc_sessions[mid] = (session, time.monotonic())
            return _encode_vnc_frame(session, max_w, max_h)
        except FarviewError as error:
            with self.lock:
                entry = self.vnc_sessions.pop(mid, None)
                if "refused the user name or password" in str(error):
                    self.vnc_refused_mtime[mid] = mtime
            if entry:
                entry[0].close()
            raise

    def _grab_android(self, machine: dict, max_w: int, max_h: int) -> tuple[bytes, str, int, int]:
        serial = identify_phone(machine)
        raw = android_screenshot(machine, serial)
        return _encode_image(raw, max_w, max_h)

    def _grab_ios(self, machine: dict, max_w: int, max_h: int) -> tuple[bytes, str, int, int]:
        mid = machine["id"]
        with self.lock:
            existing = self.ios_sessions.get(mid)
            session = existing[0] if existing else None
        try:
            if session is None or not session.is_open:
                serial = identify_phone(machine)
                session = IosSession(machine, serial)
                with self.lock:
                    self.ios_sessions[mid] = (session, time.monotonic())
            png_bytes, (orig_w, orig_h) = session.snapshot(max_dim=max(max_w, max_h))
            with self.lock:
                self.ios_sessions[mid] = (session, time.monotonic())
            data, mime, _, _ = _encode_image(png_bytes, max_w, max_h)
            return data, mime, orig_w, orig_h
        except FarviewError:
            with self.lock:
                entry = self.ios_sessions.pop(mid, None)
            if entry:
                entry[0].close()
            raise

    def _grab_rdp(
        self, machine: dict, monitor: int, max_w: int, max_h: int
    ) -> tuple[bytes, str, int, int]:
        fingerprint = allowed().get(machine["id"])
        if not fingerprint:
            raise FarviewError(
                f"Run 'farview {machine['id']} --agents allow' on the hub to preview {machine['name']}."
            )
        key = f"{machine['id']}:{monitor}"
        with self.lock:
            existing = self.rdp_sessions.get(key)
            screen = existing[0] if existing else None
        try:
            just_opened = False
            if screen is None or not screen.is_open:
                screen = Screen(monitor_of(machine, monitor), fingerprint)
                just_opened = True
                with self.lock:
                    self.rdp_sessions[key] = (screen, time.monotonic())
            if just_opened:
                screen.session.suppress(True)
            else:
                screen.session.sample_frame(timeout=0.6)
            with self.lock:
                self.rdp_sessions[key] = (screen, time.monotonic())
            return _encode_rdp_frame(screen, max_w, max_h)
        except FarviewError:
            with self.lock:
                entry = self.rdp_sessions.pop(key, None)
            if entry:
                entry[0].close()
            raise

    def control(self, machine_id: str, payload: dict) -> None:
        machine = find_machine(machine_id)
        if machine["protocol"] != "android":
            raise FarviewError(f"{machine['name']} is view-only through the hub.")
        serial = identify_phone(machine)
        action = str(payload.get("action", "")).lower()
        if action == "tap":
            x, y = int(payload["x"]), int(payload["y"])
            _run_adb(machine, ["shell", "input", "tap", str(x), str(y)], serial=serial)
        elif action == "long_press":
            x, y = int(payload["x"]), int(payload["y"])
            _run_adb(
                machine,
                ["shell", "input", "swipe", str(x), str(y), str(x), str(y), str(LONG_PRESS_MS)],
                serial=serial,
            )
        elif action == "swipe":
            x1, y1 = int(payload["x1"]), int(payload["y1"])
            x2, y2 = int(payload["x2"]), int(payload["y2"])
            ms = max(50, min(2000, int(payload.get("ms", SWIPE_MS))))
            _run_adb(
                machine,
                ["shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms)],
                serial=serial,
            )
        elif action == "key":
            name = str(payload.get("name", "")).lower()
            code = ANDROID_KEYS.get(name)
            if code is None:
                raise FarviewError(f"Unknown key: {name}")
            _run_adb(machine, ["shell", "input", "keyevent", str(code)], serial=serial)
        elif action == "type":
            text = str(payload.get("text", ""))
            if text:
                _run_adb(
                    machine,
                    ["shell", "input", "text", _escape_android_text(text)],
                    serial=serial,
                )
        else:
            raise FarviewError(f"Unknown action: {action}")

    def _reap_loop(self) -> None:
        while not self.stop_event.wait(REAP_INTERVAL_SECONDS):
            now = time.monotonic()
            to_close: list = []
            with self.lock:
                for store in (self.vnc_sessions, self.ios_sessions, self.rdp_sessions):
                    for key in list(store):
                        sess, touched = store[key]
                        if now - touched > SESSION_IDLE_SECONDS:
                            store.pop(key)
                            to_close.append(sess)
                if self.stats_streams and now - self.last_stats_touch > STATS_IDLE_SECONDS:
                    for mid in list(self.stats_streams):
                        to_close.append(self.stats_streams.pop(mid))
                for key in list(self.frame_cache):
                    if now - self.frame_cache[key][0] > 5.0:
                        self.frame_cache.pop(key, None)
            for item in to_close:
                try:
                    item.close()
                except Exception:
                    pass

    def close(self) -> None:
        self.stop_event.set()
        to_close: list = []
        with self.lock:
            for store in (self.vnc_sessions, self.ios_sessions, self.rdp_sessions):
                for sess, _ in store.values():
                    to_close.append(sess)
                store.clear()
            for st in self.stats_streams.values():
                to_close.append(st)
            self.stats_streams.clear()
        for item in to_close:
            try:
                item.close()
            except Exception:
                pass


class HubServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        token: str,
        pool: HubPool,
        restrict_networks: bool = True,
    ) -> None:
        self.token = token
        self.pool = pool
        self.restrict_networks = restrict_networks
        super().__init__(server_address, HubRequestHandler)


class HubRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        return  # Keep stdout/journal quiet and never log tokens or paths.

    def _send_json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _authorize(self) -> bool:
        server: HubServer = self.server  # type: ignore[assignment]
        peer = self.client_address[0]
        if server.restrict_networks and not is_allowed_client(peer):
            self._send_json(403, {"error": "Client network is not allowed."})
            return False
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            self._send_json(401, {"error": "Authentication required."})
            return False
        presented = auth[7:].strip()
        if not hmac.compare_digest(presented, server.token):
            self._send_json(401, {"error": "Invalid token."})
            return False
        return True

    def do_GET(self) -> None:
        if not self._authorize():
            return
        server: HubServer = self.server  # type: ignore[assignment]
        parsed = urlparse(self.path)
        parts = [p for p in parsed.path.split("/") if p]
        try:
            if parts == ["api", "targets"]:
                self._send_json(200, {"targets": server.pool.list_targets()})
            elif len(parts) == 3 and parts[0] == "api" and parts[1] == "screen":
                qs = parse_qs(parsed.query)
                monitor = max(1, int(qs.get("monitor", ["1"])[0]))
                max_w = max(160, min(1920, int(qs.get("max_w", ["720"])[0])))
                max_h = max(160, min(1920, int(qs.get("max_h", ["720"])[0])))
                data, mime, ow, oh, controllable = server.pool.grab_screen(
                    parts[2], monitor, max_w, max_h
                )
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Farview-Width", str(ow))
                self.send_header("X-Farview-Height", str(oh))
                self.send_header("X-Farview-Control", "1" if controllable else "0")
                self.end_headers()
                self.wfile.write(data)
            else:
                self._send_json(404, {"error": "Not found."})
        except FarviewError as error:
            self._send_json(503, {"error": str(error)})
        except (ValueError, KeyError):
            self._send_json(400, {"error": "Invalid request parameters."})
        except Exception:
            self._send_json(500, {"error": "Internal hub error."})

    def do_POST(self) -> None:
        if not self._authorize():
            return
        server: HubServer = self.server  # type: ignore[assignment]
        parsed = urlparse(self.path)
        parts = [p for p in parsed.path.split("/") if p]
        if not (len(parts) == 3 and parts[0] == "api" and parts[1] == "control"):
            self._send_json(404, {"error": "Not found."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 65536:
                self._send_json(400, {"error": "Invalid body size."})
                return
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(payload, dict):
                self._send_json(400, {"error": "JSON object expected."})
                return
            server.pool.control(parts[2], payload)
            self._send_json(200, {"ok": True})
        except FarviewError as error:
            self._send_json(400, {"error": str(error)})
        except (ValueError, KeyError):
            self._send_json(400, {"error": "Invalid control payload."})
        except Exception:
            self._send_json(500, {"error": "Internal hub error."})


def create_server(
    host: str = "0.0.0.0",
    port: int = DEFAULT_HUB_PORT,
    folder: Path | None = None,
    restrict_networks: bool = True,
) -> tuple[HubServer, str]:
    cert, key, token = ensure_hub_credentials(folder)
    pool = HubPool()
    server = HubServer((host, port), token, pool, restrict_networks=restrict_networks)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    return server, hub_fingerprint(cert)


def serve(host: str = "0.0.0.0", port: int = DEFAULT_HUB_PORT) -> None:
    server, fp = create_server(host=host, port=port)

    def stop(_sig: int, _frame: object) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)

    print(f"farview hub listening on https://{host}:{port} (sha256 {fp[:23]}...)", flush=True)
    try:
        server.serve_forever()
    finally:
        server.pool.close()
        server.server_close()


def install_service(port: int = DEFAULT_HUB_PORT) -> None:
    """Installs and starts a systemd user service so the hub runs automatically on login."""
    ensure_hub_credentials()
    systemctl = shutil.which("systemctl")
    if not systemctl:
        raise FarviewError("systemctl is not installed.")
    unit_dir = _config_home() / "systemd/user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    command = f"/usr/bin/python3 {PROJECT / 'bin/farview'} --serve --serve-port {port}"
    (unit_dir / SERVICE_NAME).write_text(SERVICE_UNIT.format(command=command))
    subprocess.run([systemctl, "--user", "daemon-reload"], check=True)
    subprocess.run([systemctl, "--user", "enable", "--now", SERVICE_NAME], check=True)
    print(f"enabled and started {SERVICE_NAME} on port {port}")
