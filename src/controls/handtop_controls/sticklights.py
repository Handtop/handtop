"""Advanced > Stick lights: the lights around the sticks, on models that have them (the profile's
outputs.rgb_leds). They belong to the handheld, so every profile has them, and nothing here can lock
anyone out: a change is on at once, without a trial.

handtop-stick-lights (root) saves the choice, talks to the lights and keeps them right through restarts,
sleep and Screen off. The lights run the effect by themselves; the drawing here only imitates it, while the
page is on screen. docs/apps/stick-lights.md"""
import colorsys
import math
import os
import subprocess

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

TOOL = ["timeout", "-k", "1", "6", "sudo", "-n", "/usr/local/sbin/handtop-stick-lights"]
SAVED = os.environ.get("HANDTOP_LIGHTS_SAVED", "/var/lib/handtop/stick-lights")
COLOURS = (("White", "ffffff"), ("Red", "ff0000"), ("Orange", "ff5000"), ("Yellow", "ffb400"), ("Green", "00ff00"),
           ("Cyan", "00ffc8"), ("Blue", "0000ff"), ("Purple", "8000ff"), ("Pink", "ff0080"))
EFFECTS = (("steady", "Steady"), ("breathe-slow", "Breathing, slow"), ("breathe-medium", "Breathing, medium"),
           ("breathe-fast", "Breathing, fast"), ("cycle", "Colour change"), ("rainbow", "Rainbow"))
OWN_COLOURS = ("cycle", "rainbow")                      # these bring their own, and have a speed
BREATH_S = {"breathe-slow": 10, "breathe-medium": 5, "breathe-fast": 3}       # one breath in the drawing
DEFAULT = {"on": False, "effect": "steady", "speed": 5, "percent": 60, "left": "ffffff", "right": "ffffff",
           "red": True}
FRAME_MS = 80


def load():
    """The saved choice; the same form as handtop-stick-lights "set" takes."""
    try:
        with open(SAVED, encoding="ascii") as f:
            on, effect, speed, percent, left, right, red = f.read().split()
        rgb(left), rgb(right)
        if effect not in dict(EFFECTS):
            raise ValueError(effect)
        return {"on": on == "on", "effect": effect, "speed": min(100, max(1, int(speed))),
                "percent": min(100, max(1, int(percent))), "left": left, "right": right, "red": red == "red"}
    except (OSError, ValueError):
        return dict(DEFAULT)


def words(choice):
    return ["on" if choice["on"] else "off", choice["effect"], str(choice["speed"]), str(choice["percent"]),
            choice["left"], choice["right"],
            "red" if choice["red"] else "plain"]


def rgb(colour):
    if len(colour) != 6:
        raise ValueError(colour)
    return tuple(int(colour[i:i + 2], 16) / 255 for i in (0, 2, 4))


