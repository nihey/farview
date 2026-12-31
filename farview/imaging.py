"""Stdlib-only image helpers for phone frames and multi-screen overview grids.

Uses ffmpeg when available for fast decoding and scaling of large phone captures, and falls back
to pure Python so tests and minimal environments work with only the standard library.
"""

from __future__ import annotations

import math
import shutil
import struct
import subprocess
import zlib
from dataclasses import dataclass

from .machines import FarviewError

LONGEST_SIDE = 1568
MOST_PIXELS = 1_150_000
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# 5x7 bitmap font (each entry is 7 rows of 5-bit masks, MSB on the left).
_FONT: dict[str, tuple[int, ...]] = {
    " ": (0, 0, 0, 0, 0, 0, 0),
    "!": (4, 4, 4, 4, 4, 0, 4),
    '"': (10, 10, 0, 0, 0, 0, 0),
    "#": (10, 31, 10, 10, 31, 10, 0),
    "%": (25, 26, 4, 11, 19, 0, 0),
    "&": (12, 18, 20, 8, 21, 18, 13),
    "'": (4, 4, 0, 0, 0, 0, 0),
    "(": (2, 4, 8, 8, 8, 4, 2),
    ")": (8, 4, 2, 2, 2, 4, 8),
    "*": (0, 4, 21, 14, 21, 4, 0),
    "+": (0, 4, 4, 31, 4, 4, 0),
    ",": (0, 0, 0, 0, 4, 4, 8),
    "-": (0, 0, 0, 31, 0, 0, 0),
    ".": (0, 0, 0, 0, 0, 12, 12),
    "/": (1, 2, 4, 8, 16, 0, 0),
    "0": (14, 17, 19, 21, 25, 17, 14),
    "1": (4, 12, 4, 4, 4, 4, 14),
    "2": (14, 17, 1, 6, 8, 16, 31),
    "3": (30, 1, 1, 14, 1, 1, 30),
    "4": (2, 6, 10, 18, 31, 2, 2),
    "5": (31, 16, 30, 1, 1, 17, 14),
    "6": (6, 8, 16, 30, 17, 17, 14),
    "7": (31, 1, 2, 4, 8, 8, 8),
    "8": (14, 17, 17, 14, 17, 17, 14),
    "9": (14, 17, 17, 15, 1, 2, 12),
    ":": (0, 12, 12, 0, 12, 12, 0),
    ";": (0, 12, 12, 0, 12, 4, 8),
    "<": (2, 4, 8, 16, 8, 4, 2),
    "=": (0, 0, 31, 0, 31, 0, 0),
    ">": (8, 4, 2, 1, 2, 4, 8),
    "?": (14, 17, 1, 2, 4, 0, 4),
    "@": (14, 17, 23, 21, 23, 16, 14),
    "A": (14, 17, 17, 31, 17, 17, 17),
    "B": (30, 17, 17, 30, 17, 17, 30),
    "C": (14, 17, 16, 16, 16, 17, 14),
    "D": (28, 18, 17, 17, 17, 18, 28),
    "E": (31, 16, 16, 30, 16, 16, 31),
    "F": (31, 16, 16, 30, 16, 16, 16),
    "G": (14, 17, 16, 23, 17, 17, 15),
    "H": (17, 17, 17, 31, 17, 17, 17),
    "I": (14, 4, 4, 4, 4, 4, 14),
    "J": (7, 2, 2, 2, 18, 18, 12),
    "K": (17, 18, 20, 24, 20, 18, 17),
    "L": (16, 16, 16, 16, 16, 16, 31),
    "M": (17, 27, 21, 21, 17, 17, 17),
    "N": (17, 25, 21, 19, 17, 17, 17),
    "O": (14, 17, 17, 17, 17, 17, 14),
    "P": (30, 17, 17, 30, 16, 16, 16),
    "Q": (14, 17, 17, 17, 21, 18, 13),
    "R": (30, 17, 17, 30, 20, 18, 17),
    "S": (15, 16, 16, 14, 1, 1, 30),
    "T": (31, 4, 4, 4, 4, 4, 4),
    "U": (17, 17, 17, 17, 17, 17, 14),
    "V": (17, 17, 17, 17, 17, 10, 4),
    "W": (17, 17, 17, 21, 21, 27, 17),
    "X": (17, 17, 10, 4, 10, 17, 17),
    "Y": (17, 17, 10, 4, 4, 4, 4),
    "Z": (31, 1, 2, 4, 8, 16, 31),
    "[": (14, 8, 8, 8, 8, 8, 14),
    "]": (14, 2, 2, 2, 2, 2, 14),
    "_": (0, 0, 0, 0, 0, 0, 31),
    "a": (0, 0, 14, 1, 15, 17, 15),
    "b": (16, 16, 22, 25, 17, 17, 30),
    "c": (0, 0, 14, 16, 16, 17, 14),
    "d": (1, 1, 13, 19, 17, 17, 15),
    "e": (0, 0, 14, 17, 31, 16, 14),
    "f": (6, 9, 8, 28, 8, 8, 8),
    "g": (0, 0, 15, 17, 15, 1, 14),
    "h": (16, 16, 22, 25, 17, 17, 17),
    "i": (4, 0, 12, 4, 4, 4, 14),
    "j": (2, 0, 6, 2, 2, 18, 12),
    "k": (16, 16, 18, 20, 24, 20, 18),
    "l": (12, 4, 4, 4, 4, 4, 14),
    "m": (0, 0, 26, 21, 21, 21, 17),
    "n": (0, 0, 22, 25, 17, 17, 17),
    "o": (0, 0, 14, 17, 17, 17, 14),
    "p": (0, 0, 30, 17, 30, 16, 16),
    "q": (0, 0, 13, 19, 15, 1, 1),
    "r": (0, 0, 22, 25, 16, 16, 16),
    "s": (0, 0, 14, 16, 14, 1, 30),
    "t": (8, 8, 28, 8, 8, 9, 6),
    "u": (0, 0, 17, 17, 17, 19, 13),
    "v": (0, 0, 17, 17, 17, 10, 4),
    "w": (0, 0, 17, 17, 21, 21, 10),
    "x": (0, 0, 17, 10, 4, 10, 17),
    "y": (0, 0, 17, 17, 15, 1, 14),
    "z": (0, 0, 31, 2, 4, 8, 31),
    "|": (4, 4, 4, 4, 4, 4, 4),
}


