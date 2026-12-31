"""The computers in machines.json."""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import ssl
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
MACHINES = Path(os.environ.get("FARVIEW_MACHINES", PROJECT / "machines.json"))
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "farview"

DEFAULT_PORTS = {"rdp": 3389, "vnc": 5900}
PHONE_PROTOCOLS = ("android", "ios")
ALL_PROTOCOLS = (*DEFAULT_PORTS, *PHONE_PROTOCOLS)
REQUIRED_FIELDS = ("id", "name", "protocol", "host", "username", "password")
PHONE_REQUIRED_FIELDS = ("id", "name", "protocol")
REACH_TIMEOUT_SECONDS = 3
MOST_MONITORS = 4  # as many as farview-share offers
MAX_FPS = 60.0


def is_phone(machine: dict) -> bool:
    return machine.get("protocol") in PHONE_PROTOCOLS


# The first message of RDP, asking for TLS with a login before the desktop (NLA).
RDP_HELLO = bytes.fromhex("030000130ee000000000000100080003000000")
RDP_AGREED = 2
RDP_TRIES = 4
RDP_RETRY_SECONDS = 0.5


class FarviewError(Exception):
    """A problem to show without a stack trace."""


def load_machines() -> list[dict]:
    try:
        machines = json.loads(MACHINES.read_text())
    except FileNotFoundError:
        raise FarviewError(
            f"{MACHINES} does not exist. Copy machines.example.json to it and fill it in."
        ) from None
    except json.JSONDecodeError:
        # The original message is dropped because the file holds passwords.
        raise FarviewError(f"{MACHINES} is not valid JSON.") from None

    if not isinstance(machines, list) or not all(isinstance(each, dict) for each in machines):
        raise FarviewError(f"{MACHINES} must hold a list of computers, like machines.example.json.")
    for number, machine in enumerate(machines, start=1):
        label = f"{machine.get('id', f'computer {number}')} in {MACHINES}"
        protocol = machine.get("protocol")
        required = PHONE_REQUIRED_FIELDS if protocol in PHONE_PROTOCOLS else REQUIRED_FIELDS
        for field in required:
            if not machine.get(field):
                raise FarviewError(f'{label} has no "{field}".')
        # It becomes a file name.
        if not re.fullmatch(r"[a-z0-9-]+", str(machine["id"])):
            raise FarviewError(f'{label}: "id" may only have lowercase letters, digits and dashes.')
        if protocol not in ALL_PROTOCOLS:
            raise FarviewError(f'{label}: "protocol" must be "rdp", "vnc", "android" or "ios".')
        if "ssh" in machine and machine["ssh"] is not None:
            ssh_target = machine["ssh"]
            if (
                not isinstance(ssh_target, str)
                or not ssh_target
                or ssh_target.startswith("-")
                or any(ch.isspace() or ord(ch) < 32 for ch in ssh_target)
            ):
                raise FarviewError(f'{label}: "ssh" has an invalid value.')
        if "fps" in machine and machine["fps"] is not None:
            fps = machine["fps"]
            if not isinstance(fps, (int, float)) or isinstance(fps, bool) or not 0 < fps <= MAX_FPS:
                raise FarviewError(f'{label}: "fps" must be a number between 0 and {int(MAX_FPS)}.')
        if protocol in PHONE_PROTOCOLS:
            if machine.get("monitors", 1) != 1:
                raise FarviewError(f'{label}: a phone has 1 screen ("monitors" must be 1).')
            for field in ("host", "username", "serial"):
                value = machine.get(field)
                if value is not None:
                    if (
                        not isinstance(value, str)
                        or not value
                        or value.startswith("-")
                        or any(ch.isspace() or ord(ch) < 32 for ch in value)
                    ):
                        raise FarviewError(f'{label}: "{field}" has an invalid value.')
            if "port" in machine and machine["port"] is not None:
                port = machine["port"]
                if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
                    raise FarviewError(f'{label}: "port" must be a number from 1 to 65535.')
        elif machine.get("monitors", 1) not in range(1, MOST_MONITORS + 1):
            raise FarviewError(f'{label}: "monitors" must be a number from 1 to {MOST_MONITORS}.')
    return machines


def find_machine(id: str) -> dict:
    machines = load_machines()
    for machine in machines:
        if machine["id"] == id:
            return machine
    known = ", ".join(each["id"] for each in machines)
    raise FarviewError(f"There is no computer called {id}. Known: {known}")


def port_of(machine: dict) -> int:
    return machine.get("port") or DEFAULT_PORTS[machine["protocol"]]


def monitor_of(machine: dict, number: int) -> dict:
    """The computer, as if that monitor was its only one. farview-share gives each its own port."""
    count = machine.get("monitors", 1)
    if not 1 <= number <= count:
        raise FarviewError(
            f"{machine['name']} has {count} monitor{'s' if count > 1 else ''}, "
            f'according to "monitors" in {MACHINES}.'
        )
    if number == 1:
        return machine
    return {
        **machine,
        "id": f"{machine['id']}-monitor-{number}",
        "name": f"{machine['name']}, monitor {number}",
        "port": port_of(machine) + number - 1,
    }


def is_reachable(machine: dict) -> bool:
    if is_phone(machine):
        from . import phones

        return phones.is_reachable(machine)
    try:
        address = (machine["host"], port_of(machine))
        with socket.create_connection(address, REACH_TIMEOUT_SECONDS):
            return True
    except OSError:
        return False


def not_answering(machine: dict) -> FarviewError:
    if machine.get("protocol") == "android":
        return FarviewError(
            f"{machine['name']} is not answering. "
            "Check that it is connected over USB with USB debugging enabled."
        )
    if machine.get("protocol") == "ios":
        return FarviewError(
            f"{machine['name']} is not answering. "
            "Check that it is connected over USB and trusted."
        )
    return FarviewError(
        f"{machine['name']} is not answering. "
        "Check that it is on, awake and connected to the network."
    )


def certificate_of(machine: dict) -> str:
    """The SHA-256 fingerprint of the certificate the computer shows, as "ab:cd:..."."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # it signs its own; the phone compares the fingerprint
    # GNOME turns away whoever comes right after another connection, so this tries again.
    for _ in range(RDP_TRIES):
        try:
            address = (machine["host"], port_of(machine))
            connection = socket.create_connection(address, REACH_TIMEOUT_SECONDS)
        except OSError:
            raise not_answering(machine) from None
        with connection:
            try:
                connection.sendall(RDP_HELLO)
                answer = connection.recv(len(RDP_HELLO))
                if len(answer) == len(RDP_HELLO) and answer[11] == RDP_AGREED:
                    with context.wrap_socket(connection) as secure:
                        certificate = secure.getpeercert(binary_form=True)
                    return hashlib.sha256(certificate).digest().hex(":")
            except OSError:
                pass
        time.sleep(RDP_RETRY_SECONDS)
    raise FarviewError(f"{machine['name']} did not show its certificate. Is RDP set up on it?")
