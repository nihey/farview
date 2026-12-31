"""Lightweight system telemetry (CPU, RAM, swap, temperature, disk) for overseen machines.

Reads local Linux metrics directly from /proc and /sys, streams remote Linux/macOS metrics over a
single persistent SSH connection (no repeated handshakes), and polls Android metrics over adb.
Never exposes host addresses, user names or credentials in agent-facing errors.
"""

from __future__ import annotations

import base64
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .machines import FarviewError, is_phone
from .phones import _run_adb, identify_phone

STATS_INTERVAL_SECONDS = 5.0
ANDROID_STATS_INTERVAL_SECONDS = 8.0
SSH_STATS_TIMEOUT = 4

# Self-contained stdlib telemetry script run locally or over one persistent SSH session.
# Prints one JSON line per sample on stdout, works on both Linux and macOS.
_STATS_SCRIPT = """\
import glob, json, os, re, subprocess, sys, time

interval = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
once = len(sys.argv) > 2 and sys.argv[2] == "once"

def read_linux_cpu():
    with open("/proc/stat") as f:
        parts = [int(x) for x in f.readline().split()[1:9]]
    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
    return sum(parts), idle

def read_linux_temp():
    preferred = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "soc_thermal", "x86_pkg_temp")
    by_name = {}
    for name_path in sorted(glob.glob("/sys/class/hwmon/hwmon*/name")):
        try:
            name = open(name_path).read().strip().lower()
        except OSError:
            continue
        folder = os.path.dirname(name_path)
        vals = []
        for tpath in sorted(glob.glob(folder + "/temp*_input")):
            try:
                v = int(open(tpath).read().strip()) / 1000.0
                if 0 < v < 130:
                    vals.append(v)
            except (OSError, ValueError):
                pass
        if vals:
            by_name[name] = max(by_name.get(name, 0.0), max(vals))
    for key in preferred:
        if key in by_name:
            return round(by_name[key], 1)
    if by_name:
        return round(max(by_name.values()), 1)
    zones = []
    for tpath in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
        try:
            v = int(open(tpath).read().strip()) / 1000.0
            if 0 < v < 130:
                zones.append(v)
        except (OSError, ValueError):
            pass
    return round(max(zones), 1) if zones else None

def sample_linux(prev_cpu):
    total, idle = read_linux_cpu()
    if prev_cpu is None:
        time.sleep(0.25)
        t2, i2 = read_linux_cpu()
        dt, di = t2 - total, i2 - idle
        prev_cpu = (t2, i2)
    else:
        dt, di = total - prev_cpu[0], idle - prev_cpu[1]
        prev_cpu = (total, idle)
    cpu_pct = round(max(0.0, min(100.0, 100.0 * (1.0 - di / dt))), 1) if dt > 0 else 0.0

    mem = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, _, rest = line.partition(":")
            if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                mem[k] = int(rest.split()[0]) * 1024
    ram_total = mem.get("MemTotal", 0)
    ram_used = max(0, ram_total - mem.get("MemAvailable", 0))
    swap_total = mem.get("SwapTotal", 0)
    swap_used = max(0, swap_total - mem.get("SwapFree", 0))

    st = os.statvfs("/")
    disk_total = st.f_blocks * st.f_frsize
    disk_used = (st.f_blocks - st.f_bavail) * st.f_frsize

    return {
        "cpu_pct": cpu_pct,
        "ram_used": ram_used,
        "ram_total": ram_total,
        "swap_used": swap_used,
        "swap_total": swap_total,
        "temp_c": read_linux_temp(),
        "disk_used": disk_used,
        "disk_total": disk_total,
    }, prev_cpu

def sample_macos():
    out = {}
    try:
        ncpu = int(subprocess.check_output(["sysctl", "-n", "hw.ncpu"], text=True).strip())
        ps = subprocess.check_output(["ps", "-A", "-o", "%cpu"], text=True)
        total_cpu = sum(float(x) for x in ps.splitlines()[1:] if x.strip())
        out["cpu_pct"] = round(min(100.0, total_cpu / max(1, ncpu)), 1)
    except Exception:
        out["cpu_pct"] = None

    try:
        ram_total = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip())
        vm = subprocess.check_output(["vm_stat"], text=True)
        m_ps = re.search(r"page size of (\\d+) bytes", vm)
        page = int(m_ps.group(1)) if m_ps else 16384
        pages = {}
        for line in vm.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                digits = re.sub(r"[^0-9]", "", v)
                if digits:
                    pages[k.strip()] = int(digits)
        free_like = (
            pages.get("Pages free", 0)
            + pages.get("Pages inactive", 0)
            + pages.get("Pages speculative", 0)
            + pages.get("Pages purgeable", 0)
        ) * page
        out["ram_total"] = ram_total
        out["ram_used"] = max(0, ram_total - free_like)
    except Exception:
        pass

    try:
        sw = subprocess.check_output(["sysctl", "-n", "vm.swapusage"], text=True)
        mt = re.search(r"total\\s*=\\s*([0-9.]+)([KMG])", sw)
        mu = re.search(r"used\\s*=\\s*([0-9.]+)([KMG])", sw)
        mult = {"K": 1024, "M": 1024**2, "G": 1024**3}
        if mt and mu:
            out["swap_total"] = int(float(mt.group(1)) * mult[mt.group(2)])
            out["swap_used"] = int(float(mu.group(1)) * mult[mu.group(2)])
    except Exception:
        pass

    try:
        target = "/System/Volumes/Data" if os.path.exists("/System/Volumes/Data") else "/"
        st = os.statvfs(target)
        out["disk_total"] = st.f_blocks * st.f_frsize
        out["disk_used"] = (st.f_blocks - st.f_bavail) * st.f_frsize
    except Exception:
        pass

    try:
        io = subprocess.check_output(["ioreg", "-r", "-c", "AppleSmartBattery"], text=True, stderr=subprocess.DEVNULL)
        m = re.search(r'"VirtualTemperature"\\s*=\\s*(\\d+)', io) or re.search(r'"Temperature"\\s*=\\s*(\\d+)', io)
        if m:
            v = int(m.group(1))
            out["temp_c"] = round(v / 100.0, 1) if v > 200 else float(v)
    except Exception:
        pass
    return out

prev = None
while True:
    try:
        if sys.platform == "darwin":
            data = sample_macos()
        else:
            data, prev = sample_linux(prev)
        sys.stdout.write(json.dumps(data) + "\\n")
        sys.stdout.flush()
    except BrokenPipeError:
        break
    except Exception:
        pass
    if once:
        break
    time.sleep(interval)
"""