class StickLightsMixin:
    lights_pool = None
    lights_closed = False

    def _sec_lights(self, inner):
        self.lights = load()
        self.lights_sides = (("left", "Left stick"), ("right", "Right stick")) if self.sticks >= 2 else (("left", "Colour"),)
        self.lights_busy = self.lights_again = False
        self.lights_wait = self.lights_timer = None
        self._filling_lights = True
        self.lights_view = Gtk.DrawingArea()
        self.lights_view.set_size_request(-1, 104)
        self.lights_view.connect("draw", self._draw_lights)
        inner.pack_start(self.lights_view, False, False, 0)
        g = self._grid(inner)
        self.lights_on = Gtk.Switch(halign=Gtk.Align.START, active=self.lights["on"])
        self.lights_on.connect("notify::active", lambda s, _p: self._lights_set(on=s.get_active()))
        g.attach(Gtk.Label(label="Lights", xalign=0), 0, 0, 1, 1)
        g.attach(self.lights_on, 1, 0, 1, 1)
        self.lights_parts = []                       # greyed while the lights are off
        self.swatches = {}
        effect = self._list(EFFECTS)[0]
        effect.set_active_id(self.lights["effect"])
        effect.connect("changed", lambda w: self._lights_set(effect=w.get_active_id()))
        row = self._lights_row(g, 1, "Effect", effect)
        self.lights_colours, self.lights_speed = [], []      # shown for the effects that use them
        for side, name in self.lights_sides:
            row = self._lights_row(g, row, name, self._swatches(side, name), self.lights_colours)
        speed, get_speed, put = self._scale(1, 100, 1)
        put(self.lights["speed"])
        speed.connect("value-changed", lambda *_: self._lights_set(speed=int(get_speed())))
        row = self._lights_row(g, row, "Speed", speed.rg_box, self.lights_speed)
        scale, get, put = self._scale(5, 100, 5, 0, "%")
        put(self.lights["percent"])
        scale.connect("value-changed", lambda *_: self._lights_set(percent=max(1, int(get()))))
        row = self._lights_row(g, row, "Brightness", scale.rg_box)
        red = Gtk.Switch(halign=Gtk.Align.START, active=self.lights["red"])
        red.connect("notify::active", lambda s, _p: self._lights_set(red=s.get_active()))
        self._lights_row(g, row, "Red on low battery", red)
        self.lights_note = Gtk.Label(xalign=0)
        self.lights_note.set_line_wrap(True)
        self.lights_note.get_style_context().add_class("rg-dim")
        inner.pack_start(self.lights_note, False, False, 0)
        self._filling_lights = False
        self._lights_show()

    def _lights_row(self, g, row, name, widget, group=None):
        label = Gtk.Label(label=name, xalign=0)
        if group is not None:
            label.show()
            widget.show_all()
            for w in (label, widget):
                w.set_no_show_all(True)
            group += [label, widget]
        g.attach(label, 0, row, 1, 1)
        g.attach(widget, 1, row, 1, 1)
        self.lights_parts += [label, widget]
        return row + 1

    def _swatches(self, side, name):
        box = Gtk.Box(spacing=4)
        self.swatches[side] = {}
        for title, colour in COLOURS:
            b = self._swatch(f"{name}: {title}")
            b.connect("clicked", lambda _b, c=colour: self._lights_set(**{side: c}))
            b.get_child().connect("draw", self._draw_swatch, side, colour)
            self.swatches[side][colour] = b
            box.pack_start(b, False, False, 0)
        other = Gtk.Button(label="…", tooltip_text="Another colour")
        other.connect("clicked", lambda *_: self._lights_other(side, name))
        box.pack_start(other, False, False, 0)
        return box

    @staticmethod
    def _swatch(title):
        b = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("rg-swatch")
        b.get_accessible().set_name(title)
        area = Gtk.DrawingArea()
        area.set_size_request(25, 26)
        b.add(area)
        return b

    def _draw_swatch(self, w, cr, side, colour):
        """A disc of the colour; the chosen one has a ring around it."""
        a = w.get_allocation()
        fg = w.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        alpha = 1 if self.lights["on"] else 0.35
        x, y = a.width / 2, a.height / 2
        cr.arc(x, y, 8, 0, 6.2832)
        cr.set_source_rgba(*rgb(colour), alpha)
        cr.fill_preserve()
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.5 * alpha)
        cr.set_line_width(1)
        cr.stroke()
        if self.lights[side] == colour:
            cr.arc(x, y, 11.5, 0, 6.2832)
            cr.set_source_rgba(fg.red, fg.green, fg.blue, alpha)
            cr.set_line_width(2)
            cr.stroke()

    def _draw_lights(self, w, cr):
        """The sticks from above with the light around them, on a dark case in every theme."""
        a = w.get_allocation()
        n = len(self.lights_sides)
        dark = 1 - self.lights["percent"] / 100
        for i, (side, _name) in enumerate(self.lights_sides):
            x, y, r = a.width * (i + 1) / (n + 1), a.height / 2, a.height / 2 - 6
            cr.arc(x, y, r, 0, 6.2832)
            cr.set_source_rgb(0.11, 0.11, 0.13)
            cr.fill()
            if self.lights["on"]:
                parts = 48 if self.lights["effect"] == "rainbow" else 1
                for width, alpha in ((16, 0.25), (10, 0.4), (5, 1)):
                    for part in range(parts):
                        colour = [c * (1 - 0.65 * dark) for c in self._light_now(side, part / parts)]
                        overlap = 0.02 if parts > 1 else 0
                        cr.arc(x, y, r - 10, math.tau * part / parts, math.tau * (part + 1) / parts + overlap)
                        cr.set_source_rgba(*colour, alpha)
                        cr.set_line_width(width)
                        cr.stroke()
            else:
                cr.arc(x, y, r - 10, 0, 6.2832)
                cr.set_source_rgb(0.3, 0.3, 0.33)
                cr.set_line_width(5)
                cr.stroke()
            cr.arc(x, y, r - 20, 0, 6.2832)
            cr.set_source_rgb(0.22, 0.22, 0.25)
            cr.fill()

    def _light_now(self, side, around):
        """The colour at a point of the ring (around: 0 to 1) at this moment of the effect."""
        effect, now = self.lights["effect"], GLib.get_monotonic_time() / 1e6
        if effect in OWN_COLOURS:
            turn = now * (0.1 + self.lights["speed"] / 100)
            return colorsys.hsv_to_rgb((turn + (around if effect == "rainbow" else 0)) % 1, 1, 1)
        level = 1
        if effect in BREATH_S:
            level = 0.55 - 0.45 * math.cos(math.tau * now / BREATH_S[effect])
        return [c * level for c in rgb(self.lights[side])]

    def _lights_watch(self, *_):
        """Move the drawing only while it is on screen and the effect moves."""
        if not hasattr(self, "lights_view"):
            return
        moves = (self.lights["on"] and self.lights["effect"] != "steady"
                 and self.stack.get_visible_child_name() == "advanced" and self.adv.get_visible_child_name() == "lights")
        if moves and self.lights_timer is None:
            self.lights_timer = GLib.timeout_add(FRAME_MS, lambda: self.lights_view.queue_draw() or True)
        elif not moves and self.lights_timer is not None:
            GLib.source_remove(self.lights_timer)
            self.lights_timer = None

    def _lights_other(self, side, name):
        d = Gtk.ColorChooserDialog(title="Colour" if name == "Colour" else f"{name}: colour", transient_for=self.win, modal=True, use_alpha=False,
                                   show_editor=True)
        now = Gdk.RGBA()
        now.parse("#" + self.lights[side])
        d.set_rgba(now)
        answer, colour = d.run(), d.get_rgba()
        d.destroy()
        if answer == Gtk.ResponseType.OK:
            self._lights_set(**{side: "".join(f"{round(c * 255):02x}" for c in (colour.red, colour.green, colour.blue))})

    def _lights_set(self, **change):
        if self._filling_lights:
            return
        self.lights.update(change)
        if len(self.lights_sides) == 1:
            self.lights["right"] = self.lights["left"]      # all the lights are around the one stick
        self._lights_show()
        if self.lights_wait is None:                         # a slider on the move: a few times a second
            self.lights_wait = GLib.timeout_add(150, self._lights_send)

    def _lights_send(self):
        self.lights_wait = None
        if self.lights_busy and not self.lights_closed:
            self.lights_again = True
            return False
        if self.lights_pool is None:
            from concurrent.futures import ThreadPoolExecutor
            self.lights_pool = ThreadPoolExecutor(max_workers=1)
        self.lights_busy = True
        self.lights_again = False
        self.lights_pool.submit(self._lights_write, words(self.lights))
        return False

    def _lights_write(self, choice):
        try:
            result = subprocess.run(TOOL + ["set"] + choice, stderr=subprocess.PIPE, text=True,
                                    errors="replace", timeout=8)
            error = result.stderr if result.returncode else None
        except (OSError, subprocess.SubprocessError) as e:
            error = str(e)
        if not self.lights_closed:
            GLib.idle_add(self._lights_done, error)

    def _lights_done(self, error):
        if self.lights_closed:
            return
        self.lights_busy = False
        self._lights_show(error)
        if self.lights_again and self.lights_wait is None:
            self._lights_send()

    def lights_stop(self):
        """The GTK loop ends here. Queue the last edit behind the writer, without waiting in GTK."""
        self.lights_closed = True
        if getattr(self, "lights_timer", None) is not None:
            GLib.source_remove(self.lights_timer)
            self.lights_timer = None
        if getattr(self, "lights_wait", None) is not None or getattr(self, "lights_again", False):
            if self.lights_wait is not None:
                GLib.source_remove(self.lights_wait)
            self._lights_send()
        if self.lights_pool is not None:
            self.lights_pool.shutdown(wait=False)

    def _lights_show(self, error=None):
        for widget in self.lights_parts:
            widget.set_sensitive(self.lights["on"])
        own = self.lights["effect"] in OWN_COLOURS
        for widgets, shown in ((self.lights_colours, not own), (self.lights_speed, own)):
            for widget in widgets:
                widget.set_visible(shown)
        self._lights_watch()
        self.lights_view.queue_draw()
        for side in self.swatches.values():
            for b in side.values():
                b.queue_draw()
        if error is not None:
            last = error.strip().splitlines()[-1:] or ["no answer"]
            self.lights_note.set_text(f"The lights couldn't be set ({last[0]}).")
        else:
            self.lights_note.set_text("For this handheld, in every profile. The lights go off with Screen off "
                                      "and use some battery while on.")
