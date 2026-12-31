"""One session with a computer, through the C library that the phone apps use too."""

from __future__ import annotations

import ctypes
import functools
import os
import threading
import time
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
from typing import Callable

from .machines import DATA, PROJECT, FarviewError

CLOSED, UNREACHABLE, LOGIN_REFUSED, CERTIFICATE_REFUSED, LOST, FAILED = range(6)
LEFT, MIDDLE, RIGHT = 1, 2, 3
SENDING_SECONDS = 120
CURSOR_SIZE = (64, 96)  # a text cursor is smaller, also on a screen with large text

CertificateCall = CFUNCTYPE(c_bool, c_void_p, c_char_p)
RectangleCall = CFUNCTYPE(None, c_void_p, c_int, c_int, c_int, c_int)
SizeCall = CFUNCTYPE(None, c_void_p, c_int, c_int)
TextCall = CFUNCTYPE(None, c_void_p, c_char_p)
EndedCall = CFUNCTYPE(None, c_void_p, c_int)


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


class Area(Structure):
    _fields_ = [("left", c_int), ("top", c_int), ("right", c_int), ("bottom", c_int)]


class Callbacks(Structure):
    _fields_ = [
        ("certificate", CertificateCall),
        ("resized", SizeCall),
        ("painted", RectangleCall),
        ("clipboard", TextCall),
        ("ended", EndedCall),
    ]


def library_path() -> Path:
    if "FARVIEW_LIBRARY" in os.environ:
        return Path(os.environ["FARVIEW_LIBRARY"])
    return DATA / "libfarview.so"


@functools.lru_cache(maxsize=None)
def load_library() -> ctypes.CDLL:
    path = library_path()
    if not path.exists():
        raise FarviewError(
            f"The part that agents need is not built yet. Run {PROJECT}/hosts/build-library.sh"
        )
    library = ctypes.CDLL(str(path))
    library.fv_open.restype = c_void_p
    library.fv_open.argtypes = [POINTER(Config), POINTER(Callbacks), c_void_p]
    library.fv_close.argtypes = [c_void_p]
    library.fv_read.argtypes = [c_void_p, c_void_p] + [c_int] * 5
    library.fv_move.argtypes = [c_void_p, c_int, c_int]
    library.fv_press.argtypes = [c_void_p, c_int, c_bool, c_int, c_int]
    library.fv_scroll.argtypes = [c_void_p, c_int, c_int]
    library.fv_key.argtypes = [c_void_p, c_int, c_bool]
    library.fv_type.argtypes = [c_void_p, c_char_p]
    library.fv_copy.argtypes = [c_void_p, c_char_p]
    if hasattr(library, "fv_suppress"):
        library.fv_suppress.argtypes = [c_void_p, c_bool]
    library.fv_idle.argtypes = [c_void_p]
    library.fv_idle.restype = c_bool
    library.fv_keyboard.restype = c_char_p
    library.fv_update.argtypes = [c_void_p, c_void_p] + [c_int] * 5 + [POINTER(Area)]
    library.fv_picture.argtypes = [c_void_p] + [c_int] * 3 + [c_void_p] + [c_int] * 2
    return library


