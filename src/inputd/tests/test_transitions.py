"""Changes of state with the same fake devices and main loop as test_daemon."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_daemon import A, E, FakeGamepad, GLib, _dropped_gamepad, _out_daemon, daemon  # noqa: E402


def test_macro_unwinds_each_hold_and_ignores_other_owners(monkeypatch, tmp_path):
    d, macros, timers = _out_daemon(monkeypatch, tmp_path)
    d._run([("key", "KEY_LEFTCTRL", True), ("mouse", "right", True)])
    macros.save("Overlap", [("up", "KEY_LEFTCTRL"), ("release", "right"),
                            ("down", "KEY_W"), ("down", "KEY_W"),
                            ("press", "left"), ("press", "left"), ("wait", 1)])
    d._macro_toggle("Overlap")
    timers[-1][1]()
    assert d._owned() == {"KEY_LEFTCTRL": 1, "BTN_RIGHT": 1}
    assert d.keyboard.events == [(E.KEY_LEFTCTRL, 1), (E.KEY_W, 1), (E.KEY_W, 0)]
    assert d.mouse.events == [(E.BTN_RIGHT, 1), (E.BTN_LEFT, 1), (E.BTN_LEFT, 0)]


def button_test(monkeypatch, tmp_path):
    d, macros, timers = _out_daemon(monkeypatch, tmp_path)
    monkeypatch.setattr(daemon, "runtime_flag", lambda name: str(tmp_path / name))
    boot = [10.0]
    monkeypatch.setattr(daemon.config, "trial_clock", lambda: boot[0])
    d.test_id = d.test_written = None
    d.test_since = 0
    (tmp_path / daemon.TEST_WANT).write_text("1 10.0\n")
    return d, macros, timers, boot


def test_button_test_stops_playback_before_answering(monkeypatch, tmp_path):
    d, macros, timers, _ = button_test(monkeypatch, tmp_path)
    macros.save("Later", [("down", "KEY_LEFTCTRL"), ("wait", 3), ("click", "left")])
    d._macro_toggle("Later")
    d._test_check(0)
    assert d.core.testing and not d.macro and not d._owned()
    d._test_write(0)
    assert json.loads((tmp_path / daemon.TEST_FEED).read_text())["at"] == 10.0
    timers[0][1]()
    assert not d.mouse.events


@pytest.mark.parametrize("refresh_first", [True, False])
def test_button_test_cannot_restart_after_sleep(monkeypatch, tmp_path, refresh_first):
    d, _, _, boot = button_test(monkeypatch, tmp_path)
    d._test_check(0)
    assert d.core.testing
    boot[0] += 5
    if not refresh_first:
        d._test_check(0.1)
        assert not d.core.testing
    want = tmp_path / daemon.TEST_WANT
    want.write_text("1 15.0\n")
    d._test_check(0.2)
    d._test_check(0.3)
    assert not d.core.testing
    want.write_text("2 15.0\n")
    d._test_check(0.4)
    assert d.core.testing


def test_button_test_never_replays_an_older_request(monkeypatch, tmp_path):
    d, _, _, _ = button_test(monkeypatch, tmp_path)
    want = tmp_path / daemon.TEST_WANT
    for ident in (1, 2):
        want.write_text(f"{ident} 10.0\n")
        d._test_check(0)
        assert d.core.testing
        want.unlink()
        d._test_check(0)
    want.write_text("1 10.0\n")
    d._test_check(0)
    assert not d.core.testing


def test_button_test_loses_old_answer_on_write_failure(monkeypatch, tmp_path):
    d, _, _, _ = button_test(monkeypatch, tmp_path)
    d._test_check(0)
    d._test_write(0)
    feed = tmp_path / daemon.TEST_FEED
    assert feed.exists()
    (tmp_path / (daemon.TEST_FEED + ".tmp")).mkdir()
    d.core.button("a", True, 0.1)
    d._test_write(0.1)
    assert not d.core.testing and not feed.exists()


def fake_signals(monkeypatch):
    early, handlers = {}, {}
    signals = SimpleNamespace(SIGTERM=15, SIGINT=2, SIGHUP=1, SIGUSR1=10, SIGUSR2=12,
                              signal=early.__setitem__, Signals=lambda n: SimpleNamespace(name=str(n)))
    monkeypatch.setattr(daemon, "signal", signals)
    def add(priority, sig, fn, *args):
        handlers[sig] = lambda: fn(*args)
        return len(handlers)
    monkeypatch.setattr(GLib, "unix_signal_add", add, raising=False)
    monkeypatch.setattr(daemon, "set_flag", lambda *a: None)
    monkeypatch.setattr(daemon, "single_instance", lambda: SimpleNamespace(close=lambda: None))
    return early, handlers


def test_repeated_stop_during_upload_and_cleanup(monkeypatch, tmp_path):
    early, _ = fake_signals(monkeypatch)
    monkeypatch.setattr(daemon, "HEARTBEAT", str(tmp_path / "missing"))
    dev = FakeGamepad()
    def setup(d):
        d.devices, d.gamepad = [dev], dev
        # A stop between the upload and saving its id must not unwind the stack.
        effect = dev.upload_effect(object())
        early[15](15, None)
        d.haptic_id = effect
        dev.write = lambda *a: early[15](15, None)
    monkeypatch.setattr(daemon.Daemon, "__init__", setup)
    monkeypatch.setattr(daemon.Daemon, "run", lambda d: pytest.fail("ran after stop"))
    daemon.main()
    assert dev.erased == [41] and dev.closed


def test_heartbeat_error_still_releases_effects(monkeypatch, tmp_path):
    monkeypatch.setattr(daemon, "set_flag", lambda *a: None)
    monkeypatch.setattr(daemon, "HEARTBEAT", str(tmp_path))  # unlink of a directory fails
    d = daemon.Daemon.__new__(daemon.Daemon)
    dev = FakeGamepad()
    d.gamepad, d.devices, d.haptic_id = dev, [dev], 41
    d.cleanup()
    d.cleanup()
    assert dev.motor_events == [(E.EV_FF, 41, 0), ("erase", 41)] and dev.closed


def test_signals_guard_setup_heartbeat_and_teardown(monkeypatch, tmp_path):
    _, handlers = fake_signals(monkeypatch)
    monkeypatch.setattr(daemon, "HEARTBEAT", str(tmp_path / "alive"))
    def setup(d):
        assert {10, 12} <= handlers.keys()
    def heartbeat(d):
        assert {1, 2, 10, 12, 15} <= handlers.keys()
    def run():
        assert handlers[15]() and handlers[15]()
    monkeypatch.setattr(GLib, "MainLoop", lambda: SimpleNamespace(run=run, quit=lambda: None), raising=False)
    monkeypatch.setattr(daemon.Daemon, "__init__", setup)
    monkeypatch.setattr(daemon.Daemon, "_heartbeat", heartbeat)
    monkeypatch.setattr(daemon.Daemon, "_watch_sleep", lambda d: None, raising=False)
    daemon.main()


def test_sleep_cancels_playback_and_resamples_surviving_devices(monkeypatch, tmp_path):
    d, macros, timers = _out_daemon(monkeypatch, tmp_path)
    d.core = daemon.Core({"stick_left": "wasd"})
    d.core.axis("lx", 1, 0)
    d._run(d.core.tick(0))
    d.gamepad = _dropped_gamepad([], active=[A], axes={E.ABS_X: 0})
    d.devices, d.lid, d.dropped = [d.gamepad], None, set()
    d.absinfo = {E.ABS_X: SimpleNamespace(min=-100, max=100)}
    d.axis_offset, d.hw = {}, {}
    d.test_id = None
    macros.save("Later", [("press", "left"), ("wait", 3), ("click", "right")])
    d._macro_toggle("Later")
    assert d._owned() == {"KEY_D": 1, "BTN_LEFT": 1}
    d._prepare_for_sleep(True)
    assert not d._owned() and not d.macro
    assert d.keyboard.events[-1] == (E.KEY_D, 0)
    d._prepare_for_sleep(False)
    timers[0][1]()
    assert d.core.axes["lx"] == 0 and d.core.tick(0.1) == []
    assert "a" in d.core.held and d.core.button("a", False, 0.2) == []
    assert d.mouse.events == [(E.BTN_LEFT, 1), (E.BTN_LEFT, 0)]
    assert d.core.button("a", True, 0.3) == [("mouse", "left", True)]


def test_sleep_preserves_gamepad_mode_but_releases_outputs():
    c = daemon.Core()
    c.request_gamepad(combo_exit=True, f_buttons=True)
    c.axis("lx", 1, 0)
    for name in ("b", "l2", "up", "f", "select"):
        c.button(name, True, 0)
    out = c.suspend()
    assert c.mode == "gamepad" and c.combo_exit and c.f_buttons
    assert ("pad_key", "BTN_A", 0) in out and ("pad_key", "KEY_RECORD", 0) in out
    for axis in ("ABS_Z", "ABS_HAT0Y", "ABS_X"):
        assert ("pad_abs", axis, 0) in out
    assert not c.held and not c.capture_down


def test_wake_does_not_turn_a_held_start_into_a_mode_switch():
    c = daemon.Core()
    c.request_gamepad()
    c.suspend()
    c.resuming = True
    c.button("start", True, 1)
    c.resuming = False
    assert c.tick(2.1) == [] and c.mode == "gamepad"
    assert c.button("start", False, 3) == []
    c.button("start", True, 4)
    assert ("mode", "desktop") in c.tick(5.1)


def test_sleep_watch_and_missing_resume(monkeypatch, tmp_path):
    d, _, _ = _out_daemon(monkeypatch, tmp_path)
    d.devices, d.test_id, d.lid, d.dropped = [], None, None, set()
    calls = []
    bus = SimpleNamespace(set_exit_on_close=calls.append, signal_subscribe=lambda *args: calls.append(args))
    gio = SimpleNamespace(bus_get=lambda kind, cancel, cb: cb(None, None),
                          bus_get_finish=lambda result: bus, BusType=SimpleNamespace(SYSTEM=1),
                          DBusSignalFlags=SimpleNamespace(NONE=0))
    monkeypatch.setitem(sys.modules, "gi.repository", SimpleNamespace(Gio=gio))
    d._watch_sleep()
    assert calls[0] is False and calls[1][2] == "PrepareForSleep"
    callback = calls[1][-1]
    callback(bus, None, None, None, None, SimpleNamespace(unpack=lambda: (True,)))
    d._tick_body = lambda: calls.append("awake") or True
    assert d._tick() and calls[-1] != "awake"
    monkeypatch.setattr(daemon, "time", SimpleNamespace(monotonic=lambda: 1e12))
    assert d._tick() and calls[-1] == "awake"


def test_missing_sleep_support_keeps_the_input_loop(monkeypatch, tmp_path):
    d, _, _ = _out_daemon(monkeypatch, tmp_path)
    monkeypatch.setitem(sys.modules, "gi.repository", SimpleNamespace())
    d._watch_sleep()
    assert d.sleep_until is None


def test_wake_ignores_queued_presses_before_sampling(monkeypatch, tmp_path):
    d, _, _ = _out_daemon(monkeypatch, tmp_path)
    dev = _dropped_gamepad([])
    batches = iter([[], [SimpleNamespace(type=E.EV_KEY, code=A, value=1)],
                    [SimpleNamespace(type=E.EV_KEY, code=A, value=1)], []])
    dev.read = lambda: next(batches, [])
    d.devices, d.lid, d.gamepad, d.dropped = [dev], None, None, set()
    d.test_id = None
    d._prepare_for_sleep(True)
    d._on_device(3, GLib.IO_IN, dev)
    d._prepare_for_sleep(False)
    d._on_device(3, GLib.IO_IN, dev)
    assert not d.mouse.events and not d.core.held