@dataclass
class MachineStats:
    cpu_pct: float | None = None
    ram_used: int | None = None
    ram_total: int | None = None
    swap_used: int | None = None
    swap_total: int | None = None
    temp_c: float | None = None
    disk_used: int | None = None
    disk_total: int | None = None
    battery_pct: int | None = None

    @property
    def ram_pct(self) -> float | None:
        if self.ram_used is not None and self.ram_total:
            return 100.0 * self.ram_used / self.ram_total
        return None

    @property
    def swap_pct(self) -> float | None:
        if self.swap_used is not None and self.swap_total:
            return 100.0 * self.swap_used / self.swap_total
        return None

    @property
    def disk_pct(self) -> float | None:
        if self.disk_used is not None and self.disk_total:
            return 100.0 * self.disk_used / self.disk_total
        return None

    @classmethod
    def from_dict(cls, raw: dict) -> "MachineStats":
        return cls(
            cpu_pct=raw.get("cpu_pct"),
            ram_used=raw.get("ram_used"),
            ram_total=raw.get("ram_total"),
            swap_used=raw.get("swap_used"),
            swap_total=raw.get("swap_total"),
            temp_c=raw.get("temp_c"),
            disk_used=raw.get("disk_used"),
            disk_total=raw.get("disk_total"),
            battery_pct=raw.get("battery_pct"),
        )


def _gb(byte_count: int) -> str:
    gb = byte_count / (1024**3)
    return f"{gb:.1f}" if gb < 10 else f"{gb:.0f}"


