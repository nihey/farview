#!/usr/bin/python3
"""Writes ../core/keymaps.c: which keys type each character, for common keyboard layouts.

Uses the keyboard data of this computer (libxkbcommon and xkeyboard-config), the same that
GNOME uses. Run it again only to add a layout.
"""

import ctypes
import unicodedata
from ctypes import POINTER, Structure, c_char_p, c_int, c_uint32, c_void_p
from pathlib import Path

# Name in the app, layout and variant.
LAYOUTS = [
    ("us", "us", ""),
    ("us-intl", "us", "intl"),
    ("gb", "gb", ""),
    ("br", "br", ""),
    ("pt", "pt", ""),
    ("es", "es", ""),
    ("latam", "latam", ""),
    ("fr", "fr", ""),
    ("be", "be", ""),
    ("ch-de", "ch", "de"),
    ("ch-fr", "ch", "fr"),
    ("de", "de", ""),
    ("it", "it", ""),
    ("dk", "dk", ""),
    ("no", "no", ""),
    ("se", "se", ""),
    ("fi", "fi", ""),
    ("pl", "pl", ""),
    ("cz", "cz", ""),
    ("tr", "tr", ""),
]

# X11 dead keys: the accent they add, and what they type before a space.
DEAD = {
    0xFE50: ("\u0300", "`"),
    0xFE51: ("\u0301", ""),
    0xFE52: ("\u0302", "^"),
    0xFE53: ("\u0303", "~"),
    0xFE54: ("\u0304", ""),
    0xFE55: ("\u0306", ""),
    0xFE56: ("\u0307", ""),
    0xFE57: ("\u0308", '"'),
    0xFE58: ("\u030a", ""),
    0xFE59: ("\u030b", ""),
    0xFE5A: ("\u030c", ""),
    0xFE5B: ("\u0327", ""),
    0xFE5C: ("\u0328", ""),
}
SHIFT, ALTGR = 1, 2
MODIFIERS = [0, SHIFT, ALTGR, SHIFT | ALTGR]  # by level
SPACE = 0x39
RIGHT_ALT, LEVEL3_SHIFT = 100, 0xFE03

# The keys that type characters: Linux key code to PC scan code. They are the same but for one.
KEYS = {
    code: code for code in [*range(2, 14), *range(16, 28), *range(30, 42), *range(43, 54), 57, 86]
}
KEYS[89] = 0x73


class Names(Structure):
    _fields_ = [(name, c_char_p) for name in ("rules", "model", "layout", "variant", "options")]


xkb = ctypes.CDLL("libxkbcommon.so.0")
xkb.xkb_context_new.restype = c_void_p
xkb.xkb_keymap_new_from_names.restype = c_void_p
xkb.xkb_keymap_new_from_names.argtypes = [c_void_p, POINTER(Names), c_int]
xkb.xkb_keymap_key_get_syms_by_level.argtypes = [
    c_void_p,
    c_uint32,
    c_uint32,
    c_uint32,
    POINTER(POINTER(c_uint32)),
]
xkb.xkb_keysym_to_utf32.argtypes = [c_uint32]


def strokes(layout: str, variant: str) -> dict:
    """Maps each character to ((scan code, modifiers) of a dead key or None, and of a key)."""
    context = xkb.xkb_context_new(0)
    names = Names(b"evdev", b"pc105", layout.encode(), variant.encode(), b"")
    keymap = xkb.xkb_keymap_new_from_names(context, names, 0)
    if not keymap:
        raise SystemExit(f"unknown layout {layout} {variant}")

    def symbol(code: int, level: int) -> int:
        symbols = POINTER(c_uint32)()
        count = xkb.xkb_keymap_key_get_syms_by_level(keymap, code + 8, 0, level, symbols)
        return symbols[0] if count == 1 else 0

    # Without an AltGr key, as in "us", nobody can reach the characters behind it.
    has_altgr = symbol(RIGHT_ALT, 0) == LEVEL3_SHIFT
    direct: dict = {}
    dead: dict = {}
    for level, modifiers in enumerate(MODIFIERS if has_altgr else MODIFIERS[:2]):
        for code, scancode in KEYS.items():
            found = symbol(code, level)
            if found in DEAD:
                dead.setdefault(found, (scancode, modifiers))
            character = xkb.xkb_keysym_to_utf32(found)
            if character >= 0x20 and character != 0x7F:
                direct.setdefault(chr(character), (scancode, modifiers))

    result = {character: (None, key) for character, key in direct.items()}
    for accent_symbol, dead_key in dead.items():
        accent, alone = DEAD[accent_symbol]
        for base, key in direct.items():
            composed = unicodedata.normalize("NFC", base + accent)
            if len(composed) == 1 and composed != base:
                result.setdefault(composed, (dead_key, key))
        if alone:
            result.setdefault(alone, (dead_key, (SPACE, 0)))
    return result


def main() -> None:
    lines = [
        "/* Made by tools/make-keymaps.py. Do not edit. */",
        '#include "keymaps.h"',
        "",
        "#include <stddef.h>",
        "",
    ]
    for name, layout, variant in LAYOUTS:
        lines.append(f"static const fv_stroke {name.replace('-', '_')}[] = {{")
        for character, (dead, key) in sorted(strokes(layout, variant).items()):
            dead = dead or (0, 0)
            lines.append(
                f"    {{0x{ord(character):04X}, 0x{key[0]:02X}, {key[1]}, 0x{dead[0]:02X}, {dead[1]}}},"
            )
        lines += ["};", ""]
    lines.append("const fv_keymap fv_keymaps[] = {")
    for name, _, _ in LAYOUTS:
        table = name.replace("-", "_")
        lines.append(f'    {{"{name}", {table}, sizeof {table} / sizeof *{table}}},')
    lines += ["};", "const size_t fv_keymap_count = sizeof fv_keymaps / sizeof *fv_keymaps;", ""]
    (Path(__file__).resolve().parent.parent / "core/keymaps.c").write_text("\n".join(lines))


main()
