"""Advanced > Calibration: measure how far each stick of this handheld reaches, all the way round,
and use that as its edge. It belongs to the handheld, so every profile and every mode has it.

The input daemon holds the sticks: it measures while they are rolled, applies the result and says
where they are (docs/services/input-daemon.md, "Stick calibration"; the arithmetic is sticks.py).

  idle    the sticks live on a grid; Calibrate, Re-center, Reset
  centre  hands off for 3 s, then the driver takes the centre again
  roll    each stick around its edge; a ring fills with the directions measured
  trial   the new edge is on: the old and the new shape, Keep / Undo with a countdown"""
import math
import os
import subprocess
import time

import cairo
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import buttontest  # noqa: E402
from . import store  # noqa: E402
from rg35xxh_inputd import config, sticks  # noqa: E402

TRIAL_SECONDS = 30      # longer than for the buttons: there is time to roll both sticks once more
HANDS_OFF_SECONDS = 3
READ_MS = 50
ANSWER_SECONDS = 3      # includes the driver's reopen and ten samples


class Request(buttontest.Request):
    NAMES = "rg35xxh-controls-calibration.want", "rg35xxh-controls-calibration"
    phase = "show"

    def text(self):
        text = f"{self.id} {self.phase}"
        return text if self.phase == "show" else f"{text} {config.trial_clock()}"

    def read(self):
        data = super().read()
        if data and data.get("phase") in ("centre", "roll"):
            renewed = data.get("renewed")
            if not isinstance(renewed, (int, float)) or not 0 <= config.trial_clock() - renewed < 2:
                return None
        return data

    def set_phase(self, phase):
        self.phase = phase
        self.keep()


class Trace:
    """Where a stick went while its edge is checked: the furthest point in each direction."""

    def __init__(self):
        self.points = {}

    def add(self, x, y):
        r = math.hypot(x, y)
        if r > 0.6:
            i = round(math.atan2(y, x) / math.tau * sticks.BINS) % sticks.BINS
            if r >= math.hypot(*self.points.get(i, (0, 0))):
                self.points[i] = (x, y)

    def full(self):
        return len(self.points) >= 0.8 * sticks.BINS

    def outline(self):
        return [self.points[i] for i in sorted(self.points)]


def before(reach):
    """The shape an uncalibrated stick with this reach has in games."""
    return [sticks.plain(x, y) for x, y in sticks.edge(reach)]


def save(shapes):
    """Keep shapes ({}: no calibration), then end the trial: no moment without either."""
    if shapes:
        store._write_atomic(sticks.path(), sticks.to_json(shapes))
    else:
        try:
            store.os.unlink(sticks.path())
        except FileNotFoundError:
            pass
    sticks.cancel_trial()


def start_trial(shapes):
    until = config.trial_clock() + TRIAL_SECONDS
    store._write_atomic(sticks.trial_path(), sticks.to_json(shapes, until))
    return until


