"""Tests for the VNC (RFB 3.8 + Apple ARD) overview client."""

import hashlib
import socket
import struct
import sys
import threading
import unittest
import zlib
from pathlib import Path

from test_agents import BLUE, RED, Picture

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from farview.machines import FarviewError  # noqa: E402
from farview.vnc import ENC_ZLIB, SEC_ARD, SEC_NONE, SEC_VNC, VncSession  # noqa: E402


class FakeVncServer:
    """Minimal RFB 3.8 server supporting None (1), VNC (2), and ARD (30) + Zlib frames."""

    def __init__(
        self,
        sec_types: list[int] | None = None,
        accept_types: set[int] | None = None,
    ) -> None:
        self.sec_types = sec_types if sec_types is not None else [SEC_NONE]
        self.accept_types = accept_types if accept_types is not None else set(self.sec_types)
        self.attempts: list[int] = []
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _recv_exact(self, sock: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise EOFError
            buf.extend(chunk)
        return bytes(buf)

    def _serve(self) -> None:
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            with client:
                try:
                    client.sendall(b"RFB 003.889\n")
                    self._recv_exact(client, 12)
                    client.sendall(bytes([len(self.sec_types)] + self.sec_types))
                    chosen = self._recv_exact(client, 1)[0]
                    self.attempts.append(chosen)
                    if chosen == SEC_ARD:
                        prime = (1 << 127) - 1
                        key_len = 16
                        client.sendall(struct.pack(">HH", 2, key_len))
                        client.sendall(prime.to_bytes(key_len, "big"))
                        client.sendall(pow(2, 7, prime).to_bytes(key_len, "big"))
                        self._recv_exact(client, 128 + key_len)
                    elif chosen == SEC_VNC:
                        client.sendall(bytes(range(16)))
                        self._recv_exact(client, 16)
                    accepted = chosen in self.accept_types
                    client.sendall(struct.pack(">I", 0 if accepted else 1))
                    if not accepted:
                        continue
                    # ClientInit
                    self._recv_exact(client, 1)
                    w, h = 20, 10
                    client.sendall(
                        struct.pack(">HH", w, h) + bytes(16) + struct.pack(">I", 3) + b"Mac"
                    )
                    # SetPixelFormat (20 bytes) + SetEncodings (4 + 2*4 bytes)
                    self._recv_exact(client, 20)
                    self._recv_exact(client, 12)
                    # FramebufferUpdateRequest (10 bytes)
                    self._recv_exact(client, 10)
                    raw = bytearray()
                    for _ in range(h):
                        for x in range(w):
                            r, g, b = RED if x < w // 2 else BLUE
                            raw.extend((r, g, b, 255))
                    comp = zlib.compress(bytes(raw))
                    header = struct.pack(">BBH", 0, 0, 1)
                    rect = struct.pack(">HHHHiI", 0, 0, w, h, ENC_ZLIB, len(comp))
                    client.sendall(header + rect + comp)
                    client.settimeout(1.0)
                    try:
                        client.recv(1)
                    except OSError:
                        pass
                    return
                except (OSError, EOFError):
                    pass

    def close(self) -> None:
        self.server.close()


class VncTest(unittest.TestCase):
    def test_reads_zlib_frame_over_apple_ard(self) -> None:
        srv = FakeVncServer(sec_types=[SEC_ARD], accept_types={SEC_ARD})
        self.addCleanup(srv.close)
        machine = {
            "id": "mac",
            "name": "MacBook",
            "protocol": "vnc",
            "host": "127.0.0.1",
            "port": srv.port,
            "username": "alice",
            "password": "secret",
        }
        session = VncSession(machine)
        self.addCleanup(session.close)
        self.assertTrue(session.update())
        pic = Picture(session.frame_png(20, 10))
        self.assertEqual(pic.size, (20, 10))
        self.assertEqual(pic.at(2, 2), RED)
        self.assertEqual(pic.at(18, 2), BLUE)

    def test_falls_back_from_ard_to_vnc_password(self) -> None:
        srv = FakeVncServer(sec_types=[SEC_ARD, SEC_VNC], accept_types={SEC_VNC})
        self.addCleanup(srv.close)
        machine = {
            "id": "mac",
            "name": "MacBook",
            "protocol": "vnc",
            "host": "127.0.0.1",
            "port": srv.port,
            "username": "alice",
            "password": "vncpassword",
        }
        session = VncSession(machine)
        self.addCleanup(session.close)
        self.assertTrue(session.update())
        self.assertEqual(srv.attempts, [SEC_ARD, SEC_VNC])

    def test_reports_refused_login(self) -> None:
        srv = FakeVncServer(sec_types=[SEC_ARD], accept_types=set())
        self.addCleanup(srv.close)
        machine = {
            "id": "mac",
            "name": "MacBook",
            "protocol": "vnc",
            "host": "127.0.0.1",
            "port": srv.port,
            "username": "alice",
            "password": "wrong",
        }
        with self.assertRaisesRegex(FarviewError, "refused the user name or password"):
            VncSession(machine)


if __name__ == "__main__":
    unittest.main()
