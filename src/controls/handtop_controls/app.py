"""The Controls app's window (rg35xxh-controls). Everything is reachable with the pointer (stick /
D-pad) and A; Escape (L1) goes back from a sub-page.

  Buttons          the handheld drawn with the status screen's pixel art (art.py) at 2x;
                   editable buttons breathe and the one under the pointer is drawn as pressed;
                   click it to pick what it does (a list; a key; a key combination; an app);
                   Test lights what is pressed on the same drawing (buttontest.py)
  Pointer & more   pointer speed, acceleration, scroll speed, natural scrolling, gamepad layout,
                   vibration (buzzes as you set it), Re-center sticks and the lid choice where present

Every change is written to the active profile (store.py) and the input daemon applies it within
0.1 s. Changes to buttons or to how the pointer moves first run as a trial: "Keep these controls?"
with a 15 s countdown, undone unless kept (by the daemon itself if this app is gone). A change that
leaves no left click or no pointer movement gets a warning before that. Keys set in the boot
partition's rg35xxh-input.conf are locked here; with its use_app_settings = no nothing is editable.
"""
import subprocess

import cairo
import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import actions as A  # noqa: E402
from . import art  # noqa: E402
from . import buttontest  # noqa: E402
from . import device  # noqa: E402
from . import scrolltest  # noqa: E402
from .advanced import AdvancedMixin  # noqa: E402
from .buttons import ButtonDrawing, ButtonHighlight, Handheld  # noqa: E402
from . import store  # noqa: E402

K = art.SCALE
BUTTONS_HINT = "D-pad, Volume, F, Power: Advanced"
ACCEL = [(1.0, "Off"), (2.0, "Normal"), (3.0, "Precise")]
CSS = b"""
.rg-banner { border: 1px solid alpha(@theme_fg_color, 0.6); border-radius: 4px; padding: 6px 8px; }
.rg-flash { background-color: alpha(@theme_selected_bg_color, 0.6); }
.rg-dim { opacity: 0.75; }
.rg-mapping { border: 1px solid alpha(@theme_fg_color, 0.35); border-radius: 4px; padding: 4px 8px; }
.rg-card { border: 1px solid alpha(@theme_fg_color, 0.35); border-radius: 4px; padding: 6px 8px; }
.rg-swatch { padding: 0; min-width: 0; min-height: 0; border: none; }
.rg-sub { border-left: 3px solid alpha(@theme_fg_color, 0.35); margin-left: 10px; padding-left: 10px; }
"""


def _label(text="", markup=None, dim=False, **kw):
    lab = Gtk.Label(xalign=0, **kw)
    if markup:
        lab.set_markup(markup)
    else:
        lab.set_text(text)
    if dim:
        lab.get_style_context().add_class("rg-dim")
    lab.set_line_wrap(True)
    lab.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return lab