class CalibrationMixin:
    def _sec_calibration(self, inner):
        self.cal_req = None
        self.cal_state = "idle"
        self.cal_data = None
        self.cal_timers = []
        self.cal_reach, self.cal_trace, self.cal_new = {}, {}, {}
        self.cal_until = 0
        self.cal_message = self.cal_again = ""
        self.cal_saved = {}                    # reaches of the kept calibration
        self.cal_drawn = self.cal_back = None  # what is on screen; the grid under it
        self.cal_text = self._cal_label()
        inner.pack_start(self.cal_text, False, False, 0)
        self.cal_view = Gtk.DrawingArea()
        self.cal_view.set_size_request(-1, 226)
        self.cal_view.connect("draw", self._cal_draw)
        inner.pack_start(self.cal_view, False, False, 0)
        row = Gtk.Box(spacing=6)
        self.cal_buttons = {}
        two = self.sticks >= 2
        for name, text, fn in (("start", "Calibrate…", self._cal_start), ("undo", "Undo", self._cal_undo),
                               ("keep", "Keep", self._cal_keep), ("cancel", "Cancel", self._cal_undo),
                               ("part", "Only the finished stick", self._cal_measured),
                               ("recenter", "Re-center " + ("sticks" if two else "stick"),
                                lambda: subprocess.Popen(["rg35xxh-recenter-sticks"])),
                               ("reset", "Reset", self._cal_reset)):
            b = Gtk.Button(label=text, no_show_all=True)
            b.connect("clicked", lambda _b, f=fn: f())
            self.cal_buttons[name] = b
            row.pack_start(b, False, False, 0)
        inner.pack_start(row, False, False, 0)
        self.cal_note = self._cal_label(dim=True)
        inner.pack_start(self.cal_note, False, False, 0)
        self._cal_show()

    @staticmethod
    def _cal_label(dim=False):
        lab = Gtk.Label(xalign=0)
        lab.set_line_wrap(True)
        if dim:
            lab.get_style_context().add_class("rg-dim")
        return lab

    # ---- on screen or not ----------------------------------------------------------------------
    def _calibration_watch(self):
        """Ask the daemon only while the section is on screen; leaving it undoes what isn't kept."""
        if not hasattr(self, "cal_view"):
            return
        on = (self.stack.get_visible_child_name() == "advanced"
              and self.adv.get_visible_child_name() == "calibration")
        if on and self.cal_req is None:
            try:
                self.cal_req = Request()
            except OSError as e:
                self._error("Could not open the calibration", str(e))
                return
            self.cal_state = "idle"
            self.cal_message = ""
            self._cal_load()
            self.cal_timers = [GLib.timeout_add(buttontest.KEEP_MS, self._cal_keep_alive),
                               GLib.timeout_add(READ_MS, self._cal_read)]
            self._cal_show()
        elif not on:
            self.calibration_stop()

    def calibration_stop(self):
        if getattr(self, "cal_req", None) is None:
            return
        for t in self.cal_timers:
            GLib.source_remove(t)
        self.cal_timers = []
        if self.cal_state == "trial":
            sticks.cancel_trial()
        self.cal_state = "idle"
        self.cal_req.close()
        self.cal_req = self.cal_data = None

    def _cal_keep_alive(self):
        try:
            self.cal_req.keep()
        except OSError:
            pass
        return True

    def _cal_read(self):
        data = self.cal_req.read()
        clock = config.trial_clock()
        if self.cal_state in ("centre", "roll"):
            if self.cal_state == "centre" and self.win.is_active() and data and data.get("phase") == "stopped" \
                    and data.get("moved"):
                self._cal_start("Not yet: a stick moved. ")
                return True
            if not self.win.is_active() or (data and data.get("phase") == "stopped"):
                self._cal_undo("Calibration stopped. You can try again in desktop mode.")
            elif self.cal_state == "centre" and clock >= self.cal_until + ANSWER_SECONDS:
                self._cal_undo("Could not re-center the sticks. Try again.")
            elif self.cal_req.phase == "prepare" and clock >= self.cal_until:
                self._cal_phase("centre")
            elif self.cal_state == "roll" and clock >= self.cal_until:
                self._cal_undo("Calibration stopped. Try again.")
        if data is not None and data.get("phase") == self.cal_req.phase:
            self.cal_data = data
            if self.cal_state == "centre":
                if self.cal_req.phase == "centre" and self._cal_phase("roll"):
                    self.cal_state = "roll"
                    self.cal_until = clock + ANSWER_SECONDS
            elif self.cal_state == "roll":
                # An unchanged answer may still be on disk after the daemon has gone away.
                self.cal_until = data["renewed"] + ANSWER_SECONDS
                self.cal_reach = data.get("reach") or {}
                if len(self.cal_reach) == self.sticks:
                    self._cal_measured()
            elif self.cal_state == "trial":
                for side, xn, yn in sticks.SIDES[:self.sticks]:
                    trace = self.cal_trace[side]
                    if side in self.cal_new and side in self.cal_reach:
                        # Check raw travel: a clipped position always looks perfect beyond the edge.
                        x, y = data["raw"].get(xn, 0), data["raw"].get(yn, 0)
                        reach = self.cal_new[side].at(x, y)
                        trace.add(x / reach, y / reach)
                        if sum(math.hypot(*p) > 1.25 for p in trace.points.values()) >= 3:
                            self._cal_undo("The roll was too short. Try again, pushing all the way to the edge.")
                            break
                    else:
                        trace.add(data["now"].get(xn, 0), data["now"].get(yn, 0))
        elif self.cal_req.silent():
            self.cal_data = None
        if self.cal_state == "trial" and clock >= self.cal_until:
            self._cal_undo()
        # Both sticks at rest cost nothing: redraw only what looks different.
        left = max(0, math.ceil(self.cal_until - clock)) if self.cal_state in ("centre", "trial") else 0
        looks = (self.cal_state, self.cal_data, left)
        if looks != self.cal_drawn:
            self.cal_drawn = looks
            self._cal_show()
            self.cal_view.queue_draw()
        return True

    def _cal_load(self):
        self.cal_saved = {side: s.reach for side, s in sticks.saved().items()}

    # ---- the steps -----------------------------------------------------------------------------
    def _cal_start(self, again=""):
        self.cal_again = again
        self.cal_state = "centre"
        self.cal_until = config.trial_clock() + HANDS_OFF_SECONDS
        self.cal_reach = {}
        self.cal_req.id = str(time.monotonic_ns())    # never take a previous re-centre for this one
        self._cal_phase("prepare")
        self._cal_show()

    def _cal_phase(self, phase):
        try:
            self.cal_req.set_phase(phase)
            return True
        except OSError:
            self._cal_undo("Could not start calibration. Try again.")
            return False

    def _cal_measured(self):
        """Every direction of the sticks in cal_reach is measured: try it."""
        self.cal_new = {**sticks.saved(), **{side: sticks.Shape(r) for side, r in self.cal_reach.items()}}
        self._cal_trial()

    def _cal_reset(self):
        self.cal_new = {}
        self.cal_reach = dict(self.cal_saved)
        self._cal_trial()

    def _cal_trial(self):
        self.cal_trace = {side: Trace() for side, _, _ in sticks.SIDES}
        try:
            self.cal_until = start_trial(self.cal_new)
            self.cal_req.set_phase("show")
        except OSError as e:
            self._cal_undo()
            self._error("Could not try the calibration", str(e))
            return
        self.cal_state = "trial"
        self._cal_show()

    def _cal_keep(self):
        if config.trial_clock() < self.cal_until:
            try:
                save(self.cal_new)
            except OSError as e:
                self._error("Could not save the calibration", str(e))
        self._cal_undo()

    def _cal_undo(self, message=""):
        sticks.cancel_trial()
        self.cal_message = message
        self.cal_state = "idle"
        self._cal_load()
        try:
            self.cal_req.set_phase("show")
        except OSError:
            pass
        self._cal_show()
        self.cal_view.queue_draw()

    # ---- what it says --------------------------------------------------------------------------
    def _cal_show(self):
        two = self.sticks >= 2
        which, it = ("the sticks", "them") if two else ("the stick", "it")
        left = max(0, math.ceil(self.cal_until - config.trial_clock()))
        d = self.cal_data or {}
        done = d.get("calibrated") or []
        old_driver = bool(d) and not d.get("wide")
        note = ""
        if self.cal_state == "centre":
            text = f"<b>{self.cal_again}Let go of {which}</b>   " + (str(left) if left else "Re-centering…")
            note = "Wait for Roll before you push."
        elif self.cal_state == "roll":
            text = f"<b>Roll {'each stick' if two else 'the stick'} slowly around its edge until the ring is full</b>"
            note = "At least twice around, all the way out. Hold Select for 1 s to cancel."
        elif self.cal_state == "trial":
            what = "Keep this calibration?" if self.cal_new else "Go back to uncalibrated sticks?"
            text = f"<b>{what}</b>   Undone in {left} s unless you choose Keep."
            note = f"Roll {it} once more to check: the line you draw should follow the " + \
                   ("circle." if self.cal_new else "dashed outline.")
        elif old_driver:
            overrides = f"/usr/lib/modules/{os.uname().release}/updates/handtop-recovery"
            if os.path.isfile(overrides + "/rocknix-singleadc-joypad.ko"):
                text = "<b>The previous stick driver is selected</b>"
                note = "To switch back, put joypad=current in recovery.txt on the boot partition and restart."
            else:
                text = "<b>Restart the handheld first</b>"
                note = "Calibration needs the new stick driver, which starts with the next restart."
        elif not d:
            text = "Waiting for the controls…"
        elif len(done) >= self.sticks:
            text = "<b>Calibrated.</b> The whole push counts, evenly in every direction."
        elif done:
            text = f"<b>The {done[0]} stick is calibrated.</b>"
        else:
            text = "<b>Not calibrated.</b> A push reaches its full effect well before the edge."
        if self.cal_state == "idle" and not old_driver:
            note = self.cal_message or (("Outline: how it was before. Dot: the stick now. " if done else "") +
                                        "For every profile, and in games and External Controller modes too. "
                                        "Re-center helps when the pointer drifts.")
        if self.cal_text.get_label() != text:
            self.cal_text.set_markup(text)
        if self.cal_note.get_text() != note:
            self.cal_note.set_text(note)
        shown = {"idle": ("start", "recenter", "reset"), "centre": ("cancel",), "roll": ("cancel", "part"),
                 "trial": ("undo", "keep")}[self.cal_state]
        for name, b in self.cal_buttons.items():
            b.set_visible(name in shown and not (name == "part" and len(self.cal_reach) != 1)
                          and not (name == "reset" and not done))
        self.cal_buttons["start"].set_sensitive(bool(d) and not old_driver and self.cfg.app_settings)
        self.cal_buttons["start"].set_label("Calibrate again…" if done else "Calibrate…")

    # ---- the grid ------------------------------------------------------------------------------
    @staticmethod
    def _cal_grid(target, a, fg, sides, R):
        """What never moves: a grid and the circle for each stick, drawn once."""
        surface = target.get_target().create_similar(cairo.CONTENT_COLOR_ALPHA, a.width, a.height)
        cr = cairo.Context(surface)
        for i in range(len(sides)):
            cx, cy = a.width * (i + 0.5) / len(sides), (a.height - 24) / 2
            cr.set_line_width(1)
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.15)
            for k in range(-4, 5):
                cr.move_to(round(cx + k * R / 4) + 0.5, cy - R)
                cr.line_to(round(cx + k * R / 4) + 0.5, cy + R)
                cr.move_to(cx - R, round(cy + k * R / 4) + 0.5)
                cr.line_to(cx + R, round(cy + k * R / 4) + 0.5)
            cr.stroke()
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.55)
            cr.set_line_width(1.5)
            cr.arc(cx, cy, R, 0, math.tau)
            cr.stroke()
        return surface

    def _cal_draw(self, w, cr):
        a = w.get_allocation()
        fg = w.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        lit = self._lit()
        d = self.cal_data or {}
        sides = sticks.SIDES[:self.sticks]
        R = min((a.height - 34) / 2, a.width / len(sides) / 2 - 12) * 0.86
        saved = self.cal_reach if self.cal_state == "trial" else self.cal_saved
        key = (a.width, a.height, tuple(fg), len(sides), w.get_scale_factor())
        if self.cal_back is None or self.cal_back[0] != key:
            self.cal_back = key, self._cal_grid(cr, a, fg, sides, R)
        cr.set_source_surface(self.cal_back[1], 0, 0)
        cr.paint()

        def ink(c, alpha):
            cr.set_source_rgba(c.red, c.green, c.blue, alpha)

        def outline(points, close=True):
            cr.new_path()
            for x, y in points:
                cr.line_to(cx + sx * x * R, cy + sy * y * R)
            if close:
                cr.close_path()
            cr.stroke()

        for i, (side, xn, yn) in enumerate(sides):
            # An inverted axis is drawn the way the stick is pushed.
            sx = -1 if self.values.hardware["invert_" + xn] else 1
            sy = -1 if self.values.hardware["invert_" + yn] else 1
            cx, cy = a.width * (i + 0.5) / len(sides), (a.height - 24) / 2
            old = before(saved[side]) if side in saved else []
            caption = {"left": "Left", "right": "Right"}[side] if len(sides) == 2 else ""
            if self.cal_state in ("centre", "roll"):
                turns = sticks.Recorder.PASSES
                segments = [], [], []
                progress = (d.get("progress") or {}).get(side) or [0] * sticks.BINS
                for b, passed in enumerate(progress):
                    # bins run with the measured axes; an inverted one is mirrored like the rest
                    mid = math.atan2(sy * math.sin(math.tau * b / sticks.BINS), sx * math.cos(math.tau * b / sticks.BINS))
                    level = 2 if passed >= turns else 1 if passed else 0
                    segments[level].append(mid)
                cr.set_line_width(6)
                for (colour, alpha), mids in zip(((fg, 0.18), (lit, 0.45), (lit, 1)), segments):
                    cr.new_path()
                    for mid in mids:
                        cr.new_sub_path()
                        cr.arc(cx, cy, R + 7, mid - math.pi / sticks.BINS * 0.8, mid + math.pi / sticks.BINS * 0.8)
                    ink(colour, alpha)
                    cr.stroke()
                caption += f"{': ' if caption else ''}{sum(progress) * 100 // (turns * sticks.BINS)} %"
            else:
                if old:
                    ink(fg, 0.7)
                    cr.set_line_width(1.5)
                    cr.set_dash([4, 3])
                    outline(old)
                    cr.set_dash([])
                trace = self.cal_trace.get(side) if self.cal_state == "trial" else None
                if trace and trace.points:
                    ink(lit, 0.9)
                    cr.set_line_width(2)
                    outline(trace.outline(), trace.full())
                if old and side in saved:
                    now = f"now {sticks.unevenness(trace.outline()):.0f} %" if trace and trace.full() else ""
                    was = f"{sticks.unevenness(old):.0f} % off round before"
                    caption += (": " if caption else "") + was + (", " + now if now else "")
            if d:
                raw = d.get("raw") or {}
                # While rolling, the measured position: its scale is the widest the driver reports.
                x, y = (raw.get(xn, 0) / sticks.WIDE, raw.get(yn, 0) / sticks.WIDE) \
                    if self.cal_state in ("centre", "roll") else (d["now"].get(xn, 0), d["now"].get(yn, 0))
                ink(lit, 1)
                cr.set_line_width(1.5)
                cr.move_to(cx, cy)
                cr.line_to(cx + sx * x * R, cy + sy * y * R)
                cr.stroke()
                cr.arc(cx + sx * x * R, cy + sy * y * R, 4, 0, math.tau)
                cr.fill()
            cr.set_font_size(11)
            ink(fg, 0.85)
            cr.move_to(cx - cr.text_extents(caption).width / 2, a.height - 4)
            cr.show_text(caption)
        return False

