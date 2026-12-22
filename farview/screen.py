"""What an agent can do with one monitor of a computer.

Places are in the pixels of the picture the agent sees, which is smaller than a big screen.
"""

from __future__ import annotations

import struct
import time
import zlib

from . import session as rdp
from .machines import MACHINES, FarviewError, not_answering, port_of
from .session import Session

# What agents see well and are not charged much for. They shrink bigger pictures themselves, and
# would then click in the wrong place.
LONGEST_SIDE = 1568
MOST_PIXELS = 1_150_000

STILL_SECONDS = 0.35
REACTION_SECONDS = 1.2  # a busy computer takes that long to show what a click did
MOST_STILL_SECONDS = 3
CONNECT_SECONDS = 45
COPY_SECONDS = 2
WHEEL_STEP = 120
DOUBLE_CLICK_SECONDS = 0.08
DRAG_STEPS = 12
DRAG_STEP_SECONDS = 0.02
DRAG_HOLD_SECONDS = 0.15

BUTTONS = {"left": rdp.LEFT, "middle": rdp.MIDDLE, "right": rdp.RIGHT}
DIRECTIONS = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}

# PC scan codes, plus 0x100 for extended keys. Every other key is the character it types.
MODIFIERS = {"ctrl": 0x1D, "shift": 0x2A, "alt": 0x38, "altgr": 0x138, "super": 0x15B}
NAMED_KEYS = {
    "escape": 0x01,
    "backspace": 0x0E,
    "tab": 0x0F,
    "enter": 0x1C,
    "space": 0x39,
    "home": 0x147,
    "up": 0x148,
    "pageup": 0x149,
    "left": 0x14B,
    "right": 0x14D,
    "end": 0x14F,
    "down": 0x150,
    "pagedown": 0x151,
    "insert": 0x152,
    "delete": 0x153,
    "menu": 0x15D,
    **{f"f{number}": 0x3A + number for number in range(1, 11)},
    "f11": 0x57,
    "f12": 0x58,
}
OTHER_NAMES = {
    "control": "ctrl",
    "win": "super",
    "windows": "super",
    "cmd": "super",
    "meta": "super",
    "esc": "escape",
    "return": "enter",
    "del": "delete",
    "page_up": "pageup",
    "page_down": "pagedown",
    "plus": "+",
}


def parse_keys(keys: str) -> tuple[list[int], int | str | None]:
    """ "ctrl+s" as the modifiers to hold and the key to press: a scan code, or a character."""
    names = keys.split("+")
    if keys.endswith("+"):  # the plus key itself
        names = [name for name in names if name] + ["+"]
    names = [name.strip() for name in names]
    names = [OTHER_NAMES.get(name.lower(), name) for name in names]
    held = []
    for name in names[:-1]:
        if name.lower() not in MODIFIERS:
            raise FarviewError(
                f"{name} cannot be held with another key. These can: {', '.join(MODIFIERS)}."
            )
        held.append(MODIFIERS[name.lower()])
    last = names[-1]
    if last.lower() in MODIFIERS:
        return held + [MODIFIERS[last.lower()]], None
    if last.lower() in NAMED_KEYS:
        return held, NAMED_KEYS[last.lower()]
    if len(last) != 1:
        known = ", ".join([*MODIFIERS, *NAMED_KEYS])
        raise FarviewError(f"There is no key called {last}. Use one character, or one of: {known}.")
    # With a modifier, "ctrl+S" means the key S, not Shift too.
    return held, last.lower() if held else last


def png(rows: bytes, width: int, height: int) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        check = zlib.crc32(kind + body)
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", check)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    image = chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + image


def shrunk(width: int, height: int) -> tuple[int, int]:
    scale = min(1, LONGEST_SIDE / max(width, height), (MOST_PIXELS / (width * height)) ** 0.5)
    return max(1, int(width * scale)), max(1, int(height * scale))


