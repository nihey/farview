"""Live desktop windows for phones and for overseeing all computers and phones at once.

Uses Python's built-in tkinter (Tk 8.6+ supports PNG and PPM directly) so no extra GUI packages
are needed. Invoked detached by bin/farview as:
    python3 -m farview.viewer phone <id> [--fullscreen] [--fps RATE]
    python3 -m farview.viewer overview [--fullscreen] [--fps RATE]
"""

from __future__ import annotations

import argparse
import collections
import math
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Callable

from .agents import allowed
from .imaging import decode_png_rgb, encode_png_rows, encode_ppm, fit_inside, png_size
from .machines import (
    MACHINES,
    MAX_FPS,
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
    SCROLL_MS,
    SWIPE_MS,
    IosSession,
    _escape_android_text,
    _run_adb,
    android_screenshot,
    android_stream_argv,
    identify_phone,
)
from .screen import Screen
from .session import library_path
from .stats import MachineStats, StatsStream, format_stats, stats_severity
from .vnc import VncSession

BG = "#121418"
CARD_BG = "#1c1f26"
HEADER_BG = "#262a34"
BORDER = "#383e4c"
FG = "#eef1f7"
MUTED = "#9aa4b8"
GREEN = "#4ad280"
AMBER = "#e8ae44"
RED = "#f87171"

FPS_STEPS = (0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 30.0, 60.0)
DEFAULT_PHONE_FPS = {"android": 30.0, "ios": 2.0}
DEFAULT_OVERVIEW_FPS = {"rdp": 0.5, "vnc": 0.5, "android": 0.5, "ios": 0.5}


class FpsMeter:
    """Rolling frames-per-second counter over a sliding time window."""

    def __init__(self, window: float = 4.0) -> None:
        self.window = window
        self.stamps: collections.deque[float] = collections.deque()

    def tick(self, now: float | None = None) -> float:
        t = time.monotonic() if now is None else now
        self.stamps.append(t)
        self._prune(t)
        return self.fps(t)

    def _prune(self, now: float) -> None:
        cutoff = now - self.window
        while len(self.stamps) > 1 and self.stamps[0] < cutoff:
            self.stamps.popleft()

    def fps(self, now: float | None = None) -> float:
        t = time.monotonic() if now is None else now
        self._prune(t)
        if len(self.stamps) < 2:
            return 0.0
        span = max(0.001, t - self.stamps[0])
        return (len(self.stamps) - 1) / span


def format_fps(value: float) -> str:
    if value <= 0.05:
        return "0 fps"
    if value < 10:
        return f"{value:.1f} fps"
    return f"{value:.0f} fps"


def format_target_fps(value: float) -> str:
    if value == int(value):
        return f"{int(value)}"
    return f"{value:.1f}"


def step_fps(current: float, delta: int) -> float:
    """Moves current target FPS up (delta > 0) or down (delta < 0) through FPS_STEPS."""
    if delta > 0:
        for step in FPS_STEPS:
            if step > current + 1e-6:
                return step
        return FPS_STEPS[-1]
    for step in reversed(FPS_STEPS):
        if step < current - 1e-6:
            return step
    return FPS_STEPS[0]


def default_fps_for(machine: dict, overview: bool, override: float | None = None) -> float:
    if override is not None:
        return max(0.1, min(MAX_FPS, float(override)))
    configured = machine.get("fps")
    if configured is not None:
        return max(0.1, min(MAX_FPS, float(configured)))
    table = DEFAULT_OVERVIEW_FPS if overview else DEFAULT_PHONE_FPS
    return table.get(machine["protocol"], 2.0)


def _require_tk():
    try:
        import tkinter as tk
    except ImportError:
        raise FarviewError(
            "tkinter is not installed. On Debian/Ubuntu: sudo apt install python3-tk"
        ) from None
    return tk


def _read_exact(stream, count: int) -> bytes:
    buf = bytearray()
    while len(buf) < count:
        chunk = stream.read(count - len(buf))
        if not chunk:
            break
        buf.extend(chunk)
    return bytes(buf)


def _read_ppm_frame(stream) -> tuple[bytes, int, int] | None:
    """Reads one binary P6 PPM frame from a pipe and returns (ppm_bytes, width, height)."""
    tokens: list[bytes] = []
    header = bytearray()
    while len(tokens) < 4:
        ch = stream.read(1)
        if not ch:
            return None
        header.extend(ch)
        if ch == b"#":
            while True:
                c = stream.read(1)
                if not c:
                    return None
                header.extend(c)
                if c == b"\n":
                    break
            continue
        if ch in b" \t\r\n":
            continue
        tok = bytearray(ch)
        while True:
            c = stream.read(1)
            if not c:
                return None
            header.extend(c)
            if c in b" \t\r\n":
                break
            tok.extend(c)
        tokens.append(bytes(tok))
    if tokens[0] != b"P6":
        return None
    width, height, maxval = int(tokens[1]), int(tokens[2]), int(tokens[3])
    if width < 1 or height < 1 or maxval != 255:
        return None
    pixels = _read_exact(stream, width * height * 3)
    if len(pixels) < width * height * 3:
        return None
    return bytes(header) + pixels, width, height