def format_stats(stats: MachineStats) -> str:
    """Compact single-line telemetry summary for an overview tile or CLI table."""
    parts: list[str] = []
    if stats.cpu_pct is not None:
        parts.append(f"CPU {stats.cpu_pct:.0f}%")
    if stats.ram_used is not None and stats.ram_total:
        parts.append(f"RAM {_gb(stats.ram_used)}/{_gb(stats.ram_total)}G")
    if stats.swap_used is not None and stats.swap_total:
        parts.append(f"SWP {_gb(stats.swap_used)}/{_gb(stats.swap_total)}G")
    if stats.temp_c is not None:
        parts.append(f"{stats.temp_c:.0f}C")
    if stats.disk_pct is not None:
        parts.append(f"DSK {stats.disk_pct:.0f}%")
    if stats.battery_pct is not None:
        parts.append(f"BAT {stats.battery_pct}%")
    return " · ".join(parts)


def stats_severity(stats: MachineStats) -> str:
    """Returns 'hot', 'warm', or 'ok' based on load, memory, temperature and disk thresholds."""
    if (
        (stats.temp_c is not None and stats.temp_c >= 85)
        or (stats.cpu_pct is not None and stats.cpu_pct >= 90)
        or (stats.ram_pct is not None and stats.ram_pct >= 90)
        or (stats.swap_pct is not None and stats.swap_pct >= 80)
        or (stats.disk_pct is not None and stats.disk_pct >= 92)
    ):
        return "hot"
    if (
        (stats.temp_c is not None and stats.temp_c >= 70)
        or (stats.cpu_pct is not None and stats.cpu_pct >= 75)
        or (stats.ram_pct is not None and stats.ram_pct >= 80)
        or (stats.swap_pct is not None and stats.swap_pct >= 50)
        or (stats.disk_pct is not None and stats.disk_pct >= 85)
    ):
        return "warm"
    return "ok"


def _local_addresses() -> set[str]:
    names = {"127.0.0.1", "::1", "localhost", socket.gethostname(), socket.getfqdn()}
    ip_bin = shutil.which("ip")
    if ip_bin:
        try:
            out = subprocess.check_output([ip_bin, "-o", "addr"], text=True, timeout=2)
            for match in re.finditer(r"inet6?\s+([0-9a-fA-F.:]+)/", out):
                names.add(match.group(1))
        except Exception:
            pass
    return names


def is_local_machine(machine: dict) -> bool:
    host = machine.get("host")
    if not host:
        return True
    local = _local_addresses()
    if host in local:
        return True
    try:
        return socket.gethostbyname(host) in local
    except OSError:
        return False


def _ssh_candidates(machine: dict) -> list[list[str]]:
    ssh = shutil.which("ssh")
    if not ssh:
        return []
    base = [
        ssh,
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={SSH_STATS_TIMEOUT}",
        "-o",
        "LogLevel=ERROR",
    ]
    explicit = machine.get("ssh")
    if explicit:
        return [[*base, "--", str(explicit)]]
    host = machine.get("host")
    if not host:
        return []
    candidates: list[list[str]] = []
    user = machine.get("username")
    if machine.get("protocol") == "vnc" and user:
        candidates.append([*base, "-l", str(user), "--", str(host)])
        candidates.append([*base, "--", str(host)])
    else:
        candidates.append([*base, "--", str(host)])
        if user and user != "farview":
            candidates.append([*base, "-l", str(user), "--", str(host)])
    return candidates


def _remote_stats_command(ssh_cmd: list[str], interval: float, once: bool = False) -> list[str]:
    script = (
        f"import sys; sys.argv = ['stats', {str(interval)!r}"
        + (", 'once'" if once else "")
        + "]\n"
        + _STATS_SCRIPT
    )
    encoded = base64.b64encode(script.encode()).decode("ascii")
    loader = f"import base64;exec(base64.b64decode('{encoded}'))"
    return [*ssh_cmd, "python3", "-c", f'"{loader}"']