class Session:
    """Keeps the picture up to date. The library calls the methods with "_on" from its threads."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        keyboard: str | None,
        trust: Callable[[str], bool],
        size: tuple[int, int] = (1280, 800),  # only for a computer without a screen
    ) -> None:
        self.library = load_library()
        self.trust = trust
        self.size = (0, 0)
        self.pixels = bytearray()
        self.painted_at = 0.0  # when the picture last changed, other than by a text cursor
        self._paint_seq = 0
        self._want_frame = False
        self._suppressed = False
        self.blinking: tuple[int, int, int, int] | None = None  # the small changes since then
        self.copied: list[str] = []
        self.end: int | None = None
        self.changed = threading.Condition()
        self.callbacks = Callbacks(
            CertificateCall(self._on_certificate),
            SizeCall(self._on_size),
            RectangleCall(self._on_paint),
            TextCall(self._on_clipboard),
            EndedCall(self._on_end),
        )
        config = Config(
            host.encode(),
            port,
            username.encode(),
            password.encode(),
            keyboard.encode() if keyboard else None,
            *size,
        )
        self.handle = None
        with self.changed:
            self.handle = self.library.fv_open(config, self.callbacks, None)

    def _on_certificate(self, _user: object, fingerprint: bytes) -> bool:
        return self.trust(fingerprint.decode())

    def _on_size(self, _user: object, width: int, height: int) -> None:
        with self.changed:
            self.size = (width, height)
            self.pixels = bytearray(width * height * 4)
            self.changed.notify_all()

    def _on_paint(self, _user: object, x: int, y: int, width: int, height: int) -> None:
        with self.changed:
            self._paint_seq += 1
            stride = self.size[0] * 4
            pixels = (ctypes.c_char * len(self.pixels)).from_buffer(self.pixels)
            area = Area()
            place = (x, y, width, height)
            updated = self.library.fv_update(self.handle, pixels, stride, *place, area)
            if self.painted_at and (updated == 0 or self._is_blinking(area)):
                if self._want_frame:
                    self.changed.notify_all()
                return
            self.painted_at = time.monotonic()
            self.changed.notify_all()

    def _is_blinking(self, area: Area) -> bool:
        """Whether it is only a text cursor, which fades in and out where it did before."""
        if area.right - area.left > CURSOR_SIZE[0] or area.bottom - area.top > CURSOR_SIZE[1]:
            self.blinking = None
            return False
        known, self.blinking = self.blinking, (area.left, area.top, area.right, area.bottom)
        if known:
            self.blinking = (
                min(known[0], area.left),
                min(known[1], area.top),
                max(known[2], area.right),
                max(known[3], area.bottom),
            )
        return self.blinking == known

    def _on_clipboard(self, _user: object, text: bytes) -> None:
        with self.changed:
            self.copied.append(text.decode(errors="replace"))
            self.changed.notify_all()

    def _on_end(self, _user: object, reason: int) -> None:
        with self.changed:
            self.end = reason
            self.changed.notify_all()

    def wait(self, condition: Callable[[], object], seconds: float = 15) -> bool:
        with self.changed:
            return bool(self.changed.wait_for(condition, seconds))

    def wait_until_sent(self) -> None:
        deadline = time.monotonic() + SENDING_SECONDS
        while self.end is None and not self.library.fv_idle(self.handle):
            if time.monotonic() > deadline:
                raise FarviewError("The computer stopped taking keys and clicks.")
            time.sleep(0.005)

    def wait_until_still(self, quiet: float, reaction: float, most: float) -> None:
        """Until the screen changed since now, or showed no reaction, and is still again.

        But not for ever: a video never stops."""
        started = time.monotonic()
        with self.changed:
            while self.end is None:
                now = time.monotonic()
                if self.painted_at > started:
                    still_at = self.painted_at + quiet
                else:
                    still_at = max(started + reaction, self.painted_at + quiet)
                if now >= min(still_at, started + most):
                    return
                self.changed.wait(min(still_at, started + most) - now)

    def picture(
        self, x: int, y: int, width: int, height: int, to_width: int, to_height: int
    ) -> bytes:
        """That part of the screen as the rows of a PNG file; see picture.h."""
        rows = ctypes.create_string_buffer(to_height * (1 + 3 * to_width))
        with self.changed:
            stride = self.size[0] * 4
            pixels = (ctypes.c_char * len(self.pixels)).from_buffer(self.pixels)
            address = ctypes.addressof(pixels) + y * stride + x * 4
            if self.library.fv_picture(address, stride, width, height, rows, to_width, to_height):
                raise FarviewError("There is not enough memory for the picture.")
        return rows.raw

    def suppress(self, suppress: bool) -> None:
        """Asks the computer to pause or resume sending screen updates."""
        if self.handle and self.end is None and hasattr(self.library, "fv_suppress"):
            if self._suppressed != suppress:
                self._suppressed = suppress
                self.library.fv_suppress(self.handle, suppress)

    def sample_frame(self, timeout: float = 0.6) -> bool:
        """Briefly resumes updates to receive one fresh frame, then pauses them again."""
        if not self.handle or self.end is not None or not hasattr(self.library, "fv_suppress"):
            return False
        with self.changed:
            before = self._paint_seq
            self._want_frame = True
        self.suppress(False)
        try:
            with self.changed:
                self.changed.wait_for(
                    lambda: self._paint_seq > before or self.end is not None, timeout
                )
                return self._paint_seq > before
        finally:
            with self.changed:
                self._want_frame = False
            self.suppress(True)

    def close(self) -> None:
        if self.handle:
            self.library.fv_close(self.handle)
            self.handle = None
