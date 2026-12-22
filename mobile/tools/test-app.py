#!/usr/bin/python3
"""Fills the test desktop with a red bar and a text field, and reports what reaches them.

Writes {"text", "clicks", "scroll", "clipboard"} to the JSON file given as argument.
"""

import json
import os
import sys

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

BAR_HEIGHT = 200
state = {"text": "", "clicks": [], "scroll": [0, 0], "clipboard": None}


def save() -> None:
    temporary = sys.argv[1] + ".new"
    with open(temporary, "w") as file:
        json.dump(state, file)
    os.replace(temporary, sys.argv[1])


def activate(app: Gtk.Application) -> None:
    """Waits for a screen: the desktop has none until someone connects."""
    monitors = Gdk.Display.get_default().get_monitors()
    app.hold()
    save()

    def screen_added(*_arguments: object) -> None:
        if not monitors.get_n_items():
            return
        if not app.get_windows():
            open_window(app)
        # The window leaves full screen when the visitor, and so the screen, goes away.
        for window in app.get_windows():
            window.unfullscreen()
            window.fullscreen()

    monitors.connect("items-changed", screen_added)
    screen_added()


def open_window(app: Gtk.Application) -> None:
    css = Gtk.CssProvider()
    css.load_from_string(".bar { background: #ff0000; } textview { font-size: 24px; }")
    display = Gdk.Display.get_default()
    Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_USER)

    window = Gtk.ApplicationWindow(application=app)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    bar = Gtk.Box(height_request=BAR_HEIGHT, css_classes=["bar"])
    text = Gtk.TextView()
    box.append(bar)
    box.append(Gtk.ScrolledWindow(child=text, vexpand=True))
    window.set_child(box)

    def changed(buffer: Gtk.TextBuffer) -> None:
        state["text"] = buffer.props.text
        save()

    def pressed(gesture: Gtk.GestureClick, _count: int, x: float, y: float) -> None:
        state["clicks"].append([gesture.get_current_button(), round(x), round(y)])
        save()

    def scrolled(_controller: Gtk.EventControllerScroll, dx: float, dy: float) -> bool:
        state["scroll"] = [state["scroll"][0] + dx, state["scroll"][1] + dy]
        save()
        return False

    def copied(clipboard: Gdk.Clipboard) -> None:
        def done(source: Gdk.Clipboard, result: object) -> None:
            try:
                state["clipboard"] = source.read_text_finish(result)
                save()
            except GLib.Error:
                pass

        clipboard.read_text_async(None, done)

    text.get_buffer().connect("changed", changed)
    display.get_clipboard().connect("changed", copied)
    click = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
    click.connect("pressed", pressed)
    window.add_controller(click)
    scroll = Gtk.EventControllerScroll(
        flags=Gtk.EventControllerScrollFlags.BOTH_AXES,
        propagation_phase=Gtk.PropagationPhase.CAPTURE,
    )
    scroll.connect("scroll", scrolled)
    window.add_controller(scroll)
    window.fullscreen()
    window.present()
    text.grab_focus()


application = Gtk.Application(application_id="org.farview.TestApp")
application.connect("activate", activate)
application.run([])
