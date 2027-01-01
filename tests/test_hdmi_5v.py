"""When the HDMI 5 V is on (build/kernel/hdmi-5v/logic.h): the module's own code, compiled for the PC
and run against a make-believe handheld and display."""
import ctypes
import shutil
import subprocess
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "build/kernel/hdmi-5v"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
pytestmark = pytest.mark.skipif(not CC, reason="needs a C compiler")
MINUTE, HOUR = 60_000, 3_600_000


class In(ctypes.Structure):
    _fields_ = [("now", ctypes.c_ulonglong)] + [
        (n, ctypes.c_int) for n in ("enabled", "blocked", "charger", "battery", "plug", "search", "events")]


class State(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int) for n in ("on", "connected", "stopped", "charging")] + [
        (n, ctypes.c_ulonglong) for n in ("charger_came", "search_end", "look_end", "next_look", "next_long",
                                          "gone_since", "charger_left")] + [("why", ctypes.c_char_p)]


@pytest.fixture(scope="module")
def logic(tmp_path_factory):
    out = tmp_path_factory.mktemp("hdmi5v")
    (out / "shim.c").write_text(
        '#include "logic.h"\n'
        "void start(struct hv_state *s) { hv_start(s); }\n"
        "unsigned int step(struct hv_state *s, const struct hv_in *in) { return hv_step(s, in); }\n"
        "unsigned long size(int in) { return in ? sizeof(struct hv_in) : sizeof(struct hv_state); }\n")
    subprocess.run([CC, "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC", "-I", SOURCE, "-o", out / "l.so",
                    out / "shim.c"], check=True)
    lib = ctypes.CDLL(str(out / "l.so"))
    lib.size.restype = ctypes.c_ulong
    assert (lib.size(1), lib.size(0)) == (ctypes.sizeof(In), ctypes.sizeof(State))
    return lib


class Handheld:
    """Steps the logic exactly when it asks to be called, or when something changes."""

    def __init__(self, lib, now=5000, **values):
        self.lib, self.state, self.now = lib, State(), now
        self.inp = In(enabled=1, battery=60, **values)
        self.answers_after = None       # ms after the 5 V, None: no display
        self.hdmi_ready = True
        self.plug_without_5v = False
        self.on_since, self.on_time, self.switches, self.forbidden_on = None, 0, 0, 0
        lib.start(ctypes.byref(self.state))
        self.next = now

    def step(self):
        powered = self.on_since is not None and self.answers_after is not None \
            and self.now - self.on_since >= self.answers_after
        self.inp.plug = int(self.plug_without_5v or powered) if self.hdmi_ready else -1
        self.inp.now = self.now
        was = self.state.on
        delay = self.lib.step(ctypes.byref(self.state), ctypes.byref(self.inp))
        self.inp.search = 0
        if not self.inp.blocked:
            self.inp.events = 0
        assert 1 <= delay <= 3000
        if self.state.on and not was:
            self.on_since, self.switches = self.now, self.switches + 1
        if not self.state.on:
            self.on_since = None
        self.next = self.now + delay

    def run(self, ms):
        end = self.now + ms
        while self.next <= end:
            if self.state.on:
                self.on_time += self.next - self.now
            self.now = self.next
            self.step()
        if self.state.on:
            self.on_time += end - self.now
        self.now = end
        return self

    def change(self, **values):
        for name, value in values.items():
            setattr(self.inp, name, value)
        self.step()
        return self

    def idle(self):
        """Past the minute of steady looking after the start."""
        self.run(2 * MINUTE)
        assert not self.state.connected
        self.on_time = self.switches = 0
        return self

    @property
    def why(self):
        return self.state.why.decode()


def test_looks_without_a_break_for_a_minute_after_the_start(logic):
    h = Handheld(logic).run(59_000)
    assert h.state.on and h.switches == 1
    assert not h.run(2000).state.on


def test_waiting_costs_about_six_percent(logic):
    h = Handheld(logic).idle().run(HOUR)
    assert 0.05 < h.on_time / HOUR < 0.08
    assert 1150 <= h.switches <= 1200


@pytest.mark.parametrize(("answer", "within"), [(30, 3100), (80, 3200), (600, 31_000)])
def test_a_display_is_found_and_kept(logic, answer, within):
    for moment in range(0, 30_000, 1700):
        h = Handheld(logic).idle().run(moment)
        h.answers_after = answer
        h.run(within + answer)
        assert h.state.connected and h.state.on
        switches = h.switches
        assert h.run(HOUR).state.on and h.switches == switches


def test_a_monitor_that_needs_no_5v_gets_it_too(logic):
    h = Handheld(logic).idle()
    h.plug_without_5v = True
    assert h.run(3000).state.connected and h.state.on


