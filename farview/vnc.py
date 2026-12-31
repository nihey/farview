"""Minimal VNC (RFB 3.8) viewer client for live macOS / VNC overview tiles.

Supports Apple Remote Desktop authentication (security type 30, DH + AES-128-ECB), classic VNC
password auth (type 2, DES), and no auth (type 1), with Zlib (6) and Raw (0) encodings. Uses
only the Python standard library and OpenSSL's libcrypto via ctypes.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import hashlib
import io
import os
import shutil
import socket
import struct
import subprocess
import zlib

from .imaging import encode_png, fit_inside
from .machines import FarviewError, not_answering, port_of

CONNECT_TIMEOUT_SECONDS = 5
IO_TIMEOUT_SECONDS = 10

SEC_NONE = 1
SEC_VNC = 2
SEC_ARD = 30

ENC_RAW = 0
ENC_ZLIB = 6

# Remember which VNC security type worked for (host, port) so reconnects skip failed retries.
_PREFERRED_AUTH: dict[tuple[str, int], int] = {}


def _load_crypto() -> ctypes.CDLL:
    for candidate in (
        ctypes.util.find_library("crypto"),
        "libcrypto.so.3",
        "libcrypto.so.1.1",
        "libcrypto.dylib",
    ):
        if not candidate:
            continue
        try:
            lib = ctypes.CDLL(candidate)
            lib.EVP_CIPHER_CTX_new.restype = ctypes.c_void_p
            lib.EVP_CIPHER_CTX_free.argtypes = [ctypes.c_void_p]
            lib.EVP_aes_128_ecb.restype = ctypes.c_void_p
            lib.EVP_des_ecb.restype = ctypes.c_void_p
            lib.EVP_EncryptInit_ex.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_void_p,
            ]
            lib.EVP_CIPHER_CTX_set_padding.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.EVP_EncryptUpdate.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.POINTER(ctypes.c_int),
                ctypes.c_char_p,
                ctypes.c_int,
            ]
            if hasattr(lib, "OSSL_PROVIDER_load"):
                lib.OSSL_PROVIDER_load.restype = ctypes.c_void_p
                lib.OSSL_PROVIDER_load.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            return lib
        except OSError:
            continue
    raise FarviewError("OpenSSL libcrypto is required for VNC authentication.")


def _ecb_encrypt(cipher_name: str, key: bytes, data: bytes) -> bytes:
    lib = _load_crypto()
    if cipher_name == "des" and hasattr(lib, "OSSL_PROVIDER_load"):
        lib.OSSL_PROVIDER_load(None, b"default")
        lib.OSSL_PROVIDER_load(None, b"legacy")
    cipher = lib.EVP_aes_128_ecb() if cipher_name == "aes" else lib.EVP_des_ecb()
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise FarviewError("Could not initialize VNC encryption.")
    try:
        if lib.EVP_EncryptInit_ex(ctx, cipher, None, key, None) != 1:
            raise FarviewError("VNC encryption failed.")
        lib.EVP_CIPHER_CTX_set_padding(ctx, 0)
        out = ctypes.create_string_buffer(len(data))
        outlen = ctypes.c_int()
        if lib.EVP_EncryptUpdate(ctx, out, ctypes.byref(outlen), data, len(data)) != 1:
            raise FarviewError("VNC encryption failed.")
        return out.raw[: outlen.value]
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)


def _pad64(text: str) -> bytes:
    raw = text.encode("utf-8")[:63] + b"\x00"
    return raw + os.urandom(64 - len(raw))


def _recv_exact(sock: socket.socket, count: int) -> bytes:
    buf = bytearray()
    while len(buf) < count:
        chunk = sock.recv(count - len(buf))
        if not chunk:
            raise EOFError("connection closed")
        buf.extend(chunk)
    return bytes(buf)


class VncSession:
    """View-only RFB 3.8 session keeping an RGBX framebuffer updated on request."""

    def __init__(self, machine: dict) -> None:
        self.machine = machine
        self.sock: socket.socket | None = None
        self.width = 0
        self.height = 0
        self.pixels = bytearray()
        self.zstream = zlib.decompressobj()
        self.has_frame = False
        self._connect()

    @property
    def is_open(self) -> bool:
        return self.sock is not None

    def _open_and_list_types(self) -> tuple[socket.socket, list[int]]:
        try:
            sock = socket.create_connection(
                (self.machine["host"], port_of(self.machine)), CONNECT_TIMEOUT_SECONDS
            )
            sock.settimeout(IO_TIMEOUT_SECONDS)
        except OSError:
            raise not_answering(self.machine) from None

        self.sock = sock
        try:
            banner = _recv_exact(sock, 12)
        except EOFError:
            self.close()
            raise FarviewError(
                f"{self.machine['name']} closed the connection at once "
                "(macOS temporarily locks out repeated failed logins; wait ~2 minutes)."
            ) from None
        if not banner.startswith(b"RFB "):
            self.close()
            raise FarviewError(f"{self.machine['name']} did not speak VNC.")
        sock.sendall(b"RFB 003.008\n")

        count = _recv_exact(sock, 1)[0]
        if count == 0:
            self.close()
            raise FarviewError(f"{self.machine['name']} refused the VNC connection.")
        return sock, list(_recv_exact(sock, count))

    def _auth_candidates(self, types: list[int]) -> list[int]:
        key = (self.machine["host"], port_of(self.machine))
        preferred = _PREFERRED_AUTH.get(key)
        order: list[int] = []
        if preferred in types:
            order.append(preferred)
        if SEC_ARD in types and self.machine.get("username") and SEC_ARD not in order:
            order.append(SEC_ARD)
        if SEC_VNC in types and SEC_VNC not in order:
            order.append(SEC_VNC)
        if SEC_NONE in types and SEC_NONE not in order:
            order.append(SEC_NONE)
        return order

    def _authenticate(self, sock: socket.socket, auth_type: int) -> bool:
        if auth_type == SEC_ARD:
            return self._auth_ard(sock)
        if auth_type == SEC_VNC:
            return self._auth_vnc(sock)
        if auth_type == SEC_NONE:
            sock.sendall(bytes([SEC_NONE]))
            return self._check_auth_result(sock)
        return False

    def _connect(self) -> None:
        key = (self.machine["host"], port_of(self.machine))
        try:
            sock, types = self._open_and_list_types()
            candidates = self._auth_candidates(types)
            if not candidates:
                raise FarviewError(f"{self.machine['name']} requires an unsupported VNC login.")

            authed = False
            for idx, auth_type in enumerate(candidates):
                if idx > 0:
                    self.close()
                    sock, types = self._open_and_list_types()
                    if auth_type not in types:
                        continue
                if self._authenticate(sock, auth_type):
                    _PREFERRED_AUTH[key] = auth_type
                    authed = True
                    break
            if not authed:
                _PREFERRED_AUTH.pop(key, None)
                raise FarviewError(
                    f"{self.machine['name']} refused the user name or password in machines.json."
                )

            # ClientInit: shared = 1 so existing viewers (e.g. Remmina) are not disconnected.
            sock.sendall(b"\x01")
            w, h = struct.unpack(">HH", _recv_exact(sock, 4))
            _recv_exact(sock, 16)  # default pixel format
            name_len = struct.unpack(">I", _recv_exact(sock, 4))[0]
            if name_len:
                _recv_exact(sock, name_len)
            if w < 1 or h < 1:
                raise FarviewError(f"{self.machine['name']} sent an empty screen.")
            self.width, self.height = w, h
            self.pixels = bytearray(w * h * 4)

            # Request 32-bit RGBX (little-endian: R at +0, G at +1, B at +2).
            sock.sendall(
                struct.pack(">BBBBBBBBHHHBBBxxx", 0, 0, 0, 0, 32, 24, 0, 1, 255, 255, 255, 0, 8, 16)
            )
            # Prefer Zlib (6) with Raw (0) fallback.
            sock.sendall(struct.pack(">BBHii", 2, 0, 2, ENC_ZLIB, ENC_RAW))
        except FarviewError:
            self.close()
            raise
        except (OSError, EOFError, struct.error):
            self.close()
            raise FarviewError(f"The VNC connection to {self.machine['name']} was lost.") from None

    def _auth_ard(self, sock: socket.socket) -> bool:
        sock.sendall(bytes([SEC_ARD]))
        generator, key_len = struct.unpack(">HH", _recv_exact(sock, 4))
        prime = int.from_bytes(_recv_exact(sock, key_len), "big")
        server_pub = int.from_bytes(_recv_exact(sock, key_len), "big")
        priv = int.from_bytes(os.urandom(key_len), "big") % (prime - 2) + 1
        client_pub = pow(generator, priv, prime).to_bytes(key_len, "big")
        shared = pow(server_pub, priv, prime).to_bytes(key_len, "big")
        aes_key = hashlib.md5(shared).digest()
        plaintext = _pad64(self.machine["username"]) + _pad64(self.machine["password"])
        encrypted = _ecb_encrypt("aes", aes_key, plaintext)
        sock.sendall(encrypted + client_pub)
        return self._check_auth_result(sock)

    def _auth_vnc(self, sock: socket.socket) -> bool:
        sock.sendall(bytes([SEC_VNC]))
        challenge = _recv_exact(sock, 16)
        raw_key = self.machine["password"].encode("latin-1", "ignore")[:8].ljust(8, b"\x00")
        rev_key = bytes(int(f"{b:08b}"[::-1], 2) for b in raw_key)
        sock.sendall(_ecb_encrypt("des", rev_key, challenge))
        return self._check_auth_result(sock)

    def _check_auth_result(self, sock: socket.socket) -> bool:
        result = struct.unpack(">I", _recv_exact(sock, 4))[0]
        return result == 0

    def update(self) -> bool:
        """Requests one framebuffer update and applies it. Returns True when pixels changed."""
        sock = self.sock
        if not sock:
            raise FarviewError(f"The VNC connection to {self.machine['name']} was lost.")
        try:
            incremental = 1 if self.has_frame else 0
            sock.sendall(struct.pack(">BBHHHH", 3, incremental, 0, 0, self.width, self.height))
            while True:
                msg_type = _recv_exact(sock, 1)[0]
                if msg_type == 0:
                    _, num_rects = struct.unpack(">BH", _recv_exact(sock, 3))
                    for _ in range(num_rects):
                        rx, ry, rw, rh, enc = struct.unpack(">HHHHi", _recv_exact(sock, 12))
                        if enc == ENC_ZLIB:
                            zlen = struct.unpack(">I", _recv_exact(sock, 4))[0]
                            raw = self.zstream.decompress(_recv_exact(sock, zlen))
                        elif enc == ENC_RAW:
                            raw = _recv_exact(sock, rw * rh * 4)
                        else:
                            raise FarviewError(
                                f"{self.machine['name']} sent unsupported VNC encoding."
                            )
                        self._blit_rgbx(rx, ry, rw, rh, raw)
                    self.has_frame = True
                    return num_rects > 0
                elif msg_type == 1:
                    # SetColourMapEntries
                    _, _first, count = struct.unpack(">BHH", _recv_exact(sock, 5))
                    _recv_exact(sock, count * 6)
                elif msg_type == 2:
                    # Bell
                    continue
                elif msg_type == 3:
                    # ServerCutText
                    _, length = struct.unpack(">3sI", _recv_exact(sock, 7))
                    _recv_exact(sock, length)
                else:
                    raise FarviewError(f"{self.machine['name']} sent an unknown VNC message.")
        except socket.timeout:
            return False
        except FarviewError:
            self.close()
            raise
        except (OSError, EOFError, struct.error, zlib.error):
            self.close()
            raise FarviewError(f"The VNC connection to {self.machine['name']} was lost.") from None

    def _blit_rgbx(self, x: int, y: int, w: int, h: int, raw: bytes) -> None:
        if w <= 0 or h <= 0 or len(raw) < w * h * 4:
            return
        mv = memoryview(raw)
        dst_stride = self.width * 4
        src_stride = w * 4
        copy_w = min(w, self.width - x)
        copy_h = min(h, self.height - y)
        if copy_w <= 0 or copy_h <= 0:
            return
        copy_bytes = copy_w * 4
        for row in range(copy_h):
            d0 = (y + row) * dst_stride + x * 4
            s0 = row * src_stride
            self.pixels[d0 : d0 + copy_bytes] = mv[s0 : s0 + copy_bytes]

    def frame_png(self, max_w: int, max_h: int) -> bytes:
        """Returns the current framebuffer scaled to fit (max_w, max_h) as a PNG."""
        tw, th = fit_inside(self.width, self.height, max_w, max_h)
        # Fast C paths first so overview tiles stay near 0% CPU.
        try:
            from PIL import Image

            img = Image.frombuffer(
                "RGBX", (self.width, self.height), self.pixels, "raw", "RGBX", 0, 1
            )
            img = img.convert("RGB")
            if (tw, th) != (self.width, self.height):
                img = img.resize((tw, th), Image.Resampling.BILINEAR)
            buf = io.BytesIO()
            img.save(buf, format="PNG", compress_level=1)
            return buf.getvalue()
        except Exception:
            pass

        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg and self.width * self.height > 65536:
            res = subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-threads",
                    "1",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb0",
                    "-s",
                    f"{self.width}x{self.height}",
                    "-i",
                    "-",
                    "-vf",
                    f"scale={tw}:{th}:flags=bilinear",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    "-",
                ],
                input=bytes(self.pixels),
                capture_output=True,
            )
            if res.returncode == 0 and len(res.stdout) == tw * th * 3:
                return encode_png(res.stdout, tw, th)

        src_stride = self.width * 4
        out = bytearray(tw * th * 3)
        pix = self.pixels
        for y in range(th):
            sy = (y * self.height) // th
            src_row = sy * src_stride
            dst_row = y * tw * 3
            for x in range(tw):
                sx = (x * self.width) // tw
                s = src_row + sx * 4
                d = dst_row + x * 3
                out[d] = pix[s]
                out[d + 1] = pix[s + 1]
                out[d + 2] = pix[s + 2]
        return encode_png(bytes(out), tw, th)

    def close(self) -> None:
        sock, self.sock = self.sock, None
        if sock:
            try:
                sock.close()
            except OSError:
                pass
