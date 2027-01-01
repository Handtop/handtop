"""The Sound window. A tab each for the output, the microphone and the apps that are playing.

It follows PipeWire through one `pw-dump --monitor` while it is open. Changes go through wpctl off
the GTK thread. Switching outputs can take a while and must leave Mute available."""
import argparse
import logging
import os
import subprocess
import sys
from threading import Condition, Event, Thread
import time

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import displays, level, state  # noqa: E402

sys.path.append("/usr/local/lib/handtop-profile")
try:
    from handtop_profile.display import speaker_count  # noqa: E402
except ImportError:
    def speaker_count():
        return 2

CSS = b"""
.sound-heading { font-weight: bold; }
.sound-note { opacity: 0.75; }
.sound-card { border: 1px solid alpha(@theme_fg_color, 0.18); border-radius: 6px;
              background-color: alpha(@theme_fg_color, 0.04); padding: 10px 12px; }
.sound-notice { border: 1px solid alpha(@warning_color, 0.7); border-radius: 6px;
                background-color: alpha(@warning_color, 0.12); padding: 8px 10px; }
.sound-level trough { background: none; border: none; box-shadow: none; padding: 0; }
.sound-level block { min-height: 12px; min-width: 4px; }
.sound-list, .sound-list row { background-color: transparent; }
.sound-list row { padding: 7px 6px; }
.sound-list row:hover { background-color: alpha(@theme_fg_color, 0.08); }
"""
ICONS = {"speaker": "audio-speakers-symbolic", "headphones": "audio-headphones-symbolic",
         "display": "video-display-symbolic", "bluetooth": "audio-headset-symbolic",
         "usb": "audio-card-symbolic", "other": "audio-card-symbolic",
         "microphone": "audio-input-microphone-symbolic"}
# The recordings have one channel, which plays on both sides unless it is given its own.
VOICES = (("/usr/share/sounds/alsa/Front_Left.wav", "FL"), ("/usr/share/sounds/alsa/Front_Right.wav", "FR"))
AROUND = "/usr/local/share/handtop/sounds/around.ogg"     # circles the listener: tools/sound/make_around.py
RECORD_SECONDS = 4
NOTHING = state.Item("", "", "other")


def label(text="", style=None, wrap=True):
    widget = Gtk.Label(label=text, xalign=0)
    if wrap:
        widget.set_line_wrap(True)
        widget.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if style:
        widget.get_style_context().add_class(style)
    return widget


def initial_size():
    display = Gdk.Display.get_default()
    monitor = display.get_primary_monitor() or display.get_monitor(0)
    area = monitor.get_workarea() if monitor else None
    return (area.width, area.height) if area else (640, 440)


class Worker:
    """Runs jobs one at a time. A newer job with the same key replaces one still waiting, so a
    dragged slider sends its latest value instead of every step."""

    def __init__(self):
        self.jobs, self.ready = {}, Condition()
        Thread(target=self._run, daemon=True).start()

    def add(self, key, job):
        with self.ready:
            self.jobs[key] = job
            self.ready.notify()

    def _run(self):
        while True:
            with self.ready:
                while not self.jobs:
                    self.ready.wait()
                job = self.jobs.pop(next(iter(self.jobs)))
            try:
                job()
            except Exception:                             # one failed job must not end the thread
                logging.exception("Sound")