def shrunk(width: int, height: int) -> tuple[int, int]:
    scale = min(1, LONGEST_SIDE / max(width, height), (MOST_PIXELS / (width * height)) ** 0.5)
    return max(1, int(width * scale)), max(1, int(height * scale))


def fit_inside(width: int, height: int, max_width: int, max_height: int) -> tuple[int, int]:
    scale = min(max_width / width, max_height / height)
    return max(1, int(round(width * scale))), max(1, int(round(height * scale)))


def encode_png(rgb: bytes, width: int, height: int) -> bytes:
    """Encodes packed RGB24 bytes into an 8-bit RGB PNG."""
    stride = width * 3
    rows = bytearray(height * (stride + 1))
    mv = memoryview(rgb)
    for y in range(height):
        dest = y * (stride + 1)
        rows[dest] = 0
        rows[dest + 1 : dest + 1 + stride] = mv[y * stride : (y + 1) * stride]
    return encode_png_rows(bytes(rows), width, height)


def encode_png_rows(rows: bytes, width: int, height: int, level: int = 6) -> bytes:
    """Encodes already-filtered PNG scanlines into an 8-bit RGB PNG."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        check = zlib.crc32(kind + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", check)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    image = (
        chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, level)) + chunk(b"IEND", b"")
    )
    return PNG_SIGNATURE + image


def encode_ppm(rgb: bytes, width: int, height: int) -> bytes:
    """Encodes packed RGB24 bytes into a binary P6 PPM (fast to load in tkinter)."""
    return f"P6\n{width} {height}\n255\n".encode("ascii") + rgb


def png_size(data: bytes) -> tuple[int, int]:
    """Reads (width, height) from a PNG header without decoding its pixels."""
    if len(data) < 24 or data[:8] != PNG_SIGNATURE or data[12:16] != b"IHDR":
        raise FarviewError("The phone sent an invalid PNG picture.")
    width, height = struct.unpack(">II", data[16:24])
    if width < 1 or height < 1:
        raise FarviewError("The phone sent an empty picture.")
    return width, height


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png_python(data: bytes) -> tuple[bytes, int, int]:
    if len(data) < 24 or data[:8] != PNG_SIGNATURE:
        raise FarviewError("The picture is not a valid PNG.")
    pos = 8
    ihdr = None
    idat = bytearray()
    while pos + 12 <= len(data):
        length = struct.unpack_from(">I", data, pos)[0]
        kind = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            ihdr = body
        elif kind == b"IDAT":
            idat.extend(body)
        elif kind == b"IEND":
            break
    if not ihdr or len(ihdr) < 13:
        raise FarviewError("The PNG picture has no header.")
    width, height, bit_depth, color_type, compression, filter_method, interlace = struct.unpack(
        ">IIBBBBB", ihdr[:13]
    )
    if compression != 0 or filter_method != 0 or interlace != 0:
        raise FarviewError("Unsupported PNG encoding (install ffmpeg to decode it).")
    if bit_depth not in (8, 16) or color_type not in (0, 2, 4, 6):
        raise FarviewError("Unsupported PNG format (install ffmpeg to decode it).")
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color_type]
    sample_bytes = bit_depth // 8
    bpp = channels * sample_bytes
    stride = width * bpp
    raw = zlib.decompress(bytes(idat))
    if len(raw) < height * (stride + 1):
        raise FarviewError("The PNG picture is truncated.")

    rgb = bytearray(width * height * 3)
    prev = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        ftype = raw[start]
        row = bytearray(raw[start + 1 : start + 1 + stride])
        if ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up_left = prev[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth(left, prev[i], up_left)) & 0xFF
        elif ftype != 0:
            raise FarviewError("The PNG picture has an unknown row filter.")
        prev = row

        out_row = y * width * 3
        if color_type == 2 and bit_depth == 8:
            rgb[out_row : out_row + width * 3] = row
        elif color_type == 6 and bit_depth == 8:
            for x in range(width):
                s = x * 4
                d = out_row + x * 3
                rgb[d : d + 3] = row[s : s + 3]
        elif color_type == 0 and bit_depth == 8:
            for x in range(width):
                v = row[x]
                d = out_row + x * 3
                rgb[d] = rgb[d + 1] = rgb[d + 2] = v
        elif color_type == 4 and bit_depth == 8:
            for x in range(width):
                v = row[x * 2]
                d = out_row + x * 3
                rgb[d] = rgb[d + 1] = rgb[d + 2] = v
        else:
            # 16-bit per channel: take the high byte of each sample.
            for x in range(width):
                s = x * bpp
                d = out_row + x * 3
                if channels >= 3:
                    rgb[d] = row[s]
                    rgb[d + 1] = row[s + 2]
                    rgb[d + 2] = row[s + 4]
                else:
                    rgb[d] = rgb[d + 1] = rgb[d + 2] = row[s]
    return bytes(rgb), width, height


def _crop_and_scale_python(
    rgb: bytes,
    width: int,
    height: int,
    crop: tuple[int, int, int, int] | None,
    target: tuple[int, int] | None,
) -> tuple[bytes, int, int]:
    left, top, cw, ch = crop if crop else (0, 0, width, height)
    tw, th = target if target else (cw, ch)
    if (left, top, cw, ch) == (0, 0, width, height) and (tw, th) == (width, height):
        return rgb, width, height
    out = bytearray(tw * th * 3)
    src_stride = width * 3
    for y in range(th):
        sy = min(height - 1, top + (y * ch) // th)
        src_row = sy * src_stride
        dst_row = y * tw * 3
        for x in range(tw):
            sx = min(width - 1, left + (x * cw) // tw)
            s = src_row + sx * 3
            d = dst_row + x * 3
            out[d : d + 3] = rgb[s : s + 3]
    return bytes(out), tw, th


def decode_png_rgb(
    data: bytes,
    crop: tuple[int, int, int, int] | None = None,
    target: tuple[int, int] | None = None,
) -> tuple[bytes, int, int]:
    """Decodes a PNG (optionally cropping and resizing) to packed RGB24 bytes."""
    width, height = png_size(data)
    cw, ch = (crop[2], crop[3]) if crop else (width, height)
    tw, th = target if target else (cw, ch)

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg and (width * height > 65536 or data[24:26] != b"\x08\x02"):
        filters = []
        if crop:
            x, y, w, h = crop
            filters.append(f"crop={w}:{h}:{x}:{y}")
        if (tw, th) != (cw, ch):
            filters.append(f"scale={tw}:{th}:flags=lanczos")
        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-threads",
            "1",
            "-f",
            "png_pipe",
            "-i",
            "-",
        ]
        if filters:
            command += ["-vf", ",".join(filters)]
        command += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        result = subprocess.run(command, input=data, capture_output=True)
        if result.returncode == 0 and len(result.stdout) == tw * th * 3:
            return result.stdout, tw, th

    rgb, width, height = _decode_png_python(data)
    return _crop_and_scale_python(rgb, width, height, crop, (tw, th))


def process_png(
    data: bytes,
    crop: tuple[int, int, int, int] | None = None,
    target: tuple[int, int] | None = None,
) -> tuple[bytes, tuple[int, int]]:
    """Decodes, crops/scales if needed, and returns an 8-bit RGB PNG and its (width, height)."""
    rgb, width, height = decode_png_rgb(data, crop=crop, target=target)
    return encode_png(rgb, width, height), (width, height)


@dataclass
class OverviewTile:
    title: str
    status: str
    ok: bool
    rgb: bytes | None = None
    width: int = 0
    height: int = 0


def _fill_rect(
    canvas: bytearray,
    cw: int,
    ch: int,
    x: int,
    y: int,
    w: int,
    h: int,
    color: tuple[int, int, int],
) -> None:
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(cw, x + w), min(ch, y + h)
    if x1 <= x0 or y1 <= y0:
        return
    row_bytes = bytes(color) * (x1 - x0)
    for row in range(y0, y1):
        start = (row * cw + x0) * 3
        canvas[start : start + len(row_bytes)] = row_bytes


def _blit(
    canvas: bytearray,
    cw: int,
    ch: int,
    dx: int,
    dy: int,
    src: bytes,
    sw: int,
    sh: int,
) -> None:
    src_mv = memoryview(src)
    copy_w = min(sw, cw - dx)
    copy_h = min(sh, ch - dy)
    if copy_w <= 0 or copy_h <= 0:
        return
    for row in range(copy_h):
        if dy + row < 0:
            continue
        s0 = row * sw * 3
        d0 = ((dy + row) * cw + dx) * 3
        canvas[d0 : d0 + copy_w * 3] = src_mv[s0 : s0 + copy_w * 3]


def _draw_text(
    canvas: bytearray,
    cw: int,
    ch: int,
    x: int,
    y: int,
    text: str,
    color: tuple[int, int, int],
    scale: int = 2,
    max_width: int | None = None,
) -> None:
    cursor = x
    advance = 6 * scale
    for ch_sym in text:
        if max_width is not None and cursor + 5 * scale > x + max_width:
            break
        glyph = _FONT.get(ch_sym) or _FONT.get(ch_sym.upper()) or _FONT["?"]
        for row_idx, bits in enumerate(glyph):
            for col_idx in range(5):
                if bits & (1 << (4 - col_idx)):
                    _fill_rect(
                        canvas,
                        cw,
                        ch,
                        cursor + col_idx * scale,
                        y + row_idx * scale,
                        scale,
                        scale,
                        color,
                    )
        cursor += advance


def compose_overview(
    tiles: list[OverviewTile],
    max_width: int = LONGEST_SIDE,
    max_height: int = 1000,
) -> tuple[bytes, tuple[int, int]]:
    """Composes labeled screen tiles into a single overview PNG."""
    if not tiles:
        width, height = 640, 200
        canvas = bytearray(bytes((22, 24, 29)) * (width * height))
        _draw_text(canvas, width, height, 32, 90, "No screens available.", (220, 224, 232), 2)
        return encode_png(bytes(canvas), width, height), (width, height)

    count = len(tiles)
    cols = min(count, max(1, math.ceil(math.sqrt(count))))
    if count == 2:
        cols = 2
    rows = math.ceil(count / cols)

    pad = 12
    header_h = 30
    cell_w = max(240, (max_width - pad * (cols + 1)) // cols)
    has_portrait = any(tile.rgb and tile.height > tile.width for tile in tiles)
    has_landscape = any(tile.rgb and tile.width >= tile.height for tile in tiles)
    aspect = 1.45 if (has_portrait and not has_landscape) else (0.8 if has_portrait else 0.65)
    cell_body_h = max(
        180, min(int(cell_w * aspect), (max_height - pad * (rows + 1)) // rows - header_h)
    )
    cell_h = header_h + cell_body_h
    canvas_w = pad + cols * (cell_w + pad)
    canvas_h = pad + rows * (cell_h + pad)
    while (
        canvas_w > LONGEST_SIDE or canvas_h > LONGEST_SIDE or canvas_w * canvas_h > MOST_PIXELS
    ) and (cell_w > 120 and cell_body_h > 90):
        factor = min(
            LONGEST_SIDE / max(canvas_w, canvas_h),
            (MOST_PIXELS / (canvas_w * canvas_h)) ** 0.5,
        )
        factor = min(factor, 0.96)
        cell_w = max(120, int(cell_w * factor))
        cell_body_h = max(90, int(cell_body_h * factor))
        cell_h = header_h + cell_body_h
        canvas_w = pad + cols * (cell_w + pad)
        canvas_h = pad + rows * (cell_h + pad)

    bg = (18, 20, 24)
    card_bg = (28, 31, 38)
    header_bg = (38, 42, 52)
    border = (56, 62, 76)
    text_fg = (238, 241, 247)
    muted_fg = (160, 168, 184)
    green = (74, 210, 128)
    amber = (232, 174, 68)

    canvas = bytearray(bytes(bg) * (canvas_w * canvas_h))
    for index, tile in enumerate(tiles):
        col, row = index % cols, index // cols
        x0 = pad + col * (cell_w + pad)
        y0 = pad + row * (cell_h + pad)
        _fill_rect(canvas, canvas_w, canvas_h, x0 - 1, y0 - 1, cell_w + 2, cell_h + 2, border)
        _fill_rect(canvas, canvas_w, canvas_h, x0, y0, cell_w, cell_h, card_bg)
        _fill_rect(canvas, canvas_w, canvas_h, x0, y0, cell_w, header_h, header_bg)

        dot_color = green if tile.ok else amber
        _fill_rect(canvas, canvas_w, canvas_h, x0 + 10, y0 + 11, 8, 8, dot_color)
        _draw_text(
            canvas,
            canvas_w,
            canvas_h,
            x0 + 26,
            y0 + 8,
            tile.title,
            text_fg,
            scale=2,
            max_width=cell_w - 36,
        )

        body_y = y0 + header_h
        if tile.rgb and tile.width > 0 and tile.height > 0:
            tw, th = fit_inside(tile.width, tile.height, cell_w, cell_body_h)
            if (tw, th) != (tile.width, tile.height):
                scaled, tw, th = _crop_and_scale_python(
                    tile.rgb, tile.width, tile.height, None, (tw, th)
                )
            else:
                scaled = tile.rgb
            ox = x0 + (cell_w - tw) // 2
            oy = body_y + (cell_body_h - th) // 2
            _blit(canvas, canvas_w, canvas_h, ox, oy, scaled, tw, th)
        else:
            msg = tile.status or "not answering"
            scale = 2 if len(msg) * 12 <= cell_w - 24 else 1
            text_w = len(msg) * 6 * scale
            tx = x0 + max(10, (cell_w - text_w) // 2)
            ty = body_y + (cell_body_h - 7 * scale) // 2
            _draw_text(
                canvas,
                canvas_w,
                canvas_h,
                tx,
                ty,
                msg,
                muted_fg,
                scale=scale,
                max_width=cell_w - 20,
            )

    return encode_png(bytes(canvas), canvas_w, canvas_h), (canvas_w, canvas_h)