class App(AdvancedMixin):
    def __init__(self):
        self.loop = GLib.MainLoop()
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        model_id, self.sticks, self.stick_clicks, self.lid = device.capabilities()
        self.hh = Handheld(art.status_palette() or art.DARK, self.sticks, self.stick_clicks, model_id)
        self.button_drawing = ButtonDrawing(self.hh)
        self.sel = "a"
        self.app_names = dict(A.apps())
        self.busy = False                  # a trial dialog is open
        self.testing = None                # the button test's request (buttontest.py)
        self.test_timers = ()
        self.timers = {}
        self.action_from = self.scroll_from = "main"   # where Back goes from those pages
        self.pending, self.last_run = {}, {}       # _throttle
        self._filling_settings = False
        self.win = Gtk.Window(title="Controls")
        self.win.set_default_size(*device.initial_size())
        self.win.connect("destroy", lambda *a: (self.test_stop(), self.calibration_stop(), self.lights_stop(),
                                                 self.loop.quit()))
        self.win.connect("key-press-event", self._key)
        self.lock_widgets = {}             # greyed by the boot file: widget -> (section, key)
        self.flash_ids = []
        self.banner_hide = None
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.pack_start(self._banner(), False, False, 0)
        self.stack = Gtk.Stack()
        outer.pack_start(self.stack, True, True, 0)
        self.win.add(outer)
        # A click on something greyed out (locked by the boot file, or everything in rescue mode)
        # never reaches it; this sees it first and flashes the banner that says why.
        self.press = Gtk.GestureMultiPress(widget=self.win)
        self.press.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.press.connect("pressed", self._press_check)
        self.stack.add_named(self._main_page(), "main")
        self.stack.add_named(self._action_page(), "action")
        self.stack.add_named(self._keys_page(), "keys")
        self.stack.add_named(self._apps_page(), "apps")
        self.stack.add_named(self._scroll_test_page(), "scrolltest")
        self.stack.add_named(self._advanced_page(), "advanced")
        self.stack.add_named(self._macro_page(), "macro")
        self.stack.add_named(self._macro_pick_page(), "macropick")
        self.stack.add_named(self._links_page(), "links")
        self.stack.add_named(self._link_pick_page(), "linkpick")
        self.refresh()

    def run(self):
        self.win.show_all()
        self.stack.set_visible_child_name("main")
        self.loop.run()

    # ---- state -----------------------------------------------------------------------------------
    def refresh(self):
        """Read the profile layers again and show them."""
        self.values, self.cfg = store.effective()
        self.locked = self.cfg.locked
        off = not self.cfg.app_settings
        if self.banner_hide:
            GLib.source_remove(self.banner_hide)
            self.banner_hide = None
        self.rescue.set_visible(off)
        self.rescue_text.set_text("Controls are in rescue mode: the boot partition's rg35xxh-input.conf "
                                  "says use_app_settings = no, so nothing set here is used. Put the # back "
                                  "in front of that line to use this app again.")
        self.tabs.set_sensitive(not off)
        self.shield.set_above_child(off)
        self.hh.set_editable(not off, self.locked)
        self._set_hover(self.hh.hover)
        self._fill_profiles()
        self._fill_settings()
        self.highlight.sync()
        self._show_mapping()
        self.advanced_refresh()

    def is_locked(self, sec, key):
        return f"{sec}.{key}" in self.locked

    def lock_mark(self, widget, sec, key):
        """Grey widget out if the boot file locks sec.key; a click on it then flashes the banner."""
        locked = self.is_locked(sec, key)
        widget.set_sensitive(not locked)
        if locked:
            self.lock_widgets[widget] = (sec, key)
        else:
            self.lock_widgets.pop(widget, None)

    # ---- the banner: rescue mode (always shown), or why a setting is locked (on a click) ----------
    def _banner(self):
        self.rescue = Gtk.Box(no_show_all=True, margin=6, margin_bottom=0)
        self.rescue.get_style_context().add_class("rg-banner")
        self.rescue_text = _label()
        self.rescue_text.show()
        self.rescue.pack_start(self.rescue_text, True, True, 0)
        return self.rescue

    def _inside(self, widget, x, y):
        r = widget.translate_coordinates(self.win, 0, 0)
        if not r or not widget.is_drawable():
            return False
        wx, wy = r[-2:]
        a = widget.get_allocation()
        return wx <= x < wx + a.width and wy <= y < wy + a.height

    def _press_check(self, _gesture, _n, x, y):
        if not self.cfg.app_settings:
            return                                   # rescue mode: the shield over the tabs says it
        for w, (sec, key) in list(self.lock_widgets.items()):

            if w.get_toplevel() is not self.win:
                self.lock_widgets.pop(w, None)       # a row that was rebuilt
            elif not w.get_sensitive() and self._inside(w, x, y):
                self.show_lock(sec, key)
                return

    def show_lock(self, sec, key=None):
        """Flash the banner: the rescue text in rescue mode, else why sec.key can't be changed
        (shown for 8 s)."""
        if self.cfg.app_settings and sec:
            what = A.button_name(key) if sec == "desktop" else self.ctl_names.get((sec, key), key)

            self.rescue_text.set_text(
                f"{what} is locked: the boot partition's rg35xxh-input.conf sets it "
                f"({self.cfg.lock_lines.get(f'{sec}.{key}', key)} = …), and that "
                "file wins over this app. Put a # in front of that line to change it here.")
            self.rescue.show()
            if self.banner_hide:
                GLib.source_remove(self.banner_hide)
            self.banner_hide = GLib.timeout_add(8000, self._banner_off)
        for i in self.flash_ids:
            GLib.source_remove(i)
        ctx = self.rescue.get_style_context()
        ctx.remove_class("rg-flash")
        self.flash_ids = []

        def toggle(on):
            (ctx.add_class if on else ctx.remove_class)("rg-flash")
            return False
        for n in range(6):                           # three blinks
            self.flash_ids.append(GLib.timeout_add(130 * n, toggle, n % 2 == 0))

    def _shield_mapped(self, _w):
        # Showing the shield's input window raises it, and the notebook shows its own tab window
        # without raising it: each time the main page comes back (after Change…, Advanced …) the
        # shield ended up above the tab row and swallowed every tab click. Lower it again unless it
        # is meant to be on top (rescue mode). Toggling above_child is the public way to restack it.
        if not self.shield.get_above_child():
            self.shield.set_above_child(True)
            self.shield.set_above_child(False)

    def _shield_press(self, *_):
        if not self.cfg.app_settings:
            self.show_lock(None)
            return True
        return False

    def _banner_off(self):

        self.banner_hide = None
        if self.cfg.app_settings:
            self.rescue.hide()
        return False

    def change(self, sec, key, value, preview=False):
        """One setting changed by the user: save it (trial first where needed)."""
        if self.busy or self.values.get(sec, key) == value:
            return
        new = self.values.copy()
        new.set(sec, key, value)
        if store.needs_trial(sec, key):
            self.trial(new)
        else:
            try:
                store.write_profile(store.active(), new)
            except OSError as e:
                self._error("Could not save the change", str(e))
                self.refresh()
                return
            self.values = new
            if preview:

                store.request_vibration_preview()

    def trial(self, new, profile=None, save=False, on_keep=None):
        """Warn if the minimal controls break, then run the change for 15 s with Keep / Undo."""
        probs = store.problems(new)
        if probs and not self._warn(probs):
            self.refresh()
            return
        self.busy = True
        try:
            self._trial_run(new, profile, save, on_keep)
        except OSError as e:               # disk full, folder gone ...: nothing is on trial then
            store.cancel()
            self._error("Could not apply the change", str(e))
        finally:
            self.busy = False
            self.refresh()

    def _error(self, title, text):
        d = Gtk.MessageDialog(transient_for=self.win, modal=True, message_type=Gtk.MessageType.ERROR,
                              buttons=Gtk.ButtonsType.CLOSE, text=title)
        d.format_secondary_text(text)
        d.run()
        d.destroy()

    def _trial_run(self, new, profile, save, on_keep):
        until = store.start_trial(new, name=profile)
        d = Gtk.MessageDialog(transient_for=self.win, modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.NONE, text="Keep these controls?")
        d.add_buttons("Undo", Gtk.ResponseType.CANCEL, "Keep", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.CANCEL)

        state = {"tid": None}

        def tick():
            left = int(round(store.trial_left(until)))
            if left <= 0:
                state["tid"] = None
                d.response(Gtk.ResponseType.CANCEL)
                return False
            d.format_secondary_text(f"They are on now. Undone in {left} s unless you choose Keep.")
            return True
        tick()
        state["tid"] = GLib.timeout_add(250, tick)
        r = d.run()
        if state["tid"]:
            GLib.source_remove(state["tid"])
        d.destroy()
        # Keep counts only before the end time: after it the daemon has already undone the change.
        if r == Gtk.ResponseType.OK and store.trial_left(until) > 0:
            if profile:                    # switching profiles: the profile file holds the values
                if save:                   # ... unless they are new (Reset everything)
                    store.write_profile(profile, new)
                store.set_active(profile)
                store.cancel()
            else:
                store.keep(new)
            if on_keep:
                on_keep()
        else:
            store.cancel()

    def _warn(self, probs):
        d = Gtk.MessageDialog(transient_for=self.win, modal=True, message_type=Gtk.MessageType.WARNING,
                              buttons=Gtk.ButtonsType.NONE, text="This leaves you without basic controls")
        d.format_secondary_text("\n".join(probs) + "\n\nIt is undone after 15 s unless you keep it. "
                                "Rescue: uncomment use_app_settings = no in rg35xxh-input.conf on the boot partition.")
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Try it", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.CANCEL)
        r = d.run()
        d.destroy()
        return r == Gtk.ResponseType.OK

    PARENT = {"keys": "action", "apps": "action", "macropick": "action", "advanced": "main", "macro": "advanced",
              "links": "advanced", "linkpick": "links"}

    def back(self):
        page = self.stack.get_visible_child_name()
        parent = {"action": self.action_from, "scrolltest": self.scroll_from}.get(page) or self.PARENT.get(page, "main")
        self.stack.set_visible_child_name(parent)

    def _key(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape and self.stack.get_visible_child_name() != "main":
            self.back()
            return True
        return False

    # ---- main page -------------------------------------------------------------------------------
    def _main_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=6)
        # Sharing the tab row saves vertical space on the smallest screens.
        head = Gtk.Box(spacing=6, margin_end=4)
        head.pack_start(_label("Profile"), False, False, 0)
        self.profile_combo = Gtk.ComboBoxText()
        self.profile_combo.connect("changed", self._profile_changed)
        head.pack_start(self.profile_combo, False, False, 0)
        adv = Gtk.Button(label="Advanced ›")
        adv.connect("clicked", lambda *_: self.open_advanced())
        head.pack_start(adv, False, False, 0)
        head.show_all()
        self.tabs = Gtk.Notebook()
        self.tabs.append_page(self._buttons_tab(), Gtk.Label(label="Buttons"))
        self.tabs.append_page(self._pointer_tab(), Gtk.Label(label="Pointer & more"))
        self.tabs.set_action_widget(head, Gtk.PackType.END)
        # Rescue mode greys the tabs out, and GTK drops clicks on greyed widgets with their own input
        # window (the picture, the tab row) before anything sees them: this catches them on top.
        self.shield = Gtk.EventBox(visible_window=False)
        self.shield.add(self.tabs)
        self.shield.connect("button-press-event", self._shield_press)
        self.shield.connect_after("map", self._shield_mapped)
        box.pack_start(self.shield, True, True, 0)
        # Scrolls when the banner above makes the window too short for it (normally it fits).
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        sw.add(box)
        return sw


    def _fill_profiles(self):
        self._filling = True
        self.profile_combo.remove_all()
        names = store.profiles()
        for n in names:
            self.profile_combo.append(n, "Default" if n == "default" else n)
        self.profile_combo.set_active_id(store.active() if store.active() in names else "default")
        self._filling = False

    def _profile_changed(self, combo):
        if getattr(self, "_filling", False) or self.busy:
            return
        name = combo.get_active_id()
        if not name or name == store.active():
            return
        self.trial(store.profile_values(name), profile=name)


    # ---- Buttons tab -----------------------------------------------------------------------------
    def _buttons_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=4)
        self.area = Gtk.DrawingArea()
        _, _, width, height = self.hh.controls_bounds()
        self.area.set_size_request(width * K, height * K)
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK
                             | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.area.connect("motion-notify-event", self._hover)
        self.area.connect("leave-notify-event", self._hover)
        self.area.connect("draw", self._draw)
        self.area.connect("button-press-event", self._click)
        self.highlight = ButtonHighlight(self.area, self.win, self.hh, self._queue_highlight,
                                         self.button_drawing.invalidate)
        self.area.connect("style-updated", self._buttons_style_updated)
        self.area.connect("unmap", lambda *_: self.test_stop())
        box.pack_start(self.area, False, False, 0)
        row = Gtk.Box(spacing=8)
        row.get_style_context().add_class("rg-mapping")
        self.map_label = _label()
        self.map_label.set_line_wrap(False)
        self.map_label.set_ellipsize(Pango.EllipsizeMode.END)
        row.pack_start(self.map_label, True, True, 0)
        self.map_hint = _label(BUTTONS_HINT, dim=True)
        row.pack_start(self.map_hint, False, False, 0)
        self.change_btn = Gtk.Button(label="Change…")
        self.change_btn.connect("clicked", lambda *_: self.open_action(self.sel))
        row.pack_start(self.change_btn, False, False, 0)
        self.test_btn = Gtk.Button(label="Test")
        self.test_btn.connect("clicked", lambda *_: self.test_stop() if self.testing else self.test_start())
        row.pack_start(self.test_btn, False, False, 0)
        box.pack_start(row, False, False, 0)
        return box

    def _buttons_style_updated(self, _):
        self.hh.pal = art.status_palette() or art.DARK
        self.highlight.sync()

    def _queue_highlight(self):
        self.button_drawing.queue_animation(self.area.queue_draw_area)

    def _draw(self, w, cr: cairo.Context):
        fg = w.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        amount = self.highlight.frame()
        self.button_drawing.paint(cr, w.get_allocated_width(), w.get_allocated_height(), w.get_scale_factor(),
                                  (fg.red, fg.green, fg.blue, fg.alpha), amount,
                                  animating=self.highlight.timeout is not None)
        return False

    def _at_pointer(self, ev):
        """The button under the pointer, or None."""
        ox, oy = self.button_drawing.origin
        x, y = (ev.x - ox) / K, (ev.y - oy) / K
        return next((n for n, (x0, y0, x1, y1) in self.button_drawing.areas.items()
                     if x0 <= x <= x1 and y0 <= y <= y1), None)

    # ---- the button test -----------------------------------------------------------------------
    # The daemon stops sending what the buttons do and reports them instead; the way out is on the
    # handheld (Start or Select held, or no press for 30 s), or Stop with a connected mouse.
    def test_start(self):
        if self.testing or self.busy:
            return
        try:
            self.testing = buttontest.Request(clock=store.config.trial_clock)
        except OSError as e:
            self._error("Could not start the test", str(e))
            return
        self.highlight.paused = True
        self._set_hover(None)
        self.hh.set_test({})
        self.change_btn.hide()
        self.test_btn.set_label("Cancel")
        self.map_label.set_text("Waiting for the controls…")
        self.map_hint.set_text("")
        self.highlight.sync()
        self.test_timers = (GLib.timeout_add(buttontest.KEEP_MS, self._test_keep),
                            GLib.timeout_add(buttontest.READ_MS, self._test_read))

    def test_stop(self, message=None):
        """Back to the editable drawing; message stays on the line until the pointer moves on it."""
        if not self.testing:
            return
        for t in self.test_timers:
            GLib.source_remove(t)
        self.test_timers = ()
        self.testing.close()
        self.testing = None
        self.hh.set_test(None)
        self.highlight.paused = False
        self.change_btn.show()
        self.test_btn.set_label("Test")
        self.highlight.sync()
        self._show_mapping()
        if message:
            self.map_label.set_text(message)
            self.map_hint.set_text("")

    def _test_keep(self):
        if self.testing.silent():
            return self._test_read()         # check the answer before renewing after a pause
        try:
            self.testing.keep()
        except OSError:
            self.test_stop("The controls aren't answering. Try again.")
            return False
        return True

    def _test_read(self):
        first = not self.testing.answered
        data = self.testing.read()
        if data is None:
            if not first or self.testing.silent():
                self.test_stop("The controls aren't answering. Try again.")
                return False
            return True
        if data.get("ended"):
            self.test_stop("Stopped: no press for 30 s" if data["ended"] == "idle" else None)
            return True
        if first:
            self.test_btn.set_label("Stop")
        self._test_show(data)
        if self.hh.set_test(data):
            self.area.queue_draw()
        return True

    def _test_show(self, data):
        names, hint = buttontest.line(data)
        text = f"<b>{GLib.markup_escape_text(names)}</b>"
        if self.map_label.get_label() != text:
            self.map_label.set_markup(text)
        if self.map_hint.get_text() != hint:
            self.map_hint.set_text(hint)

    def _hover(self, _w, ev):
        if self.testing:
            return False
        name = None if ev.type == Gdk.EventType.LEAVE_NOTIFY else self._at_pointer(ev)
        self._set_hover(name)
        self._show_mapping(name)
        return False

    def _set_hover(self, name):
        if self.hh.set_hover(name) and (window := self.area.get_window()) is not None:
            cursor = Gdk.Cursor.new_from_name(self.area.get_display(), "pointer") if self.hh.hover else None
            window.set_cursor(cursor)
            self.button_drawing.invalidate()
            self.area.queue_draw()

    def _click(self, _w, ev):
        if self.testing:
            return False
        name = self._at_pointer(ev)
        if name is None:
            return False
        self.sel = name
        self._show_mapping()
        self.open_action(name)
        return True

    def _show_mapping(self, button=None):
        """The line under the picture: the button under the pointer, else the last one picked."""
        if self.testing:
            return
        b = button or self.sel
        name = A.button_name(b)
        act = A.describe(self.values.bindings.get(b, "none"), self.app_names)
        lock = "   (set by the boot partition file)" if self.is_locked("desktop", b) else ""
        self.map_label.set_markup(f"<b>{GLib.markup_escape_text(name)}</b>   {GLib.markup_escape_text(act)}"
                                  f"<small>{lock}</small>")
        self.map_hint.set_text(BUTTONS_HINT)
        self.lock_mark(self.change_btn, "desktop", self.sel)

    # ---- action list -----------------------------------------------------------------------------
    def _page(self, title_attr):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        head = Gtk.Box(spacing=8)
        back = Gtk.Button(label="‹ Back")
        back.connect("clicked", lambda *_: self.back())
        head.pack_start(back, False, False, 0)
        title = _label()
        setattr(self, title_attr, title)
        head.pack_start(title, True, True, 0)
        box.pack_start(head, False, False, 0)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        box.pack_start(sw, True, True, 0)
        return box, sw

    def _action_page(self):
        box, sw = self._page("action_title")
        lb = Gtk.ListBox()
        lb.set_activate_on_single_click(True)
        lb.connect("row-activated", self._action_chosen)
        sw.add(lb)
        self.action_list = lb
        return box

    def _fill_actions(self, button):
        """The list for this button: its own extras first (the D-pad's pointer, volume and
        brightness for Vol / F / Power), then the actions that suit the device."""
        for row in self.action_list.get_children():
            self.action_list.remove(row)
        for value, text in A.button_actions(button, self.sticks) + [
            ("@key", "A key…"), ("@combo", "Key combination…"), ("@app", "Open an app…"),
            ("@macro", "Run a macro…"), ("macro_record", "Record macro (start / pause)"),
        ]:
            row = Gtk.ListBoxRow()
            row.value = value
            row.add(_label(text, margin=6))
            self.action_list.add(row)
        self.action_list.show_all()

    def open_action(self, button, origin="main"):
        if self.is_locked("desktop", button) or not self.cfg.app_settings:
            self.show_lock("desktop", button)              # says why (rescue mode: flashes that)
            return
        # The pictured M/function button also edits F (tap) from More buttons.
        warning = A.warning(button, self.sticks)
        if warning and not self._confirm_more(button, warning):
            return

        self.hh.hover = None                   # back on the picture, nothing stays lit
        self.action_from = origin
        self._fill_actions(button)
        if origin != "main":
            self.pic_sel = self.sel                # the picture's button stays picked meanwhile
        self.sel = button
        cur = self.values.bindings.get(button, "none")
        self.action_title.set_markup(f"<b>{GLib.markup_escape_text(A.button_name(button))}</b>   now: "
                                     f"{GLib.markup_escape_text(A.describe(cur, self.app_names))}")
        self.stack.set_visible_child_name("action")

    def _action_chosen(self, _lb, row):
        v = row.value
        if v == "@key":
            self._open_keys(combo=False)
        elif v == "@combo":
            self._open_keys(combo=True)
        elif v == "@macro":
            self._open_macro_pick()
        elif v == "@app":
            self.apps_title.set_markup(f"<b>{A.button_name(self.sel)}</b> opens an app")
            self.stack.set_visible_child_name("apps")
        else:
            self._set_binding(v)

    def _set_binding(self, action):
        self.stack.set_visible_child_name(self.action_from)
        self.change("desktop", self.sel, action)
        if self.action_from != "main":
            self.sel = getattr(self, "pic_sel", "a")
        self._show_mapping()
        self.advanced_refresh()

    # ---- keys / combination ----------------------------------------------------------------------
    def _keys_page(self):
        box, sw = self._page("keys_title")
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.mods_box = Gtk.Box(spacing=6)
        self.mods = {}
        for k, name in A.MODIFIERS:
            cb = Gtk.CheckButton(label=name)
            self.mods[k] = cb
            self.mods_box.pack_start(cb, False, False, 0)
        inner.pack_start(self.mods_box, False, False, 0)
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=8, homogeneous=True)
        for k, name in A.KEYS:
            b = Gtk.Button(label=name)
            b.connect("clicked", self._key_chosen, k)
            flow.add(b)
        inner.pack_start(flow, False, False, 0)
        sw.add(inner)
        return box

    def _open_keys(self, combo):
        self.combo_mode = combo
        for cb in self.mods.values():
            cb.set_active(False)
        self.mods_box.set_visible(combo)
        self.mods_box.set_no_show_all(not combo)
        what = "a key combination: tick Ctrl / Alt / Shift / Super, then pick the key" if combo else "a key"
        self.keys_title.set_markup(f"<b>{A.button_name(self.sel)}</b> types {what}")
        self.stack.set_visible_child_name("keys")
        if combo:
            self.mods_box.show_all()

    def _key_chosen(self, _b, key):
        if self.combo_mode:
            mods = [k for k, cb in self.mods.items() if cb.get_active() and k != key]
            if not mods:
                self.keys_title.set_markup(f"<b>{A.button_name(self.sel)}</b>: tick at least one of "
                                           "Ctrl / Alt / Shift / Super first")
                return
            self._set_binding("combo:" + "+".join(mods[:3] + [key]))
        else:
            self._set_binding("key:" + key)

    # ---- apps ------------------------------------------------------------------------------------
    def _apps_page(self):
        box, sw = self._page("apps_title")
        lb = Gtk.ListBox()
        lb.set_activate_on_single_click(True)
        for app_id, name in A.apps():
            row = Gtk.ListBoxRow()
            row.app_id = app_id
            row.add(_label(name, margin=6))
            lb.add(row)
        lb.connect("row-activated", lambda _lb, row: self._set_binding("launch:" + row.app_id))
        sw.add(lb)
        return box

    # ---- Pointer & more tab ----------------------------------------------------------------------
    def _pointer_tab(self):
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        g = Gtk.Grid(column_spacing=12, row_spacing=8, margin=8)
        sw.add(g)
        self.ctl = {}
        self.ctl_names = {}             # (sec, key) -> its label, for the "locked" banner
        rows = [("settings", "pointer_max_speed", "Pointer speed", self._scale(50, 1500, 10, 0, "px/s"))]
        if self.sticks:
            rows.append(("settings", "pointer_curve", "Acceleration",
                         self._choice([c for c, _ in ACCEL], [n for _, n in ACCEL])))
        rows += [
            ("settings", "scroll_speed", "Scroll speed", self._scale(1, 30, 0.1, 1)),
            ("settings", "natural_scroll", "Natural scrolling", self._switch()),
            ("settings", "pad_layout", "Gamepad buttons", self._choice(["position", "label"], ["By position", "By label"])),
            ("settings", "haptic_strength", "Vibration", self._scale(0, 100, 10, 0, "%", 100)),
        ]
        if self.lid:
            rows.append(("settings", "lid_action", "Closing the lid",
                         self._choice(["sleep", "screen_off"], ["Sleep", "Screen off"], exclusive=True)))
        for i, (sec, key, text, (widget, get, put)) in enumerate(rows):
            self.ctl_names[(sec, key)] = text
            g.attach(_label(text), 0, i, 1, 1)
            g.attach(getattr(widget, "rg_box", widget), 1, i, 1, 1)
            widget.set_hexpand(True)
            self._register(widget, sec, key, get, put)
            if key == "scroll_speed":                 # the test page: scroll a list while setting it
                try_btn = Gtk.Button(label="Try…")
                try_btn.connect("clicked", lambda *_: self.open_scroll_test("main"))
                g.attach(try_btn, 2, i, 1, 1)
        foot_row = len(rows)
        if self.sticks:
            one = self.sticks == 1
            rc = Gtk.Button(label="Re-center stick" if one else "Re-center sticks")
            rc.connect("clicked", lambda *_: subprocess.Popen(["rg35xxh-recenter-sticks"]))
            g.attach(rc, 0, foot_row, 1, 1)
            g.attach(_label(f"Hands off the {'stick' if one else 'sticks'} while it counts down.", dim=True),
                     1, foot_row, 1, 1)
            foot_row += 1
        trial_note = ('Pointer speed and acceleration ask "Keep these controls?" before they stay.'
                      if self.sticks else 'Pointer speed asks "Keep these controls?" before it stays.')
        g.attach(_label("Vibration buzzes as you set it. " + trial_note, dim=True), 0, foot_row, 3, 1)
        return sw

    def _register(self, widget, sec, key, get, put):
        self.ctl.setdefault((sec, key), []).append((widget, get, put))
        self._connect(widget, sec, key, get)
        if isinstance(widget, Gtk.Scale):
            # a stick scrolls: over a slider it would move the slider instead of the page
            widget.connect("scroll-event", lambda *_: True)

    # ---- scroll test page ------------------------------------------------------------------------
    def open_scroll_test(self, origin):
        hint = GLib.markup_escape_text(A.scroll_hint(self.values, self.sticks))
        self.scroll_title.set_markup(f"<b>Try scrolling</b>: {hint}")
        self.scroll_from = origin
        self.stack.set_visible_child_name("scrolltest")

    def _scroll_test_page(self):
        """Scroll speed and natural scrolling, with something to try them on (scrolltest.py): an article
        that scrolls up / down on the left, a plan that scrolls every way on the right. The pointer
        picks which side scrolls; a change applies while the slider is dragged."""
        box, sw = self._page("scroll_title")
        g = Gtk.Grid(column_spacing=12, row_spacing=6)
        for i, (key, text, made) in enumerate((("scroll_speed", "Scroll speed", self._scale(1, 30, 0.1, 1)),
                                               ("natural_scroll", "Natural scrolling", self._switch()))):
            widget, get, put = made
            widget.set_hexpand(True)
            g.attach(_label(text), 0, i, 1, 1)
            g.attach(getattr(widget, "rg_box", widget), 1, i, 1, 1)
            self._register(widget, "settings", key, get, put)
        box.pack_start(g, False, False, 0)
        box.reorder_child(g, 1)                   # between the title row and the list
        # Two halves: an article that scrolls up / down only, and a plan that scrolls every way.
        box.remove(sw)
        halves = Gtk.Box(spacing=6, homogeneous=True)
        for title, content, hpol in (("Up and down", scrolltest.article(), Gtk.PolicyType.NEVER),
                                     ("Every direction", scrolltest.plan(), Gtk.PolicyType.AUTOMATIC)):
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            col.pack_start(_label(title, dim=True), False, False, 0)
            view = Gtk.ScrolledWindow(hscrollbar_policy=hpol, vexpand=True)
            view.set_shadow_type(Gtk.ShadowType.IN)
            view.add(content)
            col.pack_start(view, True, True, 0)
            halves.pack_start(col, True, True, 0)
        box.pack_start(halves, True, True, 0)
        return box

    def _scale(self, lo, hi, step, digits=0, unit="", factor=1):
        """Every slider in the app: a slider with a number box beside it (same value), so it can be
        dragged, stepped with the box's - / + or typed (X opens the on-screen keyboard). lo / hi /
        step are in shown units; factor converts to the setting's (100 with "%": 0.5 shows as 50 %).
        Registered by the slider; its .rg_box is what gets attached."""
        adj = Gtk.Adjustment(value=lo, lower=lo, upper=hi, step_increment=step, page_increment=step * 10)
        s = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj, draw_value=False, hexpand=True)
        s.set_digits(digits)
        spin = Gtk.SpinButton(adjustment=adj, digits=digits, numeric=True, width_chars=5)
        spin.connect("scroll-event", lambda *_: True)     # a scrolling stick must not change it
        box = Gtk.Box(spacing=6)
        box.pack_start(s, True, True, 0)
        box.pack_start(spin, False, False, 0)
        box.pack_start(Gtk.Label(label=unit, width_chars=3, xalign=0), False, False, 0)  # aligned boxes
        s.rg_box = box
        return (s, (lambda: round(round(s.get_value() / step) * step / factor, 4)),
                (lambda v: s.set_value(v * factor)))

    def _choice(self, values, names, exclusive=False):
        box = Gtk.Box(spacing=0)
        box.get_style_context().add_class("linked")
        btns = []
        for v, n in zip(values, names):
            if exclusive:
                b = Gtk.RadioButton.new_with_label_from_widget(btns[0] if btns else None, n)
                b.set_mode(False)
            else:
                b = Gtk.ToggleButton(label=n)
            b.value = v
            btns.append(b)
            box.pack_start(b, False, False, 0)
        box.btns = btns

        def get():
            return next((b.value for b in btns if b.get_active()), None)

        def put(v):
            for b in btns:
                b.set_active(b.value == v)
        return box, get, put

    def _list(self, choices):
        """A drop-down list: choices = [(value, text)]."""
        c = Gtk.ComboBoxText()
        for v, text in choices:
            c.append(v, text)
        c.connect("scroll-event", lambda *_: True)        # a scrolling stick must not change it
        return c, c.get_active_id, c.set_active_id

    def _switch(self):
        s = Gtk.Switch(halign=Gtk.Align.START)
        return s, s.get_active, s.set_active

    def _connect(self, widget, sec, key, get):
        if isinstance(widget, Gtk.Scale) and key in ("haptic_strength", "scroll_speed"):
            # vibration and scroll speed: felt while dragging, applied at most every 0.45 s (a
            # vibration sample lasts ~0.36 s; the input daemon re-uploads at most every 0.3 s)
            widget.connect("value-changed", lambda *_: None if self._filling_settings else
                           self._throttle(key, 450, lambda: self._user(sec, key, get(), widget)))
        elif isinstance(widget, Gtk.Scale):
            # dragging: apply once it rests (a pointer-speed trial must not start mid-drag)
            # (setting the shown value fires value-changed too: ignored while filling)
            widget.connect("value-changed", lambda *_: None if self._filling_settings else
                           self._debounce(key, 600, lambda: self._user(sec, key, get(), widget)))
        elif isinstance(widget, Gtk.ComboBoxText):
            widget.connect("changed", lambda *_: self._user(sec, key, get(), widget))
        elif isinstance(widget, Gtk.Switch):
            widget.connect("notify::active", lambda *_: self._user(sec, key, get(), widget))
        else:
            for b in widget.btns:
                b.connect("toggled", lambda btn: btn.get_active() and self._user(sec, key, btn.value))

    def _throttle(self, key, ms, fn):
        """Run fn now if the last run was at least ms ago, else once at that point (with the newest
        fn): a value that keeps changing is applied regularly, and its last value always."""
        self.pending[key] = fn
        if self.timers.get(key):
            return
        wait = self.last_run.get(key, 0) + ms / 1000 - GLib.get_monotonic_time() / 1e6

        def fire():
            self.timers[key] = None
            self.last_run[key] = GLib.get_monotonic_time() / 1e6
            self.pending.pop(key)()
            return False
        if wait <= 0:
            fire()
        else:
            self.timers[key] = GLib.timeout_add(int(wait * 1000), fire)

    def _debounce(self, key, ms, fn):
        if self.timers.get(key):
            GLib.source_remove(self.timers[key])

        def fire():
            self.timers[key] = None
            fn()
            return False
        self.timers[key] = GLib.timeout_add(ms, fire)

    def _user(self, sec, key, value, source=None):
        if self._filling_settings:
            return
        value = round(value, 2) if isinstance(value, float) else value
        # Power: a tap must end before the hold shuts down (else the menu could never open)
        if key == "power_tap_max_seconds":
            value = min(value, round(self.values.settings["power_hold_seconds"] - 0.5, 2))
        elif key == "power_hold_seconds":
            value = max(value, round(self.values.settings["power_tap_max_seconds"] + 0.5, 2))
        if isinstance(value, float) and abs(value - self.values.get(sec, key)) < 1e-6:
            return
        self.change(sec, key, value, preview=(key == "haptic_strength"))
        if not self.busy:
            # not back into the slider being dragged: it is ahead of the value just saved
            self._fill_settings(skip=source)

    def _fill_settings(self, skip=None):
        self._filling_settings = True
        for (sec, key), shown in self.ctl.items():
            v = self.values.get(sec, key)
            locked = self.is_locked(sec, key)
            for widget, get, put in shown:
                if widget is skip:
                    continue
                if key == "pointer_curve" and hasattr(widget, "btns") and v not in [c for c, _ in ACCEL]:
                    for b in widget.btns:
                        b.set_active(False)
                else:
                    put(v)
                shown_w = getattr(widget, "rg_box", widget)
                self.lock_mark(shown_w, sec, key)
                shown_w.set_tooltip_text("Set by the boot partition file (rg35xxh-input.conf)" if locked else None)

        self._filling_settings = False


def run():
    App().run()