class Volume(Gtk.Box):
    """A slider with its percentage and a mute button."""

    def __init__(self, change, what):
        super().__init__(spacing=8)
        self.filling = False
        self.change = change
        self.item = self.graph = self.request = None
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.scale.set_draw_value(False)
        self.scale.set_hexpand(True)
        self.scale.get_accessible().set_name(f"Volume of {what}")
        # The right stick scrolls the page; it must not change a volume on the way.
        self.scale.connect("scroll-event", self._scroll)
        self.scale.connect("value-changed", self._moved)
        self.percent = Gtk.Label(width_chars=5, xalign=1)
        self.muted = False
        self.mute = Gtk.Button(label="Mute")              # named after what it does, not the state
        self.mute.connect("style-updated", self._widen)
        self.mute.connect("clicked", lambda *_: self._set_muted(not self.muted))
        self.pack_start(self.scale, True, True, 0)
        self.pack_start(self.percent, False, False, 0)
        self.pack_start(self.mute, False, False, 0)
        self.held = 0                                     # timer while the pointer has the slider
        self._widen(self.mute)

    def _widen(self, button):
        """Room for the longer word in any theme's font, so that "Unmute" doesn't move the slider."""
        width = Gtk.Button(label="Unmute", visible=True).get_preferred_width()[1]   # hidden ones measure 0
        if button.get_size_request()[0] != width:
            button.set_size_request(width, -1)

    def show(self, item, graph):
        if graph is not self.graph or not item or not self.item or item.target != self.item.target:
            self.request = None
            self._release()
        self.item, self.graph = item, graph
        if item:
            self.filling = True
            if not self.held:
                self.scale.set_value(round(item.volume * 100))
            self.muted = item.muted
            self._text()
            self.filling = False

    def _release(self):
        if self.held:
            GLib.source_remove(self.held)
            self.held = 0

    def _settled(self):
        # A change missed while dragging may be the last one PipeWire sends.
        self.held = 0
        self.show(self.item, self.graph)
        return GLib.SOURCE_REMOVE

    def finished(self, request, ok):
        if self.request is request:
            self.request = None
            if not ok:
                self._release()
                self.show(self.item, self.graph)
        return GLib.SOURCE_REMOVE

    def _text(self):
        self.percent.set_text("Muted" if self.muted else f"{round(self.scale.get_value())} %")
        self.mute.set_label("Unmute" if self.muted else "Mute")

    def _scroll(self, widget, _event):
        GLib.signal_stop_emission_by_name(widget, "scroll-event")
        return False

    def _moved(self, scale):
        if not self.filling:
            self._release()
            self.held = GLib.timeout_add(700, self._settled)
            self.change(self, scale.get_value() / 100, False if self.muted else None)
            self.muted = False
        self._text()

    def _set_muted(self, muted):
        self.muted = muted
        self.change(self, None, muted)
        self._text()


class Meter(Gtk.LevelBar):
    """The microphone's level as a row of bars, in the theme's own style."""
    BARS = 24

    def __init__(self):
        super().__init__(mode=Gtk.LevelBarMode.DISCRETE, min_value=0, max_value=self.BARS, hexpand=True)
        for name in (Gtk.LEVEL_BAR_OFFSET_LOW, Gtk.LEVEL_BAR_OFFSET_HIGH, Gtk.LEVEL_BAR_OFFSET_FULL):
            self.remove_offset_value(name)                # a quiet microphone is no warning
        self.get_style_context().add_class("sound-level")
        self.get_accessible().set_name("Microphone level")
        self.level = 0.0

    def set(self, value):
        self.level = max(value, self.level - 0.12) if value else 0.0   # falls slower than it rises
        self.set_value(round(self.level * self.BARS))


