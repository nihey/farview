"""Which computers agents may use, and the actions of the command line."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Callable, NamedTuple

from .machines import DATA, FarviewError, certificate_of, is_phone, monitor_of
from .phones import PhoneScreen, _android_key_command, identify_phone
from .screen import DIRECTIONS, Screen, parse_keys

ALLOWED = DATA / "agents.json"
MOST_STEPS = 100
MOST_SECONDS = 60


def allowed() -> dict[str, str]:
    """The computers that agents may use, by id, each with the certificate it must show."""
    try:
        return json.loads(ALLOWED.read_text())
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        raise FarviewError(f"{ALLOWED} is not valid JSON.") from None


def save(computers: dict[str, str]) -> None:
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    new = ALLOWED.with_suffix(".new")
    descriptor = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as file:
        json.dump(computers, file, indent=2)
    new.replace(ALLOWED)


def check_protocol(machine: dict) -> None:
    if machine["protocol"] not in ("rdp", "android", "ios"):
        raise FarviewError("Agents only control computers over RDP, and USB phones, for now.")


def allow(machine: dict) -> None:
    check_protocol(machine)
    if not sys.stdin.isatty():  # an agent, which must not decide this
        raise FarviewError(
            f"Only a person may allow this. Run it yourself in a terminal: "
            f"farview {machine['id']} --agents allow"
        )
    if is_phone(machine):
        serial = identify_phone(machine)
        action = "see and control" if machine["protocol"] == "android" else "see"
        print(f"Agents on this computer will {action} {machine['name']} over USB.")
        print(f"USB device serial:\n{serial}")
        if input("Allow them? [y/N] ").strip().lower() not in ("y", "yes"):
            raise FarviewError("Nothing changed.")
        save({**allowed(), machine["id"]: f"{machine['protocol']}:{serial}"})
        print(f"Allowed. To stop that: farview {machine['id']} --agents deny")
        return
    certificate = certificate_of(machine)
    print(f"Agents on this computer will see and control {machine['name']} as you do.")
    print(f"It shows this certificate, which you can compare there:\n{certificate}")
    if input("Allow them? [y/N] ").strip().lower() not in ("y", "yes"):
        raise FarviewError("Nothing changed.")
    save({**allowed(), machine["id"]: certificate})
    print(f"Allowed. To stop that: farview {machine['id']} --agents deny")


def deny(machine: dict) -> None:
    save({id: each for id, each in allowed().items() if id != machine["id"]})
    print(f"Agents can no longer use {machine['name']}.")


def certificate_for(machine: dict) -> str:
    check_protocol(machine)
    certificate = allowed().get(machine["id"])
    if not certificate:
        raise FarviewError(
            f"Agents may not use {machine['name']}. "
            f"Its user can allow it with: farview {machine['id']} --agents allow"
        )
    return certificate


def whole(most: int | None = None, least: int = 0) -> Callable[[str], int]:
    def read(word: str) -> int:
        number = int(word)
        if number < least or (most is not None and number > most):
            raise ValueError
        return number

    return read


def seconds(word: str) -> float:
    number = float(word)
    if not 0 <= number <= MOST_SECONDS:
        raise ValueError
    return number


def direction(word: str) -> str:
    if word not in DIRECTIONS:
        raise FarviewError(f"A direction is up, down, left or right, not {word}.")
    return word


def keys(word: str) -> str:
    parse_keys(word)
    return word


# How to read each word after the name of an action.
WORDS: dict[str, Callable] = {
    "X": whole(),
    "Y": whole(),
    "WIDTH": whole(least=1),
    "HEIGHT": whole(least=1),
    "STEPS": whole(MOST_STEPS, least=1),
    "SECONDS": seconds,
    "DIRECTION": direction,
    "KEYS": keys,
    "TEXT": str,
    "FILE": Path,
}


def save_picture(screen: Screen, file: Path, area: tuple | None = None) -> None:
    picture, (width, height) = screen.look(area)
    try:
        file.write_bytes(picture)
    except OSError as error:
        raise FarviewError(f"Cannot write {file}: {error.strerror}.") from None
    print(f"{file}: {width}x{height}")


class Action(NamedTuple):
    words: str
    help: str
    do: Callable


ACTIONS = {
    "look": Action("FILE", "save a picture of the screen, as PNG", save_picture),
    "zoom": Action(
        "X Y WIDTH HEIGHT FILE",
        "save that part of the screen in full detail",
        lambda screen, x, y, width, height, file: save_picture(screen, file, (x, y, width, height)),
    ),
    "click": Action("X Y", "", lambda screen, x, y: screen.click(x, y)),
    "double-click": Action("X Y", "", lambda screen, x, y: screen.click(x, y, count=2)),
    "right-click": Action("X Y", "", lambda screen, x, y: screen.click(x, y, "right")),
    "middle-click": Action("X Y", "", lambda screen, x, y: screen.click(x, y, "middle")),
    "move": Action("X Y", "point without clicking", lambda screen, x, y: screen.move(x, y)),
    "drag": Action(
        "X Y X Y",
        "from the first place to the second",
        lambda screen, x, y, to_x, to_y: screen.drag(x, y, to_x, to_y),
    ),
    "scroll": Action(
        "X Y DIRECTION STEPS",
        "up, down, left or right",
        lambda screen, x, y, direction, steps: screen.scroll(x, y, direction, steps),
    ),
    "type": Action("TEXT", "", lambda screen, text: screen.type(text)),
    "key": Action("KEYS", "such as enter or ctrl+shift+t", lambda screen, keys: screen.press(keys)),
    "copy": Action(
        "TEXT",
        "put it on the computer's clipboard",
        lambda screen, text: screen.write_clipboard(text),
    ),
    "paste": Action(
        "", "print what was copied on the computer", lambda screen: print(screen.read_clipboard())
    ),
    "wait": Action("SECONDS", "", lambda screen, seconds: screen.wait(seconds)),
}


def describe_actions() -> str:
    lines = []
    for name, action in ACTIONS.items():
        lines.append(f"  {f'{name} {action.words}':<30}{action.help}".rstrip())
    return "\n".join(lines)


HELP = f"""\
actions, for agents and scripts; several in one command run in order and in one session:
{describe_actions()}

