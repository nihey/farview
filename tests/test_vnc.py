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
from farview.vnc import ENC_ZLIB, SEC_ARD, SEC_NONE, VncSession  # noqa: E402


class FakeVncServer:
    """Minimal RFB 3.8 server supporting Security None (1) and ARD (30) + Zlib frames."""

    def __init__(self, sec_type: int = SEC_NONE, accept_auth: bool = True) -> None:
        self.sec_type = sec_type
        self.accept_auth = accept_auth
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
        try:
            client, _ = self.server.accept()
        except OSError:
            return
        with client:
            try:
                client.sendall(b"RFB 003.889\n")
                self._recv_exact(client, 12)
                client.sendall(bytes([1, self.sec_type]))
                chosen = self._recv_exact(client, 1)[0]
                assert chosen == self.sec_type
                if self.sec_type == SEC_ARD:
                    # Small valid DH prime (16 bytes) for fast hermetic testing.
                    prime = (1 << 127) - 1
                    key_len = 16
                    client.sendall(struct.pack(">HH", 2, key_len))
                    client.sendall(prime.to_bytes(key_len, "big"))
                    client.sendall(pow(2, 7, prime).to_bytes(key_len, "big"))
                    self._recv_exact(client, 128 + key_len)
                client.sendall(struct.pack(">I", 0 if self.accept_auth else 1))
                if not self.accept_auth:
                    return
                # ClientInit
                self._recv_exact(client, 1)
                w, h = 20, 10
                client.sendall(struct.pack(">HH", w, h) + bytes(16) + struct.pack(">I", 3) + b"Mac")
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
                # Wait briefly so client finishes reading before close.
                client.settimeout(1.0)
                try:
                    client.recv(1)
                except OSError:
                    pass
            except (OSError, EOFError):
                pass

    def close(self) -> None:
        self.server.close()


class VncTest(unittest.TestCase):
    def test_reads_zlib_frame_over_apple_ard(self) -> None:
        srv = FakeVncServer(sec_type=SEC_ARD, accept_auth=True)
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

    def test_reports_refused_login(self) -> None:
        srv = FakeVncServer(sec_type=SEC_ARD, accept_auth=False)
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
