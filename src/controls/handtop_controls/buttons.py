"""Editable highlights and hover feedback for the Controls drawing."""
import logging
import math
import os
from time import monotonic

from . import actions, art


FRAME_MS = 80
PERIOD = 3.6
MIN_HIGHLIGHT, MAX_HIGHLIGHT = 0.18, 0.42
STILL_HIGHLIGHT = (MIN_HIGHLIGHT + MAX_HIGHLIGHT) / 2
ANIMATIONS = "gtk-enable-animations"

# Physical button names -> the names used by the shared painter for pressed buttons.
PRESSED_NAMES = {label.lower(): name for label, name in art.FACE.items()}


def breathing_amount(seconds):
    phase = (1 - math.cos(math.tau * (seconds % PERIOD) / PERIOD)) / 2
    return MIN_HIGHLIGHT + (MAX_HIGHLIGHT - MIN_HIGHLIGHT) * phase


class Handheld(art.Painter):
    def __init__(self, pal, show_sticks):
        self.pal = pal
        self.show_sticks = show_sticks
        self.editable = set()
        self.hover = None
        self.highlight = STILL_HIGHLIGHT

    def set_editable(self, enabled, locked):
        self.editable = {name for name, _ in actions.BUTTONS
                         if enabled and actions.available(name, self.show_sticks)
                         and f"desktop.{name}" not in locked}

    def set_hover(self, name):
        hover = name if name in self.editable else None
        if hover == self.hover:
            return False
        self.hover = hover
        return True

    def report(self):
        trig = [255 if self.hover == name else 0 for name in ("l2", "r2")]
        return 0, 8, [128, 128, 128, 128], trig

    def pressed(self, name):
        return PRESSED_NAMES.get(self.hover, self.hover) == name

    def idle_button_fill(self, name, color):
        if name not in self.editable:
            return color
        lit = self.pal["LIT"]
        # Blend the premultiplied colours so the light theme's translucent art stays translucent.
        base_weight = (1 - self.highlight) * (color[3] if len(color) == 4 else 1)
        lit_weight = self.highlight * (lit[3] if len(lit) == 4 else 1)
        alpha = base_weight + lit_weight
        if not alpha:
            return color
        return tuple((base * base_weight + glow * lit_weight) / alpha
                     for base, glow in zip(color[:3], lit[:3])) + (alpha,)


class ButtonHighlight:
    """Schedule one redraw from each GTK paint, so hidden Wayland surfaces stop waking the app."""

    def __init__(self, area, window, handheld):
        from gi.repository import Gdk, Gio, GLib

        self.area, self.window, self.handheld = area, window, handheld
        self.glib = GLib
        self.hidden_states = Gdk.WindowState.ICONIFIED | Gdk.WindowState.WITHDRAWN
        self.settings = area.get_settings()
        self.started = monotonic()
        self.timeout = None
        self.monitor = None
        self.screen_off = False
        # Inherited by the app in both the Virtual and focused headless sessions.
        self.fixed = bool(os.environ.get("HANDTOP_TEST_OUT"))
        if not self.fixed:
            run_dir = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
            self.screen_flag = Gio.File.new_for_path(os.path.join(run_dir, "rg35xxh-screen-off"))
            try:
                self.monitor = self.screen_flag.monitor_file(Gio.FileMonitorFlags.NONE, None)
            except GLib.Error as exc:
                logging.warning("Controls could not watch for Screen off: %s", exc)
                self.fixed = True
            else:
                self.monitor.connect("changed", self._screen_changed)
                self.screen_off = self.screen_flag.query_exists()
        self.settings_handler = self.settings.connect(f"notify::{ANIMATIONS}", self.sync)
        self.area.connect_after("map", self.sync)
        self.area.connect("unmap", self._cancel)
        self.window.connect_after("window-state-event", self.sync)
        self.window.connect("destroy", self._destroy)

    def _active(self):
        return (not self.fixed and not self.screen_off and bool(self.handheld.editable)
                and self.area.get_mapped() and self.window.get_mapped()
                and not (self.window.get_window().get_state() & self.hidden_states)
                and self.settings.get_property(ANIMATIONS))

    def sync(self, *_):
        if not self._active():
            self._cancel()
        if self.area.get_mapped():
            self.area.queue_draw()

    def frame(self):
        if not self._active():
            return STILL_HIGHLIGHT
        if self.timeout is None:
            self.timeout = self.glib.timeout_add(FRAME_MS, self._queue_next)
        return breathing_amount(monotonic() - self.started)

    def _queue_next(self):
        self.timeout = None
        if self._active():
            self.area.queue_draw()
        return False

    def _cancel(self, *_):
        if self.timeout is not None:
            self.glib.source_remove(self.timeout)
            self.timeout = None

    def _screen_changed(self, *_):
        off = self.screen_flag.query_exists()
        if off != self.screen_off:
            self.screen_off = off
            self.sync()

    def _destroy(self, *_):
        self._cancel()
        self.settings.disconnect(self.settings_handler)
        if self.monitor is not None:
            self.monitor.cancel()