Places are in the pixels of the pictures that "look" saves. For example:
  farview office click 640 400 type "Good morning" key ctrl+s look screen.png

Agents may only use a computer after: farview office --agents allow
"""


def split(arguments: list[str]) -> tuple[list[str], list[str]]:
    """The options, and the actions after the computer."""
    for number, argument in enumerate(arguments):
        if number and argument in ACTIONS:
            return arguments[:number], arguments[number:]
    # A misspelled action, for a better answer than "unrecognized arguments".
    if len(arguments) > 1 and not arguments[0].startswith("-") and arguments[1][:1] not in "-":
        return arguments[:1], arguments[1:]
    return arguments, []


def open_screen(machine: dict, monitor: int = 1) -> Screen | PhoneScreen:
    target = monitor_of(machine, monitor)
    token = certificate_for(machine)
    if is_phone(machine):
        return PhoneScreen(target, token)
    return Screen(target, token)


def parse(words: list[str], protocol: str = "rdp") -> list[tuple[Action, list]]:
    steps = []
    while words:
        name, *words = words
        action = ACTIONS.get(name)
        if not action:
            raise FarviewError(f"There is no action called {name}. There are: {', '.join(ACTIONS)}")
        expected = action.words.split()
        given, words = words[: len(expected)], words[len(expected) :]
        try:
            if len(given) < len(expected):
                raise ValueError
            values = []
            for kind, word in zip(expected, given):
                if kind == "KEYS" and protocol in ("android", "ios"):
                    if protocol == "android":
                        _android_key_command(word)
                    values.append(word)
                else:
                    values.append(WORDS[kind](word))
        except ValueError:
            raise FarviewError(f"Use it like this: {name} {action.words}") from None
        steps.append((action, values))
    return steps


def places(action: Action, values: list) -> list[tuple[int, int]]:
    kinds = action.words.split()
    return [(values[i], values[i + 1]) for i, kind in enumerate(kinds) if kind == "X"]


def run(machine: dict, monitor: int, words: list[str]) -> None:
    # Everything is checked before the first action, so that a mistake does not leave half done.
    steps = parse(words, machine["protocol"])
    screen = open_screen(machine, monitor)
    try:
        for step in steps:
            for place in places(*step):
                screen.check_place(*place)
        for action, values in steps:
            action.do(screen, *values)
        screen.finish()
    finally:
        screen.close()


def save_overview(file: Path) -> None:
    from .overview import capture_overview

    picture, (width, height), summary = capture_overview(only_allowed=True)
    try:
        file.write_bytes(picture)
    except OSError as error:
        raise FarviewError(f"Cannot write {file}: {error.strerror}.") from None
    print(f"{file}: {width}x{height}")
    for line in summary:
        print(f"  {line}")