def test_wait_for_hdmi_driver_before_pulsing(logic):
    h = Handheld(logic)
    h.hdmi_ready = False
    assert h.run(MINUTE).on_time == 0 and h.why == "HDMI not ready"
    h.hdmi_ready = True
    h.answers_after = 30
    assert h.run(1200).state.connected
    h.hdmi_ready = False
    assert not h.run(1000).state.on


def test_a_charger_always_wins_at_once(logic):
    for before in (0, 50, 1000, 2990, 40_000):
        for display in (None, 30):
            h = Handheld(logic).idle().run(before)
            h.answers_after = display
            h.run(5000)
            h.change(charger=1)
            assert not h.state.on and not h.state.connected and h.why == "charger connected"
            h.on_time = 0
            assert h.run(HOUR).on_time == 0


def test_a_charger_that_flickers_while_it_connects(logic):
    h = Handheld(logic).idle()
    h.answers_after = 30
    h.run(4000)
    h.change(charger=1).run(200)
    h.change(charger=0)
    h.on_time = 0
    h.run(1200)
    assert h.on_time == 0 and h.why == "charger settling"
    h.change(charger=1).run(MINUTE)
    assert h.on_time == 0


def test_pulling_a_charger_brings_the_display_back_at_once(logic):
    h = Handheld(logic, charger=1).run(MINUTE)
    h.answers_after = 30
    h.change(charger=0, events=1)
    assert h.state.on
    h.run(50).change(events=1)             # AXP717 also reports the debounced removal
    assert h.run(200).state.connected


@pytest.mark.parametrize("asleep", [False, True])
def test_notifications_between_samples_survive_a_low_gap(logic, asleep):
    h = Handheld(logic).run(1000)
    if asleep:
        h.change(blocked=1)
    # The high and low have already happened by the time the worker runs.
    h.inp.events += 2
    h.now += 100
    h.change(blocked=0)
    assert not h.state.on and h.why == "charger settling"
    assert not h.run(2900).state.on
    assert h.run(200).state.on
    h.change(events=1)                    # one coalesced notification is enough
    assert not h.state.on


def test_wake_cannot_identify_an_event_as_an_old_charger_leaving(logic):
    h = Handheld(logic, charger=1).run(MINUTE)
    h.change(blocked=1)
    h.change(blocked=0, charger=0, events=2)
    assert not h.state.on and h.why == "charger settling"


@pytest.mark.parametrize("interruption", ["blocked", "charger"])
def test_low_battery_only_keeps_an_uninterrupted_picture(logic, interruption):
    h = Handheld(logic)
    h.answers_after = 30
    h.run(500).change(battery=14)
    assert h.state.connected
    h.change(**{interruption: 1}).run(5000).change(**{interruption: 0})
    assert not h.state.on and h.why == "battery low"
    assert h.change(battery=15).run(200).state.connected


def test_sleep_and_shutdown(logic):
    h = Handheld(logic).idle()
    h.answers_after = 30
    h.run(4000)
    h.change(blocked=1)
    assert not h.state.on
    h.on_time = 0
    assert h.run(MINUTE).on_time == 0
    h.change(blocked=0)
    assert h.run(200).state.connected


def test_low_battery_stops_looking_but_keeps_a_picture(logic):
    h = Handheld(logic).idle()
    h.change(battery=14)
    h.on_time = 0
    assert h.run(HOUR).on_time == 0 and h.why == "battery low"
    h = Handheld(logic).idle()
    h.answers_after = 30
    h.run(4000)
    h.change(battery=14)
    assert h.run(MINUTE).state.on
    h.change(battery=5)
    assert not h.state.on


def test_unplugging_and_a_short_dropout(logic):
    h = Handheld(logic).idle()
    h.answers_after = 30
    h.run(4000)
    h.answers_after = None
    h.run(1500)
    assert h.state.on                       # a TV waking up: no gap in the 5 V
    h.answers_after = 30
    assert h.run(1100).state.connected and h.switches <= 2
    h.answers_after = None
    assert not h.run(5000).state.connected
    h.on_time = 0
    assert h.run(HOUR).on_time < 0.08 * HOUR


def test_display_app_and_the_switch(logic):
    h = Handheld(logic).idle()
    h.answers_after = 1500                  # slower than any look
    assert not h.run(5 * MINUTE).state.connected
    h.change(search=1)
    assert h.run(1700).state.connected
    h.change(enabled=0)
    assert not h.state.on and h.why == "switched off"
    h.on_time = 0
    assert h.run(HOUR).on_time == 0


def test_unreadable_values_are_the_safe_ones(logic):
    h = Handheld(logic, charger=1)          # what the module passes when it can't read the charger
    assert h.run(MINUTE).on_time == 0
    h = Handheld(logic)
    h.inp.battery = 0
    assert h.run(MINUTE).on_time == 0