class App:
    def __init__(self, preview=None, speakers=None):
        self.preview = preview
        self.speakers = speakers or speaker_count()
        self.loop = GLib.MainLoop()
        self.closed = False
        self.graph, self.decoder = state.Graph(), state.Decoder()
        self.monitor = self.display = None
        self.pending = 0
        self.rows, self.app_rows, self.shapes = {}, {}, {}
        self.choosing, self.failed = None, NOTHING        # an output being switched on, or that wasn't
        self.testing = False
        self.player = None                                # the test sound playing now
        self.circling = False
        self.capture = self.listening = None              # what the level bars are fed from
        self.worker = Worker()
        self.switcher = self.choice_display = None
        self.switch_timeout = 0
        self.cancel = Event()
        self.test_output = self.test_input = None
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.window = Gtk.Window(title="Sound", icon_name="handtop-sound")
        self.window.set_default_size(*initial_size())
        self.window.connect("destroy", self._closed)
        self.window.connect("key-press-event", self._key)
        self._build()
        self.window.show_all()
        if preview:
            self._fill(*preview)
            self.meter.set(0.6 if self.microphone and (self.output.call or self.microphone.kind == "usb") else 0)
        else:
            self._read_display()
            self._refresh()
            self._follow()
            self.timer = GLib.timeout_add_seconds(2, self._read_display)

    # ---- the pages -------------------------------------------------------------------------------
    def _build(self):
        self.tabs = Gtk.Notebook(margin=6)
        for title, page in (("Output", self._output_page()), ("Microphone", self._microphone_page()),
                            ("Apps", self._apps_page())):
            self.tabs.append_page(page, Gtk.Label(label=title))
        self.tabs.connect("switch-page", lambda *_: GLib.idle_add(self._listen))
        self.window.connect("notify::is-active", lambda *_: self._listen())
        self.window.add(self.tabs)

    def _scrolled(self, page):
        scroll = Gtk.ScrolledWindow(overlay_scrolling=False)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(page)
        return scroll

    def _page(self, *cards):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=10)
        for card in cards:
            page.pack_start(card, False, False, 0)
        return page

    def _card(self, title, *children, end=None):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.get_style_context().add_class("sound-card")
        if title:
            head = Gtk.Box(spacing=8)
            head.pack_start(label(title, "sound-heading"), True, True, 0)
            if end:
                head.pack_end(end, False, False, 0)
            card.pack_start(head, False, False, 0)
        for child in children:
            card.pack_start(child, False, False, 0)
        return card

    def _setting(self, title, note, control):
        """A name with an explanation on the left, its button or switch on the right."""
        box = Gtk.Box(spacing=12)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.pack_start(label(title), False, False, 0)
        text.pack_start(label(note, "sound-note"), False, False, 0)
        box.pack_start(text, True, True, 0)
        control.set_valign(Gtk.Align.CENTER)
        box.pack_end(control, False, False, 0)
        return box

    def _nothing(self, icon, title, note):
        """What a page shows when it has nothing to list."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=70)
        image = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.DIALOG)
        image.set_opacity(0.5)
        box.pack_start(image, False, False, 0)
        for text, style in ((title, "sound-heading"), (note, "sound-note")):
            line = label(text, style)
            line.set_xalign(0.5)
            line.set_justify(Gtk.Justification.CENTER)
            box.pack_start(line, False, False, 0)
        return box

    def _output_page(self):
        self.outputs = self._list(self._pick_output)
        self.output_note = label("", "sound-note")
        self.notice = Gtk.Box(spacing=10, margin_top=4)
        self.notice.get_style_context().add_class("sound-notice")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.pack_start(label("Reduced sound quality", "sound-heading"), False, False, 0)
        self.notice_text = label()
        text.pack_start(self.notice_text, False, False, 0)
        icon = Gtk.Image.new_from_icon_name("dialog-information-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        icon.set_valign(Gtk.Align.START)
        self.notice.pack_start(icon, False, False, 0)
        self.notice.pack_start(text, True, True, 0)
        self.volume = Volume(self._change, "the output")
        self.test = Gtk.Button(label="Left, right")
        self.test.connect("clicked", self._test_output)
        self.around = Gtk.Button(label="Around you")
        self.around.connect("clicked", self._test_around)
        buttons = Gtk.Box(spacing=8)
        for button in (self.test, self.around):
            buttons.pack_start(button, False, False, 0)
        test = self._setting("Test sound", "", buttons)
        texts = test.get_children()[0]
        self.test_note = texts.get_children()[1]
        self.one_speaker = Gtk.Box(spacing=6)                # beside the two buttons, not instead of them
        self.one_speaker.pack_start(
            Gtk.Image.new_from_icon_name("dialog-warning-symbolic", Gtk.IconSize.MENU), False, False, 0)
        self.one_speaker.pack_start(
            label("One speaker, so left and right sound the same. Try it with headphones.", "sound-note"), True, True, 0)
        texts.pack_start(self.one_speaker, False, False, 0)
        self.mono = Gtk.Switch()
        self.mono_changed = self.mono.connect("notify::active", self._mono)
        mono = self._setting("Mono sound", "", self.mono)
        self.mono_note = mono.get_children()[0].get_children()[1]
        self.volume_card = self._card(
            "Volume", self.volume, Gtk.Separator(), test, Gtk.Separator(),
            mono)
        return self._scrolled(self._page(self._card("Play sound on", self.outputs, self.output_note, self.notice),
                                         self.volume_card))

    def _microphone_page(self):
        self.microphones = self._list(self._pick_microphone)
        self.gain = Volume(self._change, "the microphone")
        self.meter = Meter()
        self.record = Gtk.Button(label="Test")
        self.record.connect("clicked", self._test_microphone)
        test = self._setting("Test the microphone", "", self.record)
        self.microphone_note = test.get_children()[0].get_children()[1]
        self.switch = Gtk.Switch()
        self.switch_changed = self.switch.connect("notify::active", self._autoswitch)
        self.headset_card = self._card("Bluetooth headset", self._setting(
            "Use its microphone when an app records",
            "Meanwhile everything in the headset is in phone quality. Off: its microphone stays silent.", self.switch))
        self.microphone_cards = [self._card("Record with", self.microphones),
                                 self._card("Volume", self.gain, Gtk.Separator(), test, self.meter),
                                 self.headset_card]
        self.no_microphone = self._nothing(ICONS["microphone"], "No microphone connected",
                                           "The handheld has none. A Bluetooth or USB headset adds one.")
        return self._scrolled(self._page(self.no_microphone, *self.microphone_cards))

    def _apps_page(self):
        self.apps = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.apps_card = self._card("Volume of each app", self.apps)
        self.no_apps = self._nothing("audio-speakers-symbolic", "No app is playing sound",
                                     "Apps appear here while they play.")
        self.advanced = Gtk.Button(label="Open")
        self.advanced.connect("clicked", lambda *_: self._spawn("pavucontrol"))
        page = self._page(self.no_apps, self.apps_card)
        page.pack_end(self._card(None, self._setting(
            "Advanced", "Play each app on its own output, and more (PulseAudio Volume Control).", self.advanced)),
            False, False, 0)
        return self._scrolled(page)

    def _list(self, picked):
        box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, activate_on_single_click=True)
        box.get_style_context().add_class("sound-list")
        box.connect("row-activated", lambda _box, row: picked(row.item))
        return box

    def _row(self, box, item, icon):
        """A line with a radio mark: the whole line is the target, easy to hit with a stick."""
        row = Gtk.ListBoxRow()
        line = Gtk.Box(spacing=10)
        row.mark = Gtk.RadioButton(can_focus=False)
        row.other = Gtk.RadioButton.new_from_widget(row.mark)   # so that the mark can be off
        row.mark.set_sensitive(True)
        # The mark only shows the choice. Clicks belong to the line.
        cover = Gtk.EventBox(visible_window=False, above_child=True)
        cover.add(row.mark)
        cover.connect("button-release-event", lambda *_: (box.emit("row-activated", row), True)[1])
        line.pack_start(cover, False, False, 0)
        line.pack_start(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR), False, False, 0)
        row.name = label("", wrap=False)
        row.name.set_ellipsize(Pango.EllipsizeMode.END)
        line.pack_start(row.name, True, True, 0)
        row.state = label("", "sound-note", wrap=False)
        line.pack_end(row.state, False, False, 4)
        row.add(line)
        row.item = item
        box.add(row)
        return row

    def _fill_list(self, box, items, icon):
        """Rebuild a list only when its entries changed, so the pointer's row stays put."""
        shape = [(i.key, i.kind) for i in items]
        if self.shapes.get(box) != shape:
            self.shapes[box] = shape
            for row in box.get_children():
                row.destroy()
            self.rows[box] = [self._row(box, i, icon(i)) for i in items]
            box.show_all()
        for row, item in zip(self.rows[box], items):
            row.item = item
            busy = self.choosing == item.key and not item.active
            row.name.set_text(item.name)
            row.state.set_text("Switching…" if busy else "")
            (row.mark if item.active else row.other).set_active(True)
            row.get_accessible().set_name(item.name + (", in use" if item.active else ""))

    # ---- showing the state -----------------------------------------------------------------------
    def _fill(self, outputs, microphones, apps, autoswitch, mono=False, recording=()):
        self.output = next((o for o in outputs if o.active), None)
        self.microphone = next((m for m in microphones if m.active), None)
        if self.testing:
            self._check_test()
        if self.output and self.output.key == self.choosing:
            display, wanted = self.choice_display, self.choosing == "display"
            self._end_switch()
            if display and display == self.display:
                self.worker.add("remember", lambda: displays.connected() == display and displays.remember(display[0], wanted))
        self._fill_list(self.outputs, outputs, lambda o: ICONS[o.kind])
        self.volume_card.set_visible(bool(outputs))
        self.volume_card.set_sensitive(self.output is not None)     # none in use: only for a moment
        silent = self.output is not None and (self.output.muted or self.output.volume == 0)
        self.test.set_sensitive(self.output is not None and not self.testing and not silent)
        self.around.set_label("Stop" if self.circling else "Around you")
        self.around.set_sensitive(self.circling or self.test.get_sensitive())
        self.test_note.set_text("Turn the sound on above first." if silent else
                                "Turn Mono sound on and off to hear the difference." if self.circling else
                                "Around you: footsteps circle you. Best with headphones.")
        # The handheld's only speaker always plays both sides mixed; your own setting stays for the rest.
        # Locked only once WirePlumber says the mix is there.
        single = (self.speakers == 1 and self.output is not None and self.output.kind == "speaker"
                  and (bool(self.preview) or all(self.graph.metadata("sm-settings", key) is True
                                                 for key in ("handtop.one-speaker", "handtop.speaker-mixed"))))
        self.one_speaker.set_visible(single and not silent)
        self.test_note.set_visible(not self.one_speaker.get_visible())
        self.mono_note.set_text("This handheld has one speaker" if single else
                                "Left and right play the same, for one earbud or one ear.")
        self.mono.set_sensitive(not single)
        with self.mono.handler_block(self.mono_changed):
            self.mono.set_active(mono or single)
        self.volume.show(self.output, self.graph)
        if self.output and self.output.key == self.failed.key:
            self.failed = NOTHING                         # it worked after all
        note = ("No sound output found. Restart the handheld if this stays." if not outputs else
                f"Couldn't switch to {self.failed.name}. Try again, or reconnect it." if self.failed.key else "")
        self.output_note.set_text(note)
        self.output_note.set_visible(bool(note))
        self.notice.set_visible(bool(self.output and self.output.call))
        self.notice_text.set_text(state.using_microphone(recording) + " Full quality returns when it stops.")

        self._fill_list(self.microphones, microphones, lambda _m: ICONS["microphone"])
        for card in self.microphone_cards:
            card.set_visible(bool(microphones))
        self.no_microphone.set_visible(not microphones)
        # With the switch below off, a Bluetooth headset never gets to call mode: only silence.
        off = bool(self.microphone and self.microphone.kind == "bluetooth" and not autoswitch)
        mute = bool(self.microphone and (self.microphone.muted or self.microphone.volume == 0))
        self.record.set_sensitive(self.microphone is not None and self.output is not None
                                  and not self.testing and not (off or mute or silent))
        self.gain.set_sensitive(self.microphone is not None)
        self.gain.show(self.microphone, self.graph)
        if not self.testing:
            self._microphone_text("Turn on the headset's microphone below first." if off else
                                  "Turn the microphone on above first." if mute else
                                  "Turn the sound on in Output first, to hear the recording." if silent or not self.output else
                                  f"Records {RECORD_SECONDS} seconds, then plays them back. Nothing is kept.")
        # With autoswitch off, reconnecting in music mode creates no microphone node.
        self.headset_card.set_visible(not autoswitch or any(m.kind == "bluetooth" for m in microphones)
                                      or state.has_headset(self.graph))
        with self.switch.handler_block(self.switch_changed):
            self.switch.set_active(autoswitch)

        for key in [k for k in self.app_rows if k not in {a.key for a in apps}]:
            row, _, volume = self.app_rows.pop(key)
            volume.show(None, self.graph)
            row.destroy()
        for app in apps:
            if app.key not in self.app_rows:
                self.app_rows[app.key] = self._app_row(app)
            _row, name, volume = self.app_rows[app.key]
            name.set_text(app.name)
            volume.show(app, self.graph)
        self.no_apps.set_visible(not apps)
        self.apps_card.set_visible(bool(apps))
        self._listen()

    def _app_row(self, app):
        row = Gtk.Box(spacing=10)
        name = label("", wrap=False)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        name.set_size_request(120, -1)
        name.set_max_width_chars(16)
        volume = Volume(self._change, app.name)
        row.pack_start(name, False, False, 0)
        row.pack_start(volume, True, True, 0)
        self.apps.pack_start(row, False, False, 0)
        row.show_all()
        return row, name, volume

    def _microphone_text(self, text):
        self.microphone_note.set_text(text)

    # ---- the microphone's level --------------------------------------------------------------------
    def _listen(self):
        """Show the level while the Microphone tab is in front. Listening switches a Bluetooth headset
        to call mode, so there it only shows during a test or while an app records anyway."""
        if self.preview or self.closed or self.testing:
            return GLib.SOURCE_REMOVE
        microphone = self.microphone
        wanted = (microphone is not None and not microphone.muted and self.window.is_active()
                  and self.tabs.get_current_page() == 1
                  and (microphone.kind != "bluetooth" or
                       (state.autoswitch(self.graph) and state.recording(self.graph, microphone.node))))
        serial = microphone.serial if wanted else None
        if serial != self.listening:
            self._stop_listening()
            if serial is not None:
                self.listening = serial
                self.capture = level.Capture(serial, lambda v: GLib.idle_add(self._level, serial, v))
        return GLib.SOURCE_REMOVE

    def _stop_listening(self):
        self.listening = None
        if self.capture:
            self.capture.stop()
            self.capture = None
        self.meter.set(0.0)

    def _level(self, serial, value):
        if not self.closed and (self.testing or serial == self.listening):
            self.meter.set(value)
        return GLib.SOURCE_REMOVE

    # ---- following PipeWire ----------------------------------------------------------------------
    def _follow(self):
        """Read pw-dump --monitor. If it ends (PipeWire restarted), start it again."""
        if self.closed:
            return GLib.SOURCE_REMOVE
        self.graph, self.decoder = state.Graph(), state.Decoder()
        try:
            self.monitor = subprocess.Popen(["pw-dump", "--monitor", "--no-colors"], stdin=subprocess.DEVNULL,
                                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as e:
            logging.warning("pw-dump: %s", e)
            GLib.timeout_add_seconds(5, self._follow)
            return GLib.SOURCE_REMOVE
        os.set_blocking(self.monitor.stdout.fileno(), False)
        self.text = b""
        GLib.io_add_watch(self.monitor.stdout, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR,
                          self._readable)
        return GLib.SOURCE_REMOVE

    def _readable(self, stream, _condition):
        try:
            data = os.read(stream.fileno(), 65536)
        except BlockingIOError:
            return GLib.SOURCE_CONTINUE
        except OSError:
            data = b""
        if not data:
            level.stop_process(self.monitor)
            if not self.closed:
                self.graph = state.Graph()
                self._refresh()
                GLib.timeout_add_seconds(1, self._follow)
            return GLib.SOURCE_REMOVE
        whole, newline, rest = (self.text + data).rpartition(b"\n")   # never cut inside a character
        self.text = rest
        for objects in self.decoder.feed((whole + newline).decode("utf-8", "replace")):
            self.graph.apply(objects)
            if not self.pending:                          # several changes arrive together
                self.pending = GLib.timeout_add(60, self._refresh)
        return GLib.SOURCE_CONTINUE

    def _refresh(self):
        self.pending = 0
        if not self.closed:
            self._fill(state.outputs(self.graph, self.display and self.display[1]),
                       state.microphones(self.graph), state.apps(self.graph), state.autoswitch(self.graph),
                       state.mono(self.graph), state.recording(self.graph))
        return GLib.SOURCE_REMOVE

    def _read_display(self):
        """Displays aren't PipeWire's business: look at the connector."""
        display = displays.connected()
        display = display if display and display[2] else None
        if display != self.display:
            if self.testing and self.test_output.kind == "display":
                self._stop_playing()
            self.display = display
            self._refresh()
        return GLib.SOURCE_CONTINUE

    # ---- changing things -------------------------------------------------------------------------
    def _job(self, key, function, *args):
        if not self.preview:
            self.worker.add(key, lambda: function(*args))

    def _pick_output(self, item):
        if item.active or self.preview:
            return
        self._end_switch()
        self.choosing, self.failed = item.key, NOTHING
        self.choice_display = display = self.display
        deadline = time.monotonic() + 4
        self.switch_timeout = timer = GLib.timeout_add(4000, self._switched, item)

        def switch():
            if self.closed or timer != self.switch_timeout or time.monotonic() >= deadline:
                return
            if item.key == "display":
                done = display is not None and display == self.display and displays.turn_on(key=display[0])
            else:
                done = state.set_default(item.node)
            if not done:
                GLib.idle_add(self._switched, item, timer)
        if self.switcher is None:
            self.switcher = Worker()                       # keep Mute independent of HDMI polling
        self.switcher.add("default", switch)
        self._refresh()

    def _end_switch(self):
        if self.switch_timeout:
            GLib.source_remove(self.switch_timeout)
            self.switch_timeout = 0
        self.choosing = self.choice_display = None

    def _switched(self, item, timer=None):
        if timer is not None and self.switch_timeout != timer:
            return GLib.SOURCE_REMOVE
        if self.choosing == item.key and not self.closed:    # it never became the one in use
            self._end_switch()
            self.failed = item
            self._refresh()
        return GLib.SOURCE_REMOVE

    def _pick_microphone(self, item):
        if not item.active:
            self._job("source", state.set_default, item.node)

    def _change(self, control, volume, muted):
        if self.preview or not control.item:
            return
        item, graph, display = control.item, self.graph, self.display
        # Coalesce the whole gesture. Later steps of a drag must keep its first unmute.
        if control.request:
            old_volume, old_mute = control.request
            if volume is None:
                volume = old_volume
            if muted is None:
                muted = old_mute
        control.request = request = (volume, muted)

        def current():
            if self.closed or self.graph is not graph or control.request is not request or item.serial is None:
                return False
            # The window redraws in batches. Check even changes that haven't been drawn yet.
            snapshot = state.Graph()
            snapshot.objects = graph.objects.copy()
            if control is self.volume:
                if item.kind == "display" and display != self.display:
                    return False
                items = state.outputs(snapshot, display and display[1])
            elif control is self.gain:
                items = state.microphones(snapshot)
            else:
                items = state.apps(snapshot)
            return any(i.target == item.target and (i.active or i.kind == "app") for i in items)

        def write():
            ok = False
            try:
                if muted is True and not (current() and state.set_mute(item.node, True)):
                    return
                if volume is not None and not (current() and state.set_volume(item.node, volume)):
                    return
                ok = muted is not False or (current() and state.set_mute(item.node, False))
            finally:
                GLib.idle_add(control.finished, request, ok)
        self.worker.add(id(control), write)

    def _autoswitch(self, button, _property):
        self._job("autoswitch", state.set_setting, state.AUTOSWITCH, button.get_active())

    def _mono(self, button, _property):
        self._job("mono", state.set_setting, state.MONO, button.get_active())

    def _spawn(self, *command):
        if self.preview:
            return
        try:
            subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            logging.warning("%s: %s", command[0], e)

    # ---- tests -----------------------------------------------------------------------------------
    def _headset_test(self):
        # Only recording on the listening headset can replace its output twice during a test.
        mic = self.test_input
        return (mic and mic.kind == self.test_output.kind == "bluetooth"
                and mic.card is not None and mic.card == self.test_output.card)

    def _check_test(self):
        mic = self.test_input
        if mic and (not self.microphone or mic.target != self.microphone.target):
            self._stop_playing()
        elif not self._headset_test() and (not self.output or self.test_output.target != self.output.target):
            self._stop_playing()

    def _play(self, path, side=None, sound=None):
        if self.cancel.is_set() or not self.test_output.serial:
            return
        options = ["--target", str(self.test_output.serial)]
        if side:
            options += ["--channel-map", side]
        if sound is not None:
            options += level.RAW
        player = subprocess.Popen(["pw-play", *options, "-P", state.OUR_STREAM, path],
                                  stdin=subprocess.PIPE if sound is not None else subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.player = player
        try:
            # Stop may have arrived inside Popen, before it could see this child.
            if not self.cancel.is_set():
                if sound is None:
                    player.wait(20)
                else:
                    player.communicate(input=sound, timeout=20)
        finally:
            level.stop_process(player)

    def _stop_playing(self):
        self.cancel.set()
        player = self.player
        if player and player.poll() is None:
            player.terminate()

    def _run_test(self, work, microphone=None):
        self._stop_listening()
        self.cancel.clear()
        self.player = None
        self.test_output, self.test_input = self.output, microphone
        self.testing = True
        self.test.set_sensitive(False)
        self.around.set_sensitive(self.circling)
        self.record.set_sensitive(False)

        def finished():
            self.testing = self.circling = False
            if self.closed:
                self.loop.quit()
            else:
                self._refresh()
            return GLib.SOURCE_REMOVE

        def run():
            try:
                if not self.cancel.is_set():
                    work()
            except (OSError, subprocess.SubprocessError) as e:
                logging.warning("test: %s", e)
            finally:
                GLib.idle_add(finished)
        Thread(target=run, daemon=True).start()

    def _test_output(self, _button):
        """A voice says "front left", then "front right"."""
        if self.preview or not self.output or self.testing:
            return
        self._run_test(lambda: [self._play(voice, side) for voice, side in VOICES])

    def _test_around(self, _button):
        """Footsteps that circle the listener. Mono can be switched while it plays: then it stays in the
        middle. The same button stops it."""
        if self.circling:
            self._stop_playing()
        elif not self.preview and self.output and not self.testing:
            self.circling = True
            self._run_test(lambda: self._play(AROUND))
            self._refresh()

    def _test_microphone(self, _button):
        """Record a few seconds and play them back through a pipe. Nothing is written to disk."""
        if self.preview or self.testing or not self.microphone or not self.microphone.serial or not self.output:
            return
        microphone, bluetooth = self.microphone.serial, self.microphone.kind == "bluetooth"

        def say(text):
            GLib.idle_add(lambda: not self.closed and self._microphone_text(text))

        def work():
            # A Bluetooth headset first has to change to call mode.
            say("Getting ready…" if bluetooth else "Speak now…")
            capture = level.Capture(microphone, lambda v: GLib.idle_add(self._level, microphone, v), keep=True)
            try:
                if bluetooth:
                    if self.cancel.wait(3):
                        return
                    capture.forget()
                    say("Speak now…")
                if self.cancel.wait(RECORD_SECONDS):
                    return
            finally:
                capture.stop()
            GLib.idle_add(lambda: not self.closed and self.meter.set(0.0))
            say("Playing it back…")
            if bluetooth and self.cancel.wait(3.5):        # back to music mode
                return
            output = self.output
            if not output or output.muted or output.volume == 0:
                return
            if self._headset_test() and output.card == self.test_output.card and output.kind == "bluetooth":
                self.test_output = output
            self.test_input = None
            if output.target == self.test_output.target:
                self._play("-", sound=capture.sound())
        self._run_test(work, self.microphone)

    # ---- window ----------------------------------------------------------------------------------
    def _key(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.window.destroy()
            return True
        return False

    def _closed(self, _window):
        if self.closed:
            return
        self.closed = True
        self._end_switch()
        if not self.preview:
            GLib.source_remove(self.timer)
        for control in [self.volume, self.gain, *(row[2] for row in self.app_rows.values())]:
            control.show(None, self.graph)
        self._stop_playing()
        if self.capture:
            self.capture.stop()
        level.stop_process(self.monitor)
        if not self.testing:                             # otherwise finished() quits after reaping
            self.loop.quit()


def sample(name):
    """Made-up states for screenshots."""
    I = state.Item
    speaker = I("s", "Handheld speaker", "speaker", 1, 0.6, active=True)
    display = I("display", "TFG24F24P", "display")
    if name in ("alone", "one-speaker"):
        return [speaker], [], [], True
    if name == "headset":
        qcy = I("b", "QCY C1", "bluetooth", 2, 0.65, active=True)
        return ([I("s", "Handheld speaker", "speaker", 1, 0.6), qcy], [I("m", "QCY C1", "bluetooth", 3, 1.0, active=True)],
                [I("app-4", "Music", "app", 4, 0.8)], True)
    if name == "call":
        qcy = I("b", "QCY C1", "bluetooth", 2, 0.65, active=True, call=True)
        return ([I("s", "Handheld speaker", "speaker", 1, 0.6), qcy], [I("m", "QCY C1", "bluetooth", 3, 1.0, active=True)],
                [I("app-4", "Chromium", "app", 4, 1.0)], True, False, ["Chromium"])
    if name == "usb":
        usb = I("u", "USB Headset", "usb", 6, 0.7, active=True)
        return ([I("s", "Handheld speaker", "speaker", 1, 0.6), usb], [I("m", "USB Headset", "usb", 7, 0.8, active=True)],
                [], True)
    many = [I("s", "Headphones", "headphones", 1, 0.6), I("display", "SAMSUNG", "display", 5, 1.0, active=True, muted=True),
            I("b", "A very long-named pair of wireless headphones for testing", "bluetooth", 2),
            I("u", "USB Audio Device", "usb", 6)]
    if name == "many":
        return (many, [I("m", "USB Audio Device", "usb", 7, 0.8, active=True), I("n", "QCY C1", "bluetooth", 8)],
                [I("app-4", "Chromium", "app", 4, 1.0), I("app-9", "Music", "app", 9, 0.8, True)], False)
    return [speaker, display], [], [I("app-4", "Music", "app", 4, 0.8)], True


def run():
    parser = argparse.ArgumentParser(prog="handtop-sound", description="Handtop Sound")
    parser.add_argument("--preview", choices=("display", "alone", "one-speaker", "headset", "call", "usb", "many"),
                        help="show a made-up state without touching the sound system")
    args = parser.parse_args()
    App(sample(args.preview) if args.preview else None, 1 if args.preview == "one-speaker" else None).loop.run()