class Screen:
    def __init__(self, machine: dict, fingerprint: str) -> None:
        self.machine = machine
        self.other_certificate = False
        self.acted = False  # and the screen may not show it yet

        def trust(shown: str) -> bool:
            self.other_certificate = shown != fingerprint
            return not self.other_certificate

        self.session = Session(
            machine["host"],
            port_of(machine),
            machine["username"],
            machine["password"],
            machine.get("keyboard"),
            trust,
        )
        try:
            shown = self.session.wait(
                lambda: self.session.painted_at or self.session.end is not None, CONNECT_SECONDS
            )
            self._check_connection()
            if not shown:
                raise FarviewError(f"{machine['name']} sent no picture.")
            self._settle()
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        self.session.close()

    @property
    def is_open(self) -> bool:
        return self.session.end is None

    @property
    def size(self) -> tuple[int, int]:
        """Of the picture that agents see."""
        return shrunk(*self.session.size)

    def _check_connection(self) -> None:
        name = self.machine["name"]
        end = self.session.end
        if end is None:
            return
        if end == rdp.UNREACHABLE:
            raise not_answering(self.machine)
        if end == rdp.LOGIN_REFUSED:
            raise FarviewError(f"{name} refused the user name or the password in {MACHINES}.")
        if self.other_certificate:
            raise FarviewError(
                f"{name} shows another certificate than when agents were allowed to use it, so the "
                "password was not sent. If its user knows why, they can allow it again."
            )
        if end == rdp.CLOSED:
            raise FarviewError(f"{name} ended the session. Its screen may be locked.")
        raise FarviewError(f"The connection to {name} was lost.")

    def _settle(self) -> None:
        self.session.wait_until_sent()
        reaction = REACTION_SECONDS if self.acted else 0
        self.session.wait_until_still(STILL_SECONDS, reaction, MOST_STILL_SECONDS)
        self.acted = False
        self._check_connection()

    def check_place(self, x: int, y: int) -> None:
        width, height = self.size
        if not (0 <= x < width and 0 <= y < height):
            raise FarviewError(
                f"There is no ({x}, {y}) in the picture of {self.machine['name']}, "
                f"which is {width}x{height}."
            )

    def _on_screen(self, x: int, y: int) -> tuple[int, int]:
        self.check_place(x, y)
        (width, height), (real_width, real_height) = self.size, self.session.size
        return round(x * real_width / width), round(y * real_height / height)

    def look(self, area: tuple[int, int, int, int] | None = None) -> tuple[bytes, tuple[int, int]]:
        """The screen, or the part at x, y, width, height, as a PNG file and its size."""
        self._settle()
        if area:
            x, y, width, height = area
            self.check_place(x + width - 1, y + height - 1)
            left, top = self._on_screen(x, y)
            scale = self.session.size[0] / self.size[0]
            width = min(max(1, round(width * scale)), self.session.size[0] - left)
            height = min(max(1, round(height * scale)), self.session.size[1] - top)
        else:
            left, top, (width, height) = 0, 0, self.session.size
        size = shrunk(width, height)
        return png(self.session.picture(left, top, width, height, *size), *size), size

    def move(self, x: int, y: int) -> None:
        self.acted = True
        self.session.library.fv_move(self.session.handle, *self._on_screen(x, y))

    def _press(self, button: int, down: bool, x: int, y: int) -> None:
        self.session.library.fv_press(self.session.handle, button, down, x, y)

    def click(self, x: int, y: int, button: str = "left", count: int = 1) -> None:
        place = self._on_screen(x, y)
        self.move(x, y)
        for number in range(count):
            if number:
                time.sleep(DOUBLE_CLICK_SECONDS)
            self._press(BUTTONS[button], True, *place)
            self._press(BUTTONS[button], False, *place)

    def drag(self, x: int, y: int, to_x: int, to_y: int) -> None:
        """Slowly, because programs ignore a drag that jumps."""
        (left, top), (to_left, to_top) = self._on_screen(x, y), self._on_screen(to_x, to_y)
        self.move(x, y)
        self._press(rdp.LEFT, True, left, top)
        for step in range(1, DRAG_STEPS + 1):
            time.sleep(DRAG_STEP_SECONDS)
            place = (
                round(left + (to_left - left) * step / DRAG_STEPS),
                round(top + (to_top - top) * step / DRAG_STEPS),
            )
            self.session.library.fv_move(self.session.handle, *place)
        time.sleep(DRAG_HOLD_SECONDS)
        self._press(rdp.LEFT, False, to_left, to_top)

    def scroll(self, x: int, y: int, direction: str, steps: int) -> None:
        self.move(x, y)
        horizontal, vertical = DIRECTIONS[direction]
        amount = steps * WHEEL_STEP
        self.session.library.fv_scroll(self.session.handle, horizontal * amount, vertical * amount)

    def type(self, text: str) -> None:
        self.acted = True
        missing = self.session.library.fv_type(self.session.handle, text.encode())
        if missing:
            raise FarviewError(
                f"The keyboard of {self.machine['name']} lacks {missing} "
                f"character{'s' if missing > 1 else ''} of the text. The rest was typed. "
                "The clipboard can take any text."
            )

    def press(self, keys: str) -> None:
        held, key = parse_keys(keys)
        self.acted = True
        send = self.session.library.fv_key
        for modifier in held:
            send(self.session.handle, modifier, True)
        try:
            if isinstance(key, str):
                self.type(key)
            elif key is not None:
                send(self.session.handle, key, True)
                send(self.session.handle, key, False)
        finally:
            for modifier in reversed(held):
                send(self.session.handle, modifier, False)

    def write_clipboard(self, text: str) -> None:
        self.session.library.fv_copy(self.session.handle, text.encode())

    def read_clipboard(self) -> str:
        """What was copied on the computer in this session."""
        self._settle()
        if not self.session.wait(lambda: self.session.copied, COPY_SECONDS):
            raise FarviewError(
                f"{self.machine['name']} copied nothing in this session. Select a text there and "
                "press ctrl+c, or ctrl+shift+c in a terminal."
            )
        return self.session.copied[-1]

    def wait(self, seconds: float) -> None:
        self.session.wait_until_sent()
        self.session.wait(lambda: self.session.end is not None, seconds)

    def finish(self) -> None:
        """Until all was sent and the computer reacted."""
        self._settle()
