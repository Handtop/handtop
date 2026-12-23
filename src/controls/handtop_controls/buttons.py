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
    show_rear = True

    def __init__(self, pal, show_sticks, stick_clicks=True, model_id="rg35xx-h"):
        self.pal = pal
        self.show_sticks = show_sticks
        self.stick_clicks = stick_clicks
        self.layout = art.layout_for(model_id)
        self.editable = set()
        self.hover = None
        self.highlight = STILL_HIGHLIGHT

    def set_editable(self, enabled, locked):
        targets = self.hit_areas() if enabled else {}
        self.editable = {name for name in targets
                         if name in actions.BUTTON_NAMES and f"desktop.{name}" not in locked}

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


class ButtonDrawing:
    """Keep the exact renderer for normal paints and cache the two breathing endpoints."""

    def __init__(self, handheld):
        self.hh = handheld
        self.origin = (0, 0)
        self.areas = {}
        self.damage = ()
        self.damage_path = None
        self.state = None
        self.endpoints = None
        self.animation_queued = False

    def invalidate(self):
        self.endpoints = None
        self.animation_queued = False

    def queue_animation(self, queue_draw_area):
        self.animation_queued = bool(self.damage)
        for rect in self.damage:
            queue_draw_area(*rect)

    def paint(self, cr, width, height, scale, foreground, amount, animating):
        state = (width, height, scale, foreground, self.hh.pal, self.hh.editable, self.hh.hover)
        queued = self.animation_queued
        self.animation_queued = False
        if (queued and animating and self.endpoints is not None and state == self.state
                and MIN_HIGHLIGHT <= amount <= MAX_HIGHLIGHT):
            self._blend(cr, amount)
            return

        self.endpoints = None
        self.state = state
        k = art.SCALE
        self.hh.extra_width = art.extra_width(width) if self.hh.layout.spread else 0
        x, y, crop_width, _ = self.hh.controls_bounds()
        self.origin = ox, oy = max(0, (width - crop_width * k) // 2) - x * k, -y * k
        self.hh.rear_mid_y = (height - 2 * oy) // (2 * k)
        self.areas = self.hh.hit_areas()
        self.damage = tuple((ox + x0 * k, oy + y0 * k, (x1 - x0) * k, (y1 - y0) * k)
                            for name, (x0, y0, x1, y1) in self.hh.damage_areas().items()
                            if name in self.hh.editable and name != self.hh.hover)
        self._paint(cr, foreground, amount)
        if animating and self.damage:
            self.endpoints = self._render_endpoints(cr, width, height, scale, foreground, amount)

    def _render_endpoints(self, cr, width, height, scale, foreground, amount):
        import cairo

        font_options = cr.get_font_options()
        frames = []
        for level in (MIN_HIGHLIGHT, MAX_HIGHLIGHT):
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width * scale, height * scale)
            surface.set_device_scale(scale, scale)
            frame = cairo.Context(surface)
            frame.set_font_options(font_options)
            self._paint(frame, foreground, level)
            frames.append(surface)
        frame.new_path()
        for rect in self.damage:
            frame.rectangle(*rect)
        self.damage_path = frame.copy_path()
        self.hh.highlight = amount
        return tuple(frames)

    def _blend(self, cr, amount):
        import cairo

        low, high = self.endpoints
        alpha = (amount - MIN_HIGHLIGHT) / (MAX_HIGHLIGHT - MIN_HIGHLIGHT)
        # Blend premultiplied pixels in a group. Masked SOURCE interpolates both colour and
        # alpha, so the theme background shows through the art as it does in a full paint.
        cr.save()
        cr.push_group()
        cr.set_source_surface(low, 0, 0)
        cr.paint()
        # A coalesced GTK paint can cover more than the requested damage. Leave those
        # pixels at the exact low image rather than rounding unchanged colours in the blend.
        cr.new_path()
        cr.append_path(self.damage_path)
        cr.clip()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_surface(high, 0, 0)
        cr.paint_with_alpha(alpha)
        cr.pop_group_to_source()
        cr.paint()
        cr.restore()

    def _paint(self, cr, foreground, amount):
        import cairo

        ox, oy = self.origin
        k = art.SCALE
        self.hh.highlight = amount
        art.paint_pixels(cr, self.hh, ox, oy)
        P = self.hh.pal

        def text(s, x, y, size, color, bold=True):
            x, y = ox + (x + 0.5) * k, oy + (y + 0.5) * k
            cr.select_font_face("Noto Sans", cairo.FONT_SLANT_NORMAL,
                                cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(size)
            e = cr.text_extents(s)
            cr.move_to(round(x - e.x_bearing - e.width / 2), round(y - e.y_bearing - e.height / 2))
            art.src(cr, color)
            cr.show_text(s)

        size = self.hh.face_label_size()
        for label, (x, y) in self.hh.face_centres():
            lit = self.hh.hover == label.lower()
            text(label, x, y, size, P["LABEL_LIT"] if lit else (P["LABEL"] or art.LABEL_COL[label]))
        for label, x, y in self.hh.button_tags():
            text(label, x, y, 9, foreground, bold=False)


class ButtonHighlight:
    """Schedule one redraw from each GTK paint, so hidden Wayland surfaces stop waking the app."""

    def __init__(self, area, window, handheld, redraw_buttons, invalidate):
        from gi.repository import Gdk, Gio, GLib

        self.area, self.window, self.handheld = area, window, handheld
        self.redraw_buttons = redraw_buttons
        self.invalidate = invalidate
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
        self.invalidate()
        if not self._active():
            self._cancel()
        if self.area.get_mapped():
            self.area.queue_draw()

    def frame(self):
        if not self._active():
            self._cancel()
            return STILL_HIGHLIGHT
        if self.timeout is None:
            self.timeout = self.glib.timeout_add(FRAME_MS, self._queue_next)
        return breathing_amount(monotonic() - self.started)

    def _queue_next(self):
        self.timeout = None
        if self._active():
            self.redraw_buttons()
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