def parse_android_stats(
    output: str, prev_cpu: tuple[int, int] | None = None
) -> tuple[MachineStats, tuple[int, int] | None]:
    """Parses combined /proc/stat, /proc/meminfo, df /data, and dumpsys battery output."""
    cpu_pct = None
    mem: dict[str, int] = {}
    disk_used = disk_total = None
    temp_c = None
    battery_pct = None

    for line in output.splitlines():
        s = line.strip()
        if s.startswith("cpu "):
            parts = [int(x) for x in s.split()[1:9]]
            idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
            total = sum(parts)
            if prev_cpu is not None:
                dt, di = total - prev_cpu[0], idle - prev_cpu[1]
                if dt > 0:
                    cpu_pct = round(max(0.0, min(100.0, 100.0 * (1.0 - di / dt))), 1)
            prev_cpu = (total, idle)
        elif ":" in s:
            key, _, val = s.partition(":")
            k = key.strip()
            v = val.strip()
            if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                try:
                    mem[k] = int(v.split()[0]) * 1024
                except ValueError:
                    pass
            elif k == "level":
                try:
                    battery_pct = int(v)
                except ValueError:
                    pass
            elif k == "temperature":
                try:
                    temp_c = round(int(v) / 10.0, 1)
                except ValueError:
                    pass
        elif s.startswith("/") and len(s.split()) >= 5:
            cols = s.split()
            try:
                disk_total = int(cols[1]) * 1024
                disk_used = int(cols[2]) * 1024
            except ValueError:
                pass

    ram_total = mem.get("MemTotal")
    ram_used = (
        max(0, ram_total - mem["MemAvailable"]) if ram_total and "MemAvailable" in mem else None
    )
    swap_total = mem.get("SwapTotal")
    swap_used = max(0, swap_total - mem["SwapFree"]) if swap_total and "SwapFree" in mem else None
    return (
        MachineStats(
            cpu_pct=cpu_pct,
            ram_used=ram_used,
            ram_total=ram_total,
            swap_used=swap_used,
            swap_total=swap_total,
            temp_c=temp_c,
            disk_used=disk_used,
            disk_total=disk_total,
            battery_pct=battery_pct,
        ),
        prev_cpu,
    )


def sample_android_stats(
    machine: dict, prev_cpu: tuple[int, int] | None = None, once: bool = False
) -> tuple[MachineStats | None, tuple[int, int] | None]:
    try:
        serial = identify_phone(machine, timeout=SSH_STATS_TIMEOUT)
    except FarviewError:
        return None, prev_cpu
    cpu_cmd = (
        "head -n 1 /proc/stat; sleep 0.25; head -n 1 /proc/stat; "
        if (once and prev_cpu is None)
        else "head -n 1 /proc/stat; "
    )
    cmd = (
        cpu_cmd + "grep -E '^(MemTotal|MemAvailable|SwapTotal|SwapFree):' /proc/meminfo; "
        "df -k /data | tail -n 1; "
        "dumpsys battery | grep -E '^  (level|temperature):'"
    )
    try:
        result = _run_adb(machine, ["shell", cmd], serial=serial, timeout=6)
    except FarviewError:
        return None, prev_cpu
    if result.returncode != 0:
        return None, prev_cpu
    return parse_android_stats(result.stdout.decode(errors="replace"), prev_cpu)


def sample_once(machine: dict) -> MachineStats | None:
    """Takes a single telemetry snapshot for a computer or Android phone."""
    if is_phone(machine):
        if machine["protocol"] == "android":
            stats, _ = sample_android_stats(machine, once=True)
            return stats
        return None

    if is_local_machine(machine):
        return _sample_local_linux_once()

    for ssh_cmd in _ssh_candidates(machine):
        try:
            res = subprocess.run(
                _remote_stats_command(ssh_cmd, 1.0, once=True),
                capture_output=True,
                text=True,
                timeout=8,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    if line.strip().startswith("{"):
                        return MachineStats.from_dict(json.loads(line))
        except Exception:
            continue
    return None


def _read_local_proc_cpu() -> tuple[int, int]:
    with open("/proc/stat") as f:
        parts = [int(x) for x in f.readline().split()[1:9]]
    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
    return sum(parts), idle


def _read_local_temp() -> float | None:
    preferred = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "soc_thermal", "x86_pkg_temp")
    by_name: dict[str, float] = {}
    for name_path in sorted(glob.glob("/sys/class/hwmon/hwmon*/name")):
        try:
            name = open(name_path).read().strip().lower()
        except OSError:
            continue
        folder = os.path.dirname(name_path)
        vals = []
        for tpath in sorted(glob.glob(folder + "/temp*_input")):
            try:
                v = int(open(tpath).read().strip()) / 1000.0
                if 0 < v < 130:
                    vals.append(v)
            except (OSError, ValueError):
                pass
        if vals:
            by_name[name] = max(by_name.get(name, 0.0), max(vals))
    for key in preferred:
        if key in by_name:
            return round(by_name[key], 1)
    if by_name:
        return round(max(by_name.values()), 1)
    zones = []
    for tpath in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
        try:
            v = int(open(tpath).read().strip()) / 1000.0
            if 0 < v < 130:
                zones.append(v)
        except (OSError, ValueError):
            pass
    return round(max(zones), 1) if zones else None