def _terminate(process: subprocess.Popen | None) -> None:
    if not process or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _rdp_frame(screen: Screen, max_w: int, max_h: int) -> bytes:
    """Reads the current RDP framebuffer into a scaled PNG (fv_picture returns PNG-filtered rows)."""
    real_w, real_h = screen.session.size
    tw, th = fit_inside(real_w, real_h, max_w, max_h)
    rows = screen.session.picture(0, 0, real_w, real_h, tw, th)
    return encode_png_rows(rows, tw, th, level=1)


class PhoneWindow:
    """Live window for one Android (interactive) or iOS (view-only) phone."""

    def __init__(self, machine: dict, fullscreen: bool = False, fps: float | None = None) -> None:
        self.tk = _require_tk()
        self.machine = machine
        self.is_android = machine["protocol"] == "android"
        self.serial = identify_phone(machine)
        self.target_fps = default_fps_for(machine, overview=False, override=fps)
        self.fps_meter = FpsMeter(window=3.0)
        self.stop_event = threading.Event()
        self.processes: list[subprocess.Popen] = []
        self.proc_lock = threading.Lock()
        self.ios: IosSession | None = None

        self.real_size: tuple[int, int] = (1080, 2400)
        self.shown_size: tuple[int, int] = (420, 840)
        self.latest_frame: tuple[bytes, int, int] | None = None
        self.frame_lock = threading.Lock()
        self.frame_scheduled = False
        self.photo = None
        self.press_pos: tuple[int, int] | None = None
        self.input_queue: queue.Queue = queue.Queue()
        self.error_text = ""

        self.root = self.tk.Tk()
        self.root.title(machine["name"])
        self.root.configure(bg=BG)
        self.root.geometry("460x920")
        if fullscreen:
            self.root.attributes("-fullscreen", True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<F11>", lambda _e: self._toggle_fullscreen())

        self.label = self.tk.Label(
            self.root, bg=BG, fg=MUTED, text=f"Connecting to {machine['name']}..."
        )
        self.label.pack(fill="both", expand=True)

        bar = self.tk.Frame(self.root, bg=HEADER_BG, height=34)
        bar.pack(fill="x", side="bottom")
        self.status_var = self.tk.StringVar(value=self._status_text())
        self.tk.Label(bar, textvariable=self.status_var, bg=HEADER_BG, fg=MUTED, padx=10).pack(
            side="left"
        )

        if self.is_android:
            for caption, code in (("Recents", 187), ("Home", 3), ("Back", 4)):
                btn = self.tk.Button(
                    bar,
                    text=caption,
                    bg=CARD_BG,
                    fg=FG,
                    activebackground=BORDER,
                    activeforeground=FG,
                    relief="flat",
                    padx=8,
                    pady=2,
                    command=lambda c=code: self._queue_adb(["shell", "input", "keyevent", str(c)]),
                )
                btn.pack(side="right", padx=3, pady=4)

            self.label.bind("<ButtonPress-1>", self._on_press)
            self.label.bind("<ButtonRelease-1>", self._on_release)
            self.label.bind("<Button-3>", self._on_right_click)
            self.label.bind("<Button-4>", lambda e: self._on_scroll(e, "up"))
            self.label.bind("<Button-5>", lambda e: self._on_scroll(e, "down"))
            self.label.bind("<MouseWheel>", self._on_mousewheel)
            self.root.bind("<Key>", self._on_key)
            threading.Thread(target=self._input_worker, daemon=True).start()

        # Live target FPS controls
        fps_box = self.tk.Frame(bar, bg=HEADER_BG)
        fps_box.pack(side="right", padx=6, pady=4)
        self.tk.Button(
            fps_box,
            text="-",
            bg=CARD_BG,
            fg=FG,
            activebackground=BORDER,
            activeforeground=FG,
            relief="flat",
            padx=5,
            pady=1,
            command=lambda: self._adjust_fps(-1),
        ).pack(side="left")
        self.target_var = self.tk.StringVar(value=f"{format_target_fps(self.target_fps)} fps")
        self.tk.Label(fps_box, textvariable=self.target_var, bg=HEADER_BG, fg=FG, padx=4).pack(
            side="left"
        )
        self.tk.Button(
            fps_box,
            text="+",
            bg=CARD_BG,
            fg=FG,
            activebackground=BORDER,
            activeforeground=FG,
            relief="flat",
            padx=5,
            pady=1,
            command=lambda: self._adjust_fps(1),
        ).pack(side="left")

        threading.Thread(target=self._video_worker, daemon=True).start()

    def _status_text(self) -> str:
        if self.error_text:
            return self.error_text
        kind = "Android" if self.is_android else "iPhone (view only)"
        return f"{kind} · {format_fps(self.fps_meter.fps())}"

    def _adjust_fps(self, delta: int) -> None:
        self.target_fps = step_fps(self.target_fps, delta)
        self.target_var.set(f"{format_target_fps(self.target_fps)} fps")

    def _toggle_fullscreen(self) -> None:
        current = bool(self.root.attributes("-fullscreen"))
        self.root.attributes("-fullscreen", not current)

    def _track(self, proc: subprocess.Popen) -> None:
        with self.proc_lock:
            self.processes.append(proc)

    def _untrack(self, proc: subprocess.Popen) -> None:
        with self.proc_lock:
            if proc in self.processes:
                self.processes.remove(proc)

    def _target_box(self) -> tuple[int, int]:
        try:
            w = max(240, self.label.winfo_width())
            h = max(320, self.label.winfo_height())
        except Exception:
            w, h = 460, 880
        return w, h

    def _publish(self, image_bytes: bytes, shown_w: int, shown_h: int) -> None:
        self.error_text = ""
        self.fps_meter.tick()
        with self.frame_lock:
            self.latest_frame = (image_bytes, shown_w, shown_h)
            if self.frame_scheduled:
                return
            self.frame_scheduled = True
        try:
            self.root.after(0, self._render_latest)
        except Exception:
            pass

    def _render_latest(self) -> None:
        with self.frame_lock:
            frame = self.latest_frame
            self.frame_scheduled = False
        if not frame or self.stop_event.is_set():
            return
        data, w, h = frame
        try:
            photo = self.tk.PhotoImage(data=data)
            self.photo = photo
            self.shown_size = (w, h)
            self.label.configure(image=photo, text="")
            self.status_var.set(self._status_text())
        except Exception:
            pass

    def _set_status(self, message: str) -> None:
        self.error_text = message
        try:
            self.root.after(0, lambda: self.status_var.set(message))
        except Exception:
            pass

    def _video_worker(self) -> None:
        if self.is_android:
            self._run_android_video()
        else:
            self._run_ios_video()

    def _run_android_video(self) -> None:
        # Show an immediate screenshot so the window is populated even on a static screen.
        try:
            raw = android_screenshot(self.machine, self.serial)
            self.real_size = png_size(raw)
            tw, th = fit_inside(*self.real_size, *self._target_box())
            rgb, rw, rh = decode_png_rgb(raw, target=(tw, th))
            self._publish(encode_ppm(rgb, rw, rh), rw, rh)
        except FarviewError as error:
            self._set_status(str(error))

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self._poll_android_screenshots()
            return

        while not self.stop_event.is_set():
            box_w, box_h = self._target_box()
            tw, th = fit_inside(*self.real_size, box_w, box_h)
            tw, th = max(2, tw & ~1), max(2, th & ~1)
            stream_proc = None
            dec_proc = None
            got_frame = False
            last_published = 0.0
            try:
                stream_proc = subprocess.Popen(
                    android_stream_argv(self.machine, self.serial),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
                self._track(stream_proc)
                dec_proc = subprocess.Popen(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-threads",
                        "1",
                        "-probesize",
                        "32",
                        "-analyzeduration",
                        "0",
                        "-fflags",
                        "nobuffer",
                        "-flags",
                        "low_delay",
                        "-f",
                        "h264",
                        "-i",
                        "-",
                        "-vf",
                        f"scale={tw}:{th}:force_original_aspect_ratio=decrease",
                        "-f",
                        "image2pipe",
                        "-vcodec",
                        "ppm",
                        "-",
                    ],
                    stdin=stream_proc.stdout,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
                self._track(dec_proc)
                assert stream_proc.stdout and dec_proc.stdout
                stream_proc.stdout.close()
                while not self.stop_event.is_set():
                    frame = _read_ppm_frame(dec_proc.stdout)
                    if not frame:
                        break
                    got_frame = True
                    now = time.monotonic()
                    min_gap = 1.0 / max(0.1, self.target_fps)
                    if now - last_published < min_gap * 0.9:
                        continue
                    last_published = now
                    ppm, fw, fh = frame
                    self._publish(ppm, fw, fh)
            except Exception:
                pass
            finally:
                _terminate(dec_proc)
                _terminate(stream_proc)
                if dec_proc:
                    self._untrack(dec_proc)
                if stream_proc:
                    self._untrack(stream_proc)
            if not got_frame and not self.stop_event.is_set():
                self._poll_android_screenshots()
                return

    def _poll_android_screenshots(self) -> None:
        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                raw = android_screenshot(self.machine, self.serial)
                self.real_size = png_size(raw)
                tw, th = fit_inside(*self.real_size, *self._target_box())
                rgb, rw, rh = decode_png_rgb(raw, target=(tw, th))
                self._publish(encode_ppm(rgb, rw, rh), rw, rh)
            except FarviewError as error:
                self._set_status(str(error))
                self.stop_event.wait(2.0)
                continue
            gap = (1.0 / max(0.1, self.target_fps)) - (time.monotonic() - started)
            if gap > 0:
                self.stop_event.wait(gap)

    def _run_ios_video(self) -> None:
        try:
            self.ios = IosSession(self.machine, self.serial)
        except FarviewError as error:
            self._set_status(str(error))
            return
        while not self.stop_event.is_set() and self.ios and self.ios.is_open:
            started = time.monotonic()
            try:
                box_w, box_h = self._target_box()
                png_bytes, orig = self.ios.snapshot(max_dim=max(box_w, box_h))
                self.real_size = orig
                tw, th = fit_inside(*orig, box_w, box_h)
                rgb, rw, rh = decode_png_rgb(png_bytes, target=(tw, th))
                self._publish(encode_ppm(rgb, rw, rh), rw, rh)
            except FarviewError as error:
                self._set_status(str(error))
                self.stop_event.wait(2.0)
                continue
            gap = (1.0 / max(0.1, self.target_fps)) - (time.monotonic() - started)
            if gap > 0:
                self.stop_event.wait(gap)

    def _map_point(self, event) -> tuple[int, int] | None:
        sw, sh = self.shown_size
        if sw <= 0 or sh <= 0:
            return None
        lw, lh = self.label.winfo_width(), self.label.winfo_height()
        ox = (lw - sw) // 2
        oy = (lh - sh) // 2
        x = event.x - ox
        y = event.y - oy
        if not (0 <= x < sw and 0 <= y < sh):
            return None
        rw, rh = self.real_size
        return round(x * rw / sw), round(y * rh / sh)

    def _queue_adb(self, args: list[str]) -> None:
        self.input_queue.put(args)

    def _input_worker(self) -> None:
        while not self.stop_event.is_set():
            try:
                args = self.input_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if args is None:
                return
            try:
                _run_adb(self.machine, args, serial=self.serial)
            except FarviewError:
                pass

    def _on_press(self, event) -> None:
        self.press_pos = self._map_point(event)

    def _on_release(self, event) -> None:
        start = self.press_pos
        self.press_pos = None
        end = self._map_point(event)
        if not start or not end:
            return
        dist = math.hypot(end[0] - start[0], end[1] - start[1])
        if dist < 24:
            self._queue_adb(["shell", "input", "tap", str(end[0]), str(end[1])])
        else:
            self._queue_adb(
                [
                    "shell",
                    "input",
                    "swipe",
                    str(start[0]),
                    str(start[1]),
                    str(end[0]),
                    str(end[1]),
                    str(SWIPE_MS),
                ]
            )

    def _on_right_click(self, event) -> None:
        pt = self._map_point(event)
        if pt:
            self._queue_adb(
                [
                    "shell",
                    "input",
                    "swipe",
                    str(pt[0]),
                    str(pt[1]),
                    str(pt[0]),
                    str(pt[1]),
                    str(LONG_PRESS_MS),
                ]
            )

    def _on_scroll(self, event, direction: str) -> None:
        pt = self._map_point(event) or (self.real_size[0] // 2, self.real_size[1] // 2)
        dy = int(self.real_size[1] * 0.2) * (1 if direction == "up" else -1)
        ty = max(1, min(self.real_size[1] - 2, pt[1] + dy))
        self._queue_adb(
            ["shell", "input", "swipe", str(pt[0]), str(pt[1]), str(pt[0]), str(ty), str(SCROLL_MS)]
        )

    def _on_mousewheel(self, event) -> None:
        self._on_scroll(event, "up" if event.delta > 0 else "down")

    def _on_key(self, event) -> None:
        sym = event.keysym.lower()
        key_map = {
            "return": "enter",
            "backspace": "backspace",
            "delete": "delete",
            "escape": "back",
            "tab": "tab",
            "up": "up",
            "down": "down",
            "left": "left",
            "right": "right",
            "home": "home",
        }
        if sym in key_map:
            self._queue_adb(["shell", "input", "keyevent", str(ANDROID_KEYS[key_map[sym]])])
        elif event.char and 32 <= ord(event.char) <= 126:
            self._queue_adb(["shell", "input", "text", _escape_android_text(event.char)])

    def close(self) -> None:
        if self.stop_event.is_set():
            return
        self.stop_event.set()
        self.input_queue.put(None)
        if self.ios:
            self.ios.close()
        with self.proc_lock:
            procs = list(self.processes)
        for proc in procs:
            _terminate(proc)
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        self._heartbeat()
        self.root.mainloop()

    def _heartbeat(self) -> None:
        if not self.stop_event.is_set():
            self.status_var.set(self._status_text())
            self.root.after(250, self._heartbeat)


class OverviewWindow:
    """Single live overseeing window showing every configured computer (all monitors) and phone."""

    def __init__(self, fullscreen: bool = False, fps: float | None = None) -> None:
        self.tk = _require_tk()
        self.machines = load_machines()
        if not self.machines:
            raise FarviewError("There are no computers or phones in machines.json.")
        self.stop_event = threading.Event()
        self.allowed_map = allowed()
        self.has_rdp_lib = library_path().exists()

        self.targets: list[tuple[dict, int]] = []
        for machine in self.machines:
            if is_phone(machine):
                self.targets.append((machine, 1))
            else:
                for monitor in range(1, machine.get("monitors", 1) + 1):
                    self.targets.append((machine, monitor))

        self.root = self.tk.Tk()
        self.root.title("farview — overview")
        self.root.configure(bg=BG)
        self.root.geometry("1440x900")
        if fullscreen:
            self.root.attributes("-fullscreen", True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<F11>", lambda _e: self._toggle_fullscreen())
        self.root.bind("q", lambda _e: self.close())

        top = self.tk.Frame(self.root, bg=HEADER_BG, height=38)
        top.pack(fill="x", side="top")
        self.tk.Label(
            top,
            text=f"farview overview — {len(self.targets)} screens (click any screen to open)",
            bg=HEADER_BG,
            fg=FG,
            font=("TkDefaultFont", 10, "bold"),
            padx=12,
            pady=8,
        ).pack(side="left")

        grid = self.tk.Frame(self.root, bg=BG)
        grid.pack(fill="both", expand=True, padx=10, pady=10)

        count = len(self.targets)
        cols = min(count, max(1, math.ceil(math.sqrt(count))))
        rows = math.ceil(count / cols)
        for c in range(cols):
            grid.columnconfigure(c, weight=1, uniform="col")
        for r in range(rows):
            grid.rowconfigure(r, weight=1, uniform="row")

        self.photos: dict[int, object] = {}
        self.tile_widgets: dict[int, tuple] = {}
        self.tile_meters: dict[int, FpsMeter] = {}
        self.tile_target_fps: dict[int, float] = {}
        self.tile_fps_vars: dict[int, object] = {}
        self.machine_stats: dict[str, MachineStats] = {}
        self.tile_stats_labels: dict[int, tuple] = {}
        self.closers: list[Callable[[], None]] = []
        self.closers_lock = threading.Lock()

        seen_machines: set[str] = set()
        for machine, _ in self.targets:
            mid = machine["id"]
            if mid not in seen_machines:
                seen_machines.add(mid)
                stream = StatsStream(
                    machine,
                    on_stats=lambda st, m_id=mid: self._on_machine_stats(m_id, st),
                )
                self._add_closer(stream.close)

        for idx, (machine, monitor) in enumerate(self.targets):
            col, row = idx % cols, idx // cols
            card = self.tk.Frame(grid, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1)
            card.grid(row=row, column=col, sticky="nsew", padx=6, pady=6)

            hdr = self.tk.Frame(card, bg=HEADER_BG, height=28)
            hdr.pack(fill="x", side="top")
            dot = self.tk.Label(hdr, text="●", bg=HEADER_BG, fg=AMBER, padx=6)
            dot.pack(side="left")
            label_text = machine["name"]
            if not is_phone(machine) and machine.get("monitors", 1) > 1:
                label_text = f"{label_text} (m{monitor})"
            title = self.tk.Label(
                hdr, text=label_text, bg=HEADER_BG, fg=FG, font=("TkDefaultFont", 9, "bold")
            )
            title.pack(side="left")

            self.tile_meters[idx] = FpsMeter(window=4.0)
            target = default_fps_for(machine, overview=True, override=fps)
            self.tile_target_fps[idx] = target
            fps_var = self.tk.StringVar(value=self._tile_badge(idx, machine["protocol"]))
            self.tile_fps_vars[idx] = fps_var

            self.tk.Button(
                hdr,
                text="+",
                bg=CARD_BG,
                fg=FG,
                activebackground=BORDER,
                activeforeground=FG,
                relief="flat",
                padx=4,
                pady=0,
                command=lambda i=idx, p=machine["protocol"]: self._adjust_tile_fps(i, p, 1),
            ).pack(side="right", padx=(1, 4), pady=2)
            self.tk.Button(
                hdr,
                text="-",
                bg=CARD_BG,
                fg=FG,
                activebackground=BORDER,
                activeforeground=FG,
                relief="flat",
                padx=4,
                pady=0,
                command=lambda i=idx, p=machine["protocol"]: self._adjust_tile_fps(i, p, -1),
            ).pack(side="right", padx=1, pady=2)

            badge = self.tk.Label(hdr, textvariable=fps_var, bg=HEADER_BG, fg=MUTED, padx=6)
            badge.pack(side="right")

            stats_var = self.tk.StringVar(value="")
            stats_bar = self.tk.Label(
                card,
                textvariable=stats_var,
                bg=HEADER_BG,
                fg=MUTED,
                font=("TkDefaultFont", 8),
                anchor="w",
                padx=8,
                pady=2,
            )
            stats_bar.pack(fill="x", side="bottom")
            self.tile_stats_labels[idx] = (machine["id"], stats_var, stats_bar)

            body = self.tk.Label(
                card, bg=CARD_BG, fg=MUTED, text="Connecting...", cursor="hand2", wraplength=280
            )
            body.pack(fill="both", expand=True)

            opener = lambda _e, m=machine, mon=monitor: self._open_target(m, mon)
            for widget in (card, hdr, dot, title, badge, stats_bar, body):
                widget.bind("<Button-1>", opener)

            self.tile_widgets[idx] = (dot, body)
            threading.Thread(
                target=self._tile_worker, args=(idx, machine, monitor), daemon=True
            ).start()

    def _on_machine_stats(self, machine_id: str, stats: MachineStats) -> None:
        self.machine_stats[machine_id] = stats

    def _tile_badge(self, idx: int, protocol: str) -> str:
        actual = format_fps(self.tile_meters[idx].fps())
        target = format_target_fps(self.tile_target_fps[idx])
        return f"{protocol.upper()} · {actual} / {target}"

    def _adjust_tile_fps(self, idx: int, protocol: str, delta: int) -> None:
        self.tile_target_fps[idx] = step_fps(self.tile_target_fps[idx], delta)
        self.tile_fps_vars[idx].set(self._tile_badge(idx, protocol))

    def _toggle_fullscreen(self) -> None:
        current = bool(self.root.attributes("-fullscreen"))
        self.root.attributes("-fullscreen", not current)

    def _open_target(self, machine: dict, monitor: int) -> None:
        cmd = [str(PROJECT / "bin/farview"), machine["id"]]
        if not is_phone(machine) and monitor > 1:
            cmd += ["-m", str(monitor)]
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    def _tile_box(self, idx: int) -> tuple[int, int]:
        _, body = self.tile_widgets[idx]
        try:
            w = max(220, body.winfo_width() - 8)
            h = max(160, body.winfo_height() - 8)
            return w, h
        except Exception:
            return 440, 300

    def _update_tile(self, idx: int, ok: bool, ppm: bytes | None = None, text: str = "") -> None:
        if self.stop_event.is_set():
            return
        if ok and ppm:
            self.tile_meters[idx].tick()

        def apply() -> None:
            if self.stop_event.is_set():
                return
            dot, body = self.tile_widgets[idx]
            dot.configure(fg=GREEN if ok else AMBER)
            if ppm:
                try:
                    photo = self.tk.PhotoImage(data=ppm)
                    self.photos[idx] = photo
                    body.configure(image=photo, text="")
                    return
                except Exception:
                    pass
            self.photos.pop(idx, None)
            body.configure(image="", text=text)

        try:
            self.root.after(0, apply)
        except Exception:
            pass

    def _add_closer(self, fn: Callable[[], None]) -> None:
        with self.closers_lock:
            self.closers.append(fn)

    def _tile_worker(self, idx: int, machine: dict, monitor: int) -> None:
        proto = machine["protocol"]
        if proto == "vnc":
            self._vnc_tile_worker(idx, machine)
        elif proto == "rdp":
            self._rdp_tile_worker(idx, machine, monitor)
        elif proto == "android":
            self._android_tile_worker(idx, machine)
        elif proto == "ios":
            self._ios_tile_worker(idx, machine)

    def _wait_for_config_change(self, previous_mtime: float) -> float:
        """Waits without retrying a refused login until machines.json is edited."""
        while not self.stop_event.is_set():
            try:
                current = MACHINES.stat().st_mtime
            except OSError:
                current = previous_mtime
            if current != previous_mtime:
                return current
            self.stop_event.wait(2.0)
        return previous_mtime

    def _vnc_tile_worker(self, idx: int, machine: dict) -> None:
        session: VncSession | None = None
        last_box: tuple[int, int] | None = None
        rendered = False
        backoff = 5.0
        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                if session is None or not session.is_open:
                    if session is not None:
                        session.close()
                    try:
                        current = find_machine(machine["id"])
                    except FarviewError:
                        current = machine
                    session = VncSession(current)
                    self._add_closer(session.close)
                    rendered = False
                    backoff = 5.0
                changed = session.update()
                box = self._tile_box(idx)
                if session.has_frame and (changed or not rendered or box != last_box):
                    frame = session.frame_png(*box)
                    self._update_tile(idx, True, ppm=frame)
                    last_box = box
                    rendered = True
            except FarviewError as error:
                if session is not None:
                    session.close()
                    session = None
                    rendered = False
                message = str(error)
                self._update_tile(idx, False, text=message)
                if "refused the user name or password" in message:
                    # Do not hammer VNC with a bad password (macOS locks out repeated failures).
                    try:
                        mtime = MACHINES.stat().st_mtime
                    except OSError:
                        mtime = 0.0
                    self._wait_for_config_change(mtime)
                    backoff = 5.0
                else:
                    self.stop_event.wait(backoff)
                    backoff = min(60.0, backoff * 2.0)
                continue
            gap = (1.0 / max(0.1, self.tile_target_fps[idx])) - (time.monotonic() - started)
            if gap > 0:
                self.stop_event.wait(gap)
        if session is not None:
            session.close()

    def _rdp_tile_worker(self, idx: int, machine: dict, monitor: int) -> None:
        fingerprint = self.allowed_map.get(machine["id"])
        if not self.has_rdp_lib:
            self._update_tile(
                idx, False, text="Run hosts/build-library.sh for live RDP preview (click to open)"
            )
            return
        if not fingerprint:
            self._update_tile(
                idx,
                False,
                text=f"Run: farview {machine['id']} --agents allow\n(or click to open)",
            )
            return

        screen: Screen | None = None
        last_painted = -1.0
        last_box: tuple[int, int] | None = None
        backoff = 5.0
        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                just_opened = False
                if screen is None or not screen.is_open:
                    if screen is not None:
                        screen.close()
                    try:
                        current = find_machine(machine["id"])
                    except FarviewError:
                        current = machine
                    screen = Screen(monitor_of(current, monitor), fingerprint)
                    self._add_closer(screen.close)
                    last_painted = -1.0
                    backoff = 5.0
                    just_opened = True
                target = self.tile_target_fps[idx]
                if target < 5.0:
                    if just_opened:
                        screen.session.suppress(True)
                    else:
                        screen.session.sample_frame(timeout=0.6)
                else:
                    screen.session.suppress(False)
                box = self._tile_box(idx)
                painted = screen.session.painted_at
                if painted != last_painted or box != last_box:
                    frame = _rdp_frame(screen, *box)
                    self._update_tile(idx, True, ppm=frame)
                    last_painted = painted
                    last_box = box
            except FarviewError as error:
                if screen is not None:
                    screen.close()
                    screen = None
                    last_painted = -1.0
                message = str(error)
                self._update_tile(idx, False, text=message)
                if "refused the user name or the password" in message:
                    try:
                        mtime = MACHINES.stat().st_mtime
                    except OSError:
                        mtime = 0.0
                    self._wait_for_config_change(mtime)
                    backoff = 5.0
                else:
                    self.stop_event.wait(backoff)
                    backoff = min(60.0, backoff * 2.0)
                continue
            gap = (1.0 / max(0.1, self.tile_target_fps[idx])) - (time.monotonic() - started)
            if gap > 0:
                self.stop_event.wait(gap)
        if screen is not None:
            screen.close()

    def _android_tile_stream(self, idx: int, machine: dict, serial: str, ffmpeg: str) -> None:
        """Streams H.264 into an overview tile while its target FPS is above 2."""
        box_w, box_h = self._tile_box(idx)
        stream_proc = None
        dec_proc = None
        last_published = 0.0
        try:
            stream_proc = subprocess.Popen(
                android_stream_argv(machine, serial),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            dec_proc = subprocess.Popen(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-threads",
                    "1",
                    "-probesize",
                    "32",
                    "-analyzeduration",
                    "0",
                    "-fflags",
                    "nobuffer",
                    "-flags",
                    "low_delay",
                    "-f",
                    "h264",
                    "-i",
                    "-",
                    "-vf",
                    f"scale={max(2, box_w & ~1)}:{max(2, box_h & ~1)}:force_original_aspect_ratio=decrease",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "ppm",
                    "-",
                ],
                stdin=stream_proc.stdout,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            self._add_closer(lambda p=dec_proc: _terminate(p))
            self._add_closer(lambda p=stream_proc: _terminate(p))
            assert stream_proc.stdout and dec_proc.stdout
            stream_proc.stdout.close()
            while not self.stop_event.is_set() and self.tile_target_fps[idx] > 2.0:
                frame = _read_ppm_frame(dec_proc.stdout)
                if not frame:
                    break
                now = time.monotonic()
                min_gap = 1.0 / max(0.1, self.tile_target_fps[idx])
                if now - last_published < min_gap * 0.9:
                    continue
                last_published = now
                self._update_tile(idx, True, ppm=frame[0])
        except Exception:
            pass
        finally:
            _terminate(dec_proc)
            _terminate(stream_proc)

    def _android_tile_worker(self, idx: int, machine: dict) -> None:
        ffmpeg = shutil.which("ffmpeg")
        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                serial = identify_phone(machine)
                if self.tile_target_fps[idx] > 2.0 and ffmpeg:
                    self._android_tile_stream(idx, machine, serial, ffmpeg)
                    continue
                raw = android_screenshot(machine, serial)
                w, h = png_size(raw)
                tw, th = fit_inside(w, h, *self._tile_box(idx))
                rgb, rw, rh = decode_png_rgb(raw, target=(tw, th))
                self._update_tile(idx, True, ppm=encode_ppm(rgb, rw, rh))
            except FarviewError as error:
                self._update_tile(idx, False, text=str(error))
                self.stop_event.wait(4.0)
                continue
            gap = (1.0 / max(0.1, self.tile_target_fps[idx])) - (time.monotonic() - started)
            if gap > 0:
                self.stop_event.wait(gap)

    def _ios_tile_worker(self, idx: int, machine: dict) -> None:
        session: IosSession | None = None
        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                if session is None or not session.is_open:
                    if session is not None:
                        session.close()
                    serial = identify_phone(machine)
                    session = IosSession(machine, serial)
                    self._add_closer(session.close)
                box_w, box_h = self._tile_box(idx)
                png_bytes, orig = session.snapshot(max_dim=max(box_w, box_h))
                tw, th = fit_inside(*orig, box_w, box_h)
                rgb, rw, rh = decode_png_rgb(png_bytes, target=(tw, th))
                self._update_tile(idx, True, ppm=encode_ppm(rgb, rw, rh))
            except FarviewError as error:
                if session is not None:
                    session.close()
                    session = None
                self._update_tile(idx, False, text=str(error))
                self.stop_event.wait(4.0)
                continue
            gap = (1.0 / max(0.1, self.tile_target_fps[idx])) - (time.monotonic() - started)
            if gap > 0:
                self.stop_event.wait(gap)
        if session is not None:
            session.close()

    def close(self) -> None:
        if self.stop_event.is_set():
            return
        self.stop_event.set()
        with self.closers_lock:
            closers = list(self.closers)
        for closer in closers:
            try:
                closer()
            except Exception:
                pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        self._heartbeat()
        self.root.mainloop()

    def _heartbeat(self) -> None:
        if not self.stop_event.is_set():
            for idx, (machine, _) in enumerate(self.targets):
                self.tile_fps_vars[idx].set(self._tile_badge(idx, machine["protocol"]))
                mid, stats_var, stats_bar = self.tile_stats_labels[idx]
                st = self.machine_stats.get(mid)
                if st is not None:
                    stats_var.set(format_stats(st))
                    sev = stats_severity(st)
                    stats_bar.configure(
                        fg=RED if sev == "hot" else (AMBER if sev == "warm" else MUTED)
                    )
            self.root.after(1000, self._heartbeat)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="farview-viewer")
    sub = parser.add_subparsers(dest="mode", required=True)
    p_phone = sub.add_parser("phone")
    p_phone.add_argument("id")
    p_phone.add_argument("-f", "--fullscreen", action="store_true")
    p_phone.add_argument("--fps", type=float, default=None)
    p_over = sub.add_parser("overview")
    p_over.add_argument("-f", "--fullscreen", action="store_true")
    p_over.add_argument("--fps", type=float, default=None)
    args = parser.parse_args(argv)

    window = (
        PhoneWindow(find_machine(args.id), fullscreen=args.fullscreen, fps=args.fps)
        if args.mode == "phone"
        else OverviewWindow(fullscreen=args.fullscreen, fps=args.fps)
    )
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: window.root.after(0, window.close))
    window.run()


if __name__ == "__main__":
    try:
        main()
    except FarviewError as error:
        sys.exit(f"farview: {error}")
