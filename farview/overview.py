"""Fetch all allowed computers (every monitor) and USB phones into one overview picture."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from .agents import allowed, open_screen
from .imaging import OverviewTile, compose_overview, decode_png_rgb, fit_inside
from .machines import FarviewError, is_phone, load_machines, monitor_of

THUMB_MAX_WIDTH = 960
THUMB_MAX_HEIGHT = 960


def targets_of(
    machines: list[dict], only_allowed: dict[str, str] | None = None
) -> list[tuple[dict, int]]:
    """Expands computers into (machine, monitor) pairs and keeps phones as (machine, 1)."""
    targets: list[tuple[dict, int]] = []
    for machine in machines:
        if only_allowed is not None and machine["id"] not in only_allowed:
            continue
        if is_phone(machine):
            targets.append((machine, 1))
        else:
            for monitor in range(1, machine.get("monitors", 1) + 1):
                targets.append((machine, monitor))
    return targets


def tile_title(machine: dict, monitor: int) -> str:
    if not is_phone(machine) and machine.get("monitors", 1) > 1:
        return f"{machine['id']} - {machine['name']} (m{monitor})"
    return f"{machine['id']} - {machine['name']}"


def _capture_one(
    machine: dict,
    monitor: int,
    fetcher: Callable[[dict, int], tuple[bytes, tuple[int, int]]] | None = None,
) -> tuple[OverviewTile, str]:
    title = tile_title(machine, monitor)
    label = f"{machine['id']} ({machine['name']})"
    if not is_phone(machine) and machine.get("monitors", 1) > 1:
        label = f"{machine['id']} monitor {monitor} ({machine['name']})"

    if machine["protocol"] == "vnc":
        return (
            OverviewTile(title=title, status="VNC (open window to view)", ok=False),
            f"{label}: VNC is not supported for snapshots",
        )

    try:
        if fetcher is not None:
            png_bytes, (width, height) = fetcher(machine, monitor)
        else:
            screen = open_screen(machine, monitor)
            try:
                png_bytes, (width, height) = screen.look()
            finally:
                screen.close()
        tw, th = fit_inside(width, height, THUMB_MAX_WIDTH, THUMB_MAX_HEIGHT)
        rgb, rw, rh = decode_png_rgb(png_bytes, target=(tw, th))
        return (
            OverviewTile(title=title, status="ready", ok=True, rgb=rgb, width=rw, height=rh),
            f"{label}: {width}x{height}",
        )
    except FarviewError as error:
        short = str(error).split(".")[0]
        return (
            OverviewTile(title=title, status=short, ok=False),
            f"{label}: {error}",
        )


def capture_overview(
    machines: list[dict] | None = None,
    only_allowed: bool = True,
    fetcher: Callable[[dict, int], tuple[bytes, tuple[int, int]]] | None = None,
) -> tuple[bytes, tuple[int, int], list[str]]:
    """Captures every target in parallel and returns (png_bytes, (width, height), summary_lines)."""
    all_machines = load_machines() if machines is None else machines
    may_use = allowed() if only_allowed else None
    targets = targets_of(all_machines, may_use)
    if not targets:
        if all_machines and only_allowed:
            raise FarviewError(
                "Agents may not use any computer or phone yet. "
                "Allow one in a terminal with: farview <id> --agents allow"
            )
        raise FarviewError("There are no computers or phones in machines.json.")

    with ThreadPoolExecutor(max_workers=min(8, len(targets))) as pool:
        results = list(
            pool.map(lambda target: _capture_one(target[0], target[1], fetcher), targets)
        )

    tiles = [tile for tile, _ in results]
    summary = [line for _, line in results]
    if only_allowed and may_use is not None:
        hidden = len(all_machines) - sum(1 for m in all_machines if m["id"] in may_use)
        if hidden:
            summary.append(
                f"{hidden} more that agents may not use. "
                "The user can allow one with: farview <id> --agents allow"
            )
    image, size = compose_overview(tiles)
    return image, size, summary