def _sample_local_linux(
    prev_cpu: tuple[int, int] | None,
) -> tuple[MachineStats, tuple[int, int]]:
    total, idle = _read_local_proc_cpu()
    if prev_cpu is None:
        time.sleep(0.2)
        t2, i2 = _read_local_proc_cpu()
        dt, di = t2 - total, i2 - idle
        prev_cpu = (t2, i2)
    else:
        dt, di = total - prev_cpu[0], idle - prev_cpu[1]
        prev_cpu = (total, idle)
    cpu_pct = round(max(0.0, min(100.0, 100.0 * (1.0 - di / dt))), 1) if dt > 0 else 0.0

    mem: dict[str, int] = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, _, rest = line.partition(":")
            if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                mem[k] = int(rest.split()[0]) * 1024
    ram_total = mem.get("MemTotal", 0)
    ram_used = max(0, ram_total - mem.get("MemAvailable", 0))
    swap_total = mem.get("SwapTotal", 0)
    swap_used = max(0, swap_total - mem.get("SwapFree", 0))

    st = os.statvfs("/")
    disk_total = st.f_blocks * st.f_frsize
    disk_used = (st.f_blocks - st.f_bavail) * st.f_frsize

    return (
        MachineStats(
            cpu_pct=cpu_pct,
            ram_used=ram_used,
            ram_total=ram_total,
            swap_used=swap_used,
            swap_total=swap_total,
            temp_c=_read_local_temp(),
            disk_used=disk_used,
            disk_total=disk_total,
        ),
        prev_cpu,
    )


def _sample_local_linux_once() -> MachineStats | None:
    try:
        stats, _ = _sample_local_linux(None)
        return stats
    except OSError:
        return None


class StatsStream:
    """Background low-CPU telemetry stream for one machine (local, persistent SSH, or adb)."""

    def __init__(
        self,
        machine: dict,
        on_stats: Callable[[MachineStats], None],
        interval: float = STATS_INTERVAL_SECONDS,
    ) -> None:
        self.machine = machine
        self.on_stats = on_stats
        self.interval = interval
        self.stop_event = threading.Event()
        self.proc: subprocess.Popen | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        if is_phone(self.machine):
            if self.machine["protocol"] == "android":
                self._run_android()
            return
        if is_local_machine(self.machine):
            self._run_local()
        else:
            self._run_remote_ssh()

    def _run_local(self) -> None:
        prev: tuple[int, int] | None = None
        while not self.stop_event.is_set():
            try:
                stats, prev = _sample_local_linux(prev)
                self.on_stats(stats)
            except OSError:
                return
            self.stop_event.wait(self.interval)

    def _run_android(self) -> None:
        prev: tuple[int, int] | None = None
        while not self.stop_event.is_set():
            stats, prev = sample_android_stats(self.machine, prev)
            if stats is not None:
                self.on_stats(stats)
            self.stop_event.wait(max(self.interval, ANDROID_STATS_INTERVAL_SECONDS))

    def _run_remote_ssh(self) -> None:
        candidates = _ssh_candidates(self.machine)
        if not candidates:
            return
        while not self.stop_event.is_set():
            got_any = False
            for ssh_cmd in candidates:
                if self.stop_event.is_set():
                    return
                try:
                    proc = subprocess.Popen(
                        _remote_stats_command(ssh_cmd, self.interval),
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        text=True,
                    )
                    self.proc = proc
                    assert proc.stdout is not None
                    for line in proc.stdout:
                        if self.stop_event.is_set():
                            break
                        if line.strip().startswith("{"):
                            try:
                                self.on_stats(MachineStats.from_dict(json.loads(line)))
                                got_any = True
                            except json.JSONDecodeError:
                                pass
                    proc.wait(timeout=2)
                except Exception:
                    pass
                finally:
                    self._stop_proc()
                if got_any:
                    break
            self.stop_event.wait(15.0 if not got_any else 5.0)

    def _stop_proc(self) -> None:
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def close(self) -> None:
        self.stop_event.set()
        self._stop_proc()
