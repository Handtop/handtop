"""The Controls app's Advanced page: everything else the input daemon can do, in sections picked
on the left.

  More buttons   the D-pad directions, Volume + / -, a tap of F and a tap of Power (desktop mode
                 only), each with a warning first; holding Power to shut down stays fixed
  Combinations   first + second button -> an action (combos_macros.py)
  Macros         lists of steps, built here or recorded (combos_macros.py)
  Pointer        D-pad pointer speed, the acceleration curve in detail, speed on a monitor, and a
                 test area with targets
  Sticks         the sticks live (dead zones drawn), what each does (pointer, scroll, keys, an action
                 for each direction), its dead zone, Swap sticks, invert each axis, Re-center sticks;
                 with one stick (the left one): that stick, no swap (it scrolls while the scroll
                 button, Y, is held)
  Scrolling      the scroll curve; the scroll test page
  Timing         hold Start to leave gamepad mode, Power hold / tap times, Volume repeat
  Profiles       use, new, duplicate, rename, delete, export, import; Apps… links apps to a profile
                 (auto-switch per app, links.py)
  Reset          this profile, or everything
  This handheld  Calibration (calibration.py) and, on models that have them, Stick lights (sticklights.py)

Mixed into app.App (it uses App's change(), trial(), _register(), _scale() ...)."""
import os
import json

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import actions as A  # noqa: E402
from . import device  # noqa: E402
from . import store  # noqa: E402
from .calibration import CalibrationMixin  # noqa: E402
from .combos_macros import ComboMacroMixin  # noqa: E402
from .links import LinksMixin  # noqa: E402
from .sticklights import StickLightsMixin  # noqa: E402

RUNTIME = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
STICK_WANT = os.path.join(RUNTIME, "rg35xxh-controls-sticks.want")
STICK_FEED = os.path.join(RUNTIME, "rg35xxh-controls-sticks")


def _lab(text, dim=False, markup=False, **kw):
    lab = Gtk.Label(xalign=0, **kw)
    lab.set_line_wrap(True)
    if markup:
        lab.set_markup(text)
    else:
        lab.set_text(text)
    if dim:
        lab.get_style_context().add_class("rg-dim")
    return lab


class AdvancedMixin(ComboMacroMixin, LinksMixin, CalibrationMixin, StickLightsMixin):
    # ---- page --------------------------------------------------------------------------------
    def _advanced_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=6)
        head = Gtk.Box(spacing=8)
        back = Gtk.Button(label="‹ Back")
        back.connect("clicked", lambda *_: self.back())
        head.pack_start(back, False, False, 0)
        head.pack_start(_lab("<b>Advanced</b>", markup=True), False, False, 0)
        self.adv_profile = _lab("", dim=True)            # what these settings belong to
        self.adv_profile.set_line_wrap(False)
        self.adv_profile.set_ellipsize(Pango.EllipsizeMode.END)
        head.pack_start(self.adv_profile, True, True, 0)
        box.pack_start(head, False, False, 0)
        body = Gtk.Box(spacing=6)
        self.adv = Gtk.Stack()
        side = self._sidebar()
        body.pack_start(side, False, False, 0)
        body.pack_start(self.adv, True, True, 0)
        box.pack_start(body, True, True, 0)
        for name, title, make in (("buttons", "More buttons", self._sec_buttons),
                                  ("combos", "Combinations", self._sec_combos), ("macros", "Macros", self._sec_macros),
                                  ("pointer", "Pointer", self._sec_pointer),
                                  ("sticks", "Sticks", self._sec_sticks), ("scroll", "Scrolling", self._sec_scroll),
                                  ("timing", "Timing", self._sec_timing), ("profiles", "Profiles", self._sec_profiles),
                                  ("reset", "Reset", self._sec_reset),
                                  ("calibration", "Calibration", self._sec_calibration),
                                  ("lights", "Stick lights", self._sec_lights)):
            if name in ("sticks", "calibration") and not self.sticks or name == "lights" and not device.stick_lights():
                continue
            sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=6)
            make(inner)
            sw.add(inner)
            self.adv.add_titled(sw, name, title)
            row = Gtk.ListBoxRow()
            row.name = name
            row.add(Gtk.Label(label=title, xalign=0, margin=5, margin_start=10))
            self.adv_list.add(row)
        self.adv.connect("notify::visible-child-name", self._adv_watch)
        self.stack.connect("notify::visible-child-name", self._adv_watch)
        return box

    def _sidebar(self):
        """The sections: the profile's settings (the header names it), then what belongs to the
        handheld, under a heading."""
        self.adv_list = Gtk.ListBox()
        self.adv_list.get_style_context().add_class("sidebar")
        handheld = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        handheld.pack_start(Gtk.Separator(), False, False, 0)
        handheld.pack_start(_lab("This handheld", dim=True, margin_start=10, margin_top=4), False, False, 0)
        handheld.show_all()

        def header(row, before):
            own = ("calibration", "lights")
            first = row.name in own and (before is None or before.name not in own)
            row.set_header(handheld if first else None)
        self.adv_list.set_header_func(header)
        self.adv_list.connect("row-selected", lambda _l, row: row and self.adv.set_visible_child_name(row.name))
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        sw.set_size_request(118, -1)
        sw.add(self.adv_list)
        return sw

    def _adv_watch(self, *_):
        name = self.adv.get_visible_child_name()
        for row in self.adv_list.get_children():
            if row.name == name and not row.is_selected():
                self.adv_list.select_row(row)
        self._sticks_watch()
        self._calibration_watch()
        self._lights_watch()

    def open_advanced(self):
        if not self.cfg.app_settings:
            return
        self.stack.set_visible_child_name("advanced")

    def advanced_refresh(self):
        if not hasattr(self, "more_rows"):
            return
        for button, (lab, btn) in self.more_rows.items():
            lock = self.is_locked("desktop", button)
            lab.set_text(A.describe(self.values.bindings[button], self.app_names)
                         + ("  (boot partition file)" if lock else ""))
            self.lock_mark(btn, "desktop", button)

        for role_key, own in getattr(self, "own_actions", {}).items():
            own.set_visible(self.values.settings[role_key] == "actions")
        if hasattr(self, "swap_btn"):
            self.lock_mark(self.swap_btn, *(A.swap_lock(self.locked) or ("settings", "stick_left")))
        if hasattr(self, "stick_view"):
            self.stick_view.queue_draw()                     # the roles are part of it
        self.adv_profile.set_text("Profile: " + (self.profile_combo.get_active_text() or "Default"))
        self._fill_profile_list()
        self.combos_refresh()
        self.macros_refresh()

    def _grid(self, inner):
        g = Gtk.Grid(column_spacing=10, row_spacing=8)
        inner.pack_start(g, False, False, 0)
        return g

    def _rows(self, inner, rows, note=None):
        """rows: (section, key, label, (widget, get, put)); registered like the Pointer & more tab."""
        g = self._grid(inner)
        for i, (sec, key, text, made) in enumerate(rows):
            widget, get, put = made
            self.ctl_names[(sec, key)] = text
            widget.set_hexpand(True)
            g.attach(_lab(text), 0, i, 1, 1)
            g.attach(getattr(widget, "rg_box", widget), 1, i, 1, 1)
            self._register(widget, sec, key, get, put)
        if note:
            inner.pack_start(_lab(note, dim=True), False, False, 0)
        return g

    # ---- More buttons ------------------------------------------------------------------------
    def _sec_buttons(self, inner):
        inner.pack_start(_lab("These normally do one fixed job. Change them only if you have a reason: "
                              "each change asks first and then runs 15 s on trial. Desktop mode only; "
                              "holding Power to shut down can't be changed.", dim=True), False, False, 0)
        g = self._grid(inner)
        self.more_rows = {}
        for i, (button, name) in enumerate(A.MORE_BUTTONS):
            self._action_row(g, i, button, name)

    def _action_row(self, g, i, button, name):
        """What button does, and Change… (kept up to date by advanced_refresh())."""
        g.attach(_lab(name), 0, i, 1, 1)
        cur = _lab("", hexpand=True)
        g.attach(cur, 1, i, 1, 1)
        b = Gtk.Button(label="Change…")
        b.connect("clicked", lambda *_: self.open_action(button, origin="advanced"))
        g.attach(b, 2, i, 1, 1)
        self.more_rows[button] = (cur, b)

    def _confirm_more(self, button, warning):
        d = Gtk.MessageDialog(transient_for=self.win, modal=True, message_type=Gtk.MessageType.WARNING,
                              buttons=Gtk.ButtonsType.NONE, text=f"Change {A.button_name(button)}?")
        d.format_secondary_text(warning + "\n\nThe change runs 15 s on trial, then asks to keep it.")
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Change", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.CANCEL)
        r = d.run()
        d.destroy()
        return r == Gtk.ResponseType.OK

    def _lit(self):
        """The theme's highlight for controls (status.lit: the pressed-button colour on the handheld
        drawing), as a Gdk.RGBA-like object: visible on every theme, High contrast included."""
        c = self.hh.pal["LIT"]
        return Gdk.RGBA(c[0], c[1], c[2], c[3] if len(c) == 4 else 1.0)

    # ---- Pointer -----------------------------------------------------------------------------
    def _sec_pointer(self, inner):
        rows = [("settings", "dpad_speed_ratio", "D-pad speed", self._scale(5, 200, 5, 0, "%", 100))]
        note = "D-pad speed is a share of the pointer speed set in Pointer & more. "
        if self.sticks:
            rows.append(("settings", "pointer_curve", "Acceleration", self._scale(0.5, 5, 0.1, 1)))
            note = ("D-pad speed is a share of the stick's top speed. Acceleration: 1 = even, higher = finer near "
                    "the centre (Off / Normal / Precise are 1 / 2 / 3). ")
        rows.append(("settings", "display_speed_scale", "On a monitor", self._scale(0, 200, 5, 0, "%", 100)))
        self._rows(inner, rows, note + "On a monitor: 100 % moves as far across a big screen as across the "
                   "handheld's, 0 % keeps the handheld's speed.")
        inner.pack_start(_lab("<b>Test area</b>: click the dots", markup=True), False, False, 0)
        self.targets = Gtk.DrawingArea()
        self.targets.set_size_request(-1, 150)
        self.targets.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.hits = set()
        dots = [(0.08, 0.2), (0.3, 0.75), (0.5, 0.15), (0.7, 0.6), (0.92, 0.25), (0.15, 0.85), (0.85, 0.9),
                (0.5, 0.5), (0.62, 0.32), (0.38, 0.4)]

        def draw(w, cr):
            a = w.get_allocation()
            fg = w.get_style_context().get_color(Gtk.StateFlags.NORMAL)
            acc = self._lit()
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.06)
            cr.rectangle(0, 0, a.width, a.height)
            cr.fill()
            for i, (fx, fy) in enumerate(dots):
                r = 6 if i % 3 else 4                          # some small, some smaller
                c = acc if i in self.hits else fg
                cr.set_source_rgba(c.red, c.green, c.blue, 0.9 if i in self.hits else 0.6)
                cr.arc(fx * a.width, fy * a.height, r, 0, 6.2832)
                cr.fill()
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.7)
            cr.move_to(8, a.height - 8)
            cr.set_font_size(11)
            cr.show_text(f"{len(self.hits)} of {len(dots)}" + ("   all hit: click to start again" if
                                                                   len(self.hits) == len(dots) else ""))
            return False

        def click(w, ev):
            a = w.get_allocation()
            if len(self.hits) == len(dots):
                self.hits.clear()
            for i, (fx, fy) in enumerate(dots):
                if (ev.x - fx * a.width) ** 2 + (ev.y - fy * a.height) ** 2 <= 9 ** 2:
                    self.hits.add(i)
            w.queue_draw()
            return True
        self.targets.connect("draw", draw)
        self.targets.connect("button-press-event", click)
        inner.pack_start(self.targets, False, False, 0)

    # ---- Sticks ------------------------------------------------------------------------------
    def _sec_sticks(self, inner):
        self.stick_view = Gtk.DrawingArea()
        self.stick_view.set_size_request(-1, 170)
        self.stick_view.connect("draw", self._draw_sticks)
        self.stick_data = None
        inner.pack_start(self.stick_view, False, False, 0)
        two = self.sticks >= 2
        self.dz_get, self.own_actions = {}, {}
        size = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for role_key, dz_key, prefix, name in (("stick_left", "deadzone", "ls_", "Left stick" if two else "Stick"),
                                               ("stick_right", "deadzone_right", "rs_", "Right stick"))[:self.sticks]:
            # One box per stick: its job, right below it the actions of "Own actions", its dead zone.
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.get_style_context().add_class("rg-card")
            inner.pack_start(card, False, False, 0)
            card.pack_start(_lab(f"<b>{name}</b>", markup=True), False, False, 0)
            job = self._rows(card, [("settings", role_key, "Job", self._list(A.ROLES))])
            own = self._grid(card)
            own.get_style_context().add_class("rg-sub")
            for row, d in enumerate(("up", "down", "left", "right")):
                self._action_row(own, row, prefix + d, f"Push {d}")
            own.show_all()
            own.set_no_show_all(True)                         # shown by advanced_refresh()
            self.own_actions[role_key] = own
            dz = self._scale(0, 60, 1, 0, "%", 100)
            self.dz_get[role_key] = dz[1]
            dz[0].connect("value-changed", lambda *_: self.stick_view.queue_draw())   # the ring follows the slider
            zone = self._rows(card, [("settings", dz_key, "Dead zone", dz)])
            for g in (job, zone):
                size.add_widget(g.get_child_at(0, 0))
            self.ctl_names[("settings", role_key)] = f"{name}: job"
            self.ctl_names[("settings", dz_key)] = f"{name}: dead zone"
        if two:
            self.swap_btn = Gtk.Button(label="Swap sticks", halign=Gtk.Align.START)
            self.swap_btn.connect("clicked", lambda *_: self._swap_sticks())
            inner.pack_start(self.swap_btn, False, False, 0)
        g = self._grid(inner)
        g.attach(_lab("Invert"), 0, 0, 1, 1)
        axes = ((("invert_lx", "Left X"), ("invert_ly", "Left Y"), ("invert_rx", "Right X"), ("invert_ry", "Right Y"))
                if two else (("invert_lx", "X"), ("invert_ly", "Y")))
        for i, (k, text) in enumerate(axes):
            cb = Gtk.CheckButton(label=text)
            g.attach(cb, 1 + i, 0, 1, 1)
            self.ctl.setdefault(("hardware", k), []).append((cb, cb.get_active, cb.set_active))
            self.ctl_names[("hardware", k)] = "Invert " + (text if two else "stick " + text)

            cb.connect("toggled", lambda b, key=k: None if self._filling_settings else
                       self._user("hardware", key, b.get_active(), b))
        cal = Gtk.Button(label="Calibration ›", halign=Gtk.Align.START)
        cal.connect("clicked", lambda *_: self.adv.set_visible_child_name("calibration"))
        inner.pack_start(cal, False, False, 0)
        shows = "The circles show each stick" if two else "The circle shows the stick"
        inner.pack_start(_lab(f"{shows} live. Inside the hatched dead zone it does nothing (the dot turns grey); "
                              "the zone follows the slider as you drag. What a stick does is for desktop mode: "
                              "games get plain sticks. Changes here run 15 s on trial.", dim=True), False, False, 0)

    def _swap_sticks(self):
        if self.busy:
            return
        # The boot file may have changed since this page opened.
        _, cfg = store.effective()
        if not cfg.app_settings or A.swap_lock(self.locked | cfg.locked):
            self.refresh()
            return
        new = A.swap_sticks(self.values)
        if list(new.items()) != list(self.values.items()):
            self.trial(new)

    def _sticks_watch(self):
        """While the Sticks section is on screen, ask the input daemon for the stick feed (it stops
        by itself 2 s after the last request) and redraw from it."""
        on = (self.stack.get_visible_child_name() == "advanced"
              and self.adv.get_visible_child_name() == "sticks")
        if on and not getattr(self, "stick_timer", None):
            self._stick_tick_want()
            self.stick_timer = (GLib.timeout_add(1000, self._stick_tick_want),
                                GLib.timeout_add(50, self._stick_tick_read))
        elif not on and getattr(self, "stick_timer", None):
            for t in self.stick_timer:
                GLib.source_remove(t)
            self.stick_timer = None

    def _stick_tick_want(self):
        try:
            with open(STICK_WANT, "w"):
                pass
        except OSError:
            pass
        return True

    def _stick_tick_read(self):
        try:
            with open(STICK_FEED) as f:
                data = json.loads(f.readline() or "null")
        except (OSError, ValueError):
            data = None
        if data != self.stick_data:
            self.stick_data = data
            self.stick_view.queue_draw()
        return True

    def _draw_sticks(self, w, cr):
        a = w.get_allocation()
        fg = w.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        acc = self._lit()
        d = self.stick_data
        R = min(a.height / 2 - 14, a.width / 4 - 14)
        sides = (("stick_left", "lx", "ly"), ("stick_right", "rx", "ry"))[:self.sticks]
        for i, (role_key, kx, ky) in enumerate(sides):
            dz = self.dz_get[role_key]()         # the slider's value, also while dragging it
            side = dict(A.ROLES)[self.values.settings[role_key]]
            if len(sides) == 2:
                side = ("Left: " if i == 0 else "Right: ") + side
            cx = a.width * (0.25 + 0.5 * i) if len(sides) == 2 else a.width / 2
            cy = a.height / 2 - 4
            cr.new_path()                          # (text leaves a current point behind)
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.5)
            cr.set_line_width(1.5)
            cr.arc(cx, cy, R, 0, 6.2832)
            cr.stroke()
            # dead zone: a hatched disc with a dashed edge; inside it the stick does nothing
            cr.save()
            cr.arc(cx, cy, R * dz, 0, 6.2832)
            cr.clip()
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.12)
            cr.paint()
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.35)
            cr.set_line_width(1)
            for k in range(-int(R), int(R) + 1, 6):
                cr.move_to(cx + k - R, cy + R)
                cr.line_to(cx + k + R, cy - R)
            cr.stroke()
            cr.restore()
            cr.set_source_rgba(acc.red, acc.green, acc.blue, 0.9)
            cr.set_line_width(2)
            cr.set_dash([4, 3])
            cr.arc(cx, cy, max(R * dz, 1), 0, 6.2832)
            cr.stroke()
            cr.set_dash([])
            cr.set_font_size(11)
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.8)
            cr.move_to(cx - cr.text_extents(side).width / 2, a.height - 2)
            cr.show_text(side)
            if d:
                x, y = d.get(kx, 0.0), d.get(ky, 0.0)
                inside = (x * x + y * y) ** 0.5 <= dz
                c, al = (fg, 0.45) if inside else (acc, 1)     # dim while the stick is ignored
                cr.set_source_rgba(c.red, c.green, c.blue, al)
                cr.set_line_width(1.5)
                cr.move_to(cx, cy)
                cr.line_to(cx + x * R, cy + y * R)
                cr.stroke()
                cr.arc(cx + x * R, cy + y * R, 4, 0, 6.2832)
                cr.fill()
            cr.set_source_rgba(acc.red, acc.green, acc.blue, 1)    # the dead zone's size, next to it
            cr.move_to(cx + R * dz + 6, cy - R * dz - 2)
            cr.show_text(f"{dz:.0%}")
        if not d:
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.8)
            cr.move_to(8, 14)
            cr.show_text("Waiting for the controls…")
        return False

    # ---- Scrolling ---------------------------------------------------------------------------
    def _sec_scroll(self, inner):
        if self.sticks:                          # the curve of stick scrolling (one stick: Y + stick)
            self._rows(inner, [("settings", "scroll_log_k", "Scroll curve", self._scale(0, 30, 1, 0))],
                       "Higher: a small push already scrolls quickly. 0: even all the way.")
        t = Gtk.Button(label="Try scrolling…", halign=Gtk.Align.START)
        t.connect("clicked", lambda *_: self.open_scroll_test("advanced"))
        inner.pack_start(t, False, False, 0)

    # ---- Timing ------------------------------------------------------------------------------
    def _sec_timing(self, inner):
        self._rows(inner, [
            ("settings", "start_hold_seconds", "Leave gamepad mode", self._scale(0.2, 5, 0.1, 1, "s")),
            ("settings", "power_hold_seconds", "Power: hold to shut down", self._scale(1, 10, 0.5, 1, "s")),
            ("settings", "power_tap_max_seconds", "Power: longest tap", self._scale(0.2, 3, 0.1, 1, "s")),
            ("settings", "vol_repeat_delay", "Volume: repeat after", self._scale(0.1, 2, 0.05, 2, "s")),
            ("settings", "vol_repeat_interval", "Volume: repeat every", self._scale(0.03, 1, 0.01, 2, "s")),
        ], "Leave gamepad mode: how long to hold Start. Power: a press up to the longest tap opens the menu; "
           "between that and the hold time nothing happens; holding to the hold time shuts down.")

    # ---- Profiles ----------------------------------------------------------------------------
    def _sec_profiles(self, inner):
        self.profile_list = Gtk.ListBox()
        self.profile_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        frame = Gtk.Frame()
        frame.add(self.profile_list)
        inner.pack_start(frame, False, False, 0)
        row = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, homogeneous=True)
        for text, fn in (("Use", self._p_use), ("Apps…", self._p_apps), ("New", self._p_new),
                         ("Duplicate", self._p_dup), ("Rename", self._p_rename), ("Delete", self._p_delete),
                         ("Export…", self._p_export), ("Import…", self._p_import)):
            b = Gtk.Button(label=text)
            b.connect("clicked", lambda _b, f=fn: f())
            row.add(b)
        inner.pack_start(row, False, False, 0)
        self.profile_note = _lab("", dim=True)
        inner.pack_start(self.profile_note, False, False, 0)

    def _fill_profile_list(self):
        if not hasattr(self, "profile_list"):
            return
        sel = self._p_selected() or store.active()
        for r in self.profile_list.get_children():
            self.profile_list.remove(r)
        counts = {}
        for p in store.links().values():
            counts[p] = counts.get(p, 0) + 1
        for n in store.profiles():
            r = Gtk.ListBoxRow()
            r.name = n
            apps = counts.get(n, 0)
            r.add(_lab(("Default" if n == "default" else n) + ("   (in use)" if n == store.active() else "")
                       + (f"   · {apps} app{'s' if apps != 1 else ''}" if apps else ""), margin=6))
            self.profile_list.add(r)
            if n == sel:
                self.profile_list.select_row(r)
        self.profile_list.show_all()

    def _p_selected(self):
        r = self.profile_list.get_selected_row() if hasattr(self, "profile_list") else None
        return r.name if r else None

    def _ask_name(self, title, initial):
        d = Gtk.Dialog(title=title, transient_for=self.win, modal=True)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "OK", Gtk.ResponseType.OK)
        e = Gtk.Entry(text=initial, activates_default=True)
        d.set_default_response(Gtk.ResponseType.OK)
        d.get_content_area().pack_start(_lab("Name (letters, digits, space . _ -). X opens the keyboard."),
                                        False, False, 6)
        d.get_content_area().pack_start(e, False, False, 6)
        d.show_all()
        r = d.run()
        name = e.get_text().strip()
        d.destroy()
        return name if r == Gtk.ResponseType.OK and name else None

    def _note(self, text):
        self.profile_note.set_text(text)

    def _p_use(self):
        name = self._p_selected()
        if name and name != store.active():
            self.profile_combo.set_active_id(name)        # same path as the picker: trial first

    def _p_apps(self):
        self.open_links(self._p_selected() or store.active())

    def _p_new(self):
        name = self._ask_name("New profile", store.free_name("Profile"))
        if name:
            self._note(f"Created {name}." if store.new_profile(name) else f"Can't use the name {name!r}.")
            self.refresh()

    def _p_dup(self):
        src = self._p_selected() or store.active()
        name = self._ask_name("Duplicate profile", store.free_name(src))
        if name:
            self._note(f"Copied to {name}." if store.new_profile(name, copy_from=src) else f"Can't use the name {name!r}.")
            self.refresh()

    def _p_rename(self):
        old = self._p_selected()
        if not old or old == "default":
            self._note("Default can't be renamed.")
            return
        name = self._ask_name("Rename profile", old)
        if name and name != old:
            self._note(f"Renamed to {name}." if store.rename_profile(old, name) else f"Can't use the name {name!r}.")
            self.refresh()

    def _p_delete(self):
        name = self._p_selected()
        if not name or name == "default":
            self._note("Default can't be deleted.")
            return
        if name == store.active():
            self._note("Use another profile first.")      # deleting the one in use would switch controls untried
            return
        store.delete_profile(name)
        self._note(f"Deleted {name}.")
        self.refresh()

    def _chooser(self, title, action, name=None):
        d = Gtk.FileChooserDialog(title=title, transient_for=self.win, action=action)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL,
                      "Save" if action == Gtk.FileChooserAction.SAVE else "Open", Gtk.ResponseType.OK)
        d.set_current_folder(os.path.expanduser("~"))
        if name:
            d.set_current_name(name)
            d.set_do_overwrite_confirmation(True)
        r = d.run()
        path = d.get_filename() if r == Gtk.ResponseType.OK else None
        d.destroy()
        return path

    def _p_export(self):
        name = self._p_selected() or store.active()
        path = self._chooser("Export profile", Gtk.FileChooserAction.SAVE, f"controls-{name}{store.EXPORT_SUFFIX}")
        if path:
            try:
                store.export_profile(name, path)
                self._note(f"Saved {os.path.basename(path)}.")
            except OSError as e:
                self._note(f"Could not save: {e.strerror}.")

    def _p_import(self):
        path = self._chooser("Import profile", Gtk.FileChooserAction.OPEN)
        if not path:
            return
        base = os.path.splitext(os.path.basename(path))[0]
        name = store.free_name(base[len("controls-"):] if base.startswith("controls-") else base)
        try:
            n = store.import_profile(path, name)
            self._note(f"Imported as {name} ({n} settings). Choose Use to try it.")
        except (OSError, ValueError) as e:
            self._note(f"Could not import: {e}.")
        self.refresh()

    # ---- Reset -------------------------------------------------------------------------------
    def _sec_reset(self, inner):
        text = "Back to Handtop's defaults. Both run 15 s on trial first."
        if self.sticks:
            text += " The calibration of the sticks stays: it belongs to this handheld and has its own reset."
        if device.stick_lights():
            text += " So do the stick lights." if self.sticks else " The stick lights stay."
        inner.pack_start(_lab(text, dim=True), False, False, 0)
        b1 = Gtk.Button(label="Reset this profile", halign=Gtk.Align.START)
        b1.connect("clicked", lambda *_: self.trial(store.system_values()))
        inner.pack_start(b1, False, False, 0)
        b2 = Gtk.Button(label="Reset everything (delete the other profiles)", halign=Gtk.Align.START)
        b2.connect("clicked", lambda *_: self._reset_all())
        inner.pack_start(b2, False, False, 0)

    def _reset_all(self):
        d = Gtk.MessageDialog(transient_for=self.win, modal=True, message_type=Gtk.MessageType.WARNING,
                              buttons=Gtk.ButtonsType.NONE, text="Delete every other profile?")
        d.format_secondary_text("Default goes back to Handtop's settings (on trial first); "
                                "the other profiles are deleted once you keep it.")
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Reset everything", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.CANCEL)
        r = d.run()
        d.destroy()
        if r != Gtk.ResponseType.OK:
            return
        self.trial(store.system_values(), profile="default", save=True, on_keep=self._delete_others)

    def _delete_others(self):
        for n in store.profiles():
            if n != "default":
                store.delete_profile(n)
