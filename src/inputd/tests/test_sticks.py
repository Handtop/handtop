"""Stick calibration: the arithmetic, the files, and the input daemon applying them."""
import json
import math
import os
import sys
import time
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_daemon import (A, E, GLib, FakeGamepad, _dropped_gamepad, _ev, _external_socket,  # noqa: E402
                         daemon, pad_env)

sticks, config = daemon.sticks, daemon.sticks.config
WIDE = types.SimpleNamespace(min=-3000, max=3000)
CUT = types.SimpleNamespace(min=-1800, max=1800)


@pytest.fixture(autouse=True)
def files(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    (tmp_path / "cfg" / "rg35xxh" / "controls").mkdir(parents=True)
    (tmp_path / "serial").write_bytes(b"0123456789abcdef\0")
    monkeypatch.setattr(sticks, "SERIAL", str(tmp_path / "serial"))
    monkeypatch.setattr(daemon, "runtime_flag", lambda name: str(tmp_path / name))
    return tmp_path


def uneven(a):
    return 2500 * (1 + 0.06 * math.cos(2 * a + 0.5))


def roll(turns, reach=uneven, step=0.07):
    for i in range(int(turns * math.tau / step)):
        a = i * step
        yield reach(a) * math.cos(a), reach(a) * math.sin(a)


def test_measured_edge_becomes_a_circle():
    r = sticks.Recorder()
    for x, y in roll(1.02):
        r.add(x, y)
    assert not r.done() and set(r.progress()) == {1, 2}      # the start was passed twice
    for x, y in roll(1.1):
        r.add(x, y)
    assert r.done()
    shape = sticks.Shape(r.reach())
    points = [shape.apply(x, y) for x, y in roll(1)]
    assert sticks.unevenness(points) < 0.5
    assert sticks.unevenness([sticks.plain(x, y) for x, y in roll(1)]) > 15
    x, y = shape.apply(1000, 1000)                      # the direction stays, half a push is about half
    assert x == pytest.approx(y) and 0.5 < math.hypot(x, y) < 0.65
    assert shape.apply(0, 0) == (0.0, 0.0)
    assert math.hypot(*shape.apply(9000, 10)) == pytest.approx(1)


def test_a_stick_that_is_not_at_its_edge_does_not_count():
    r = sticks.Recorder()
    for x, y in roll(3, lambda a: 600):                 # stirring near the centre
        r.add(x, y)
    assert set(r.progress()) == {0} and not r.done()
    for x, y in roll(3, lambda a: 1200 if 1 < a % math.tau < 2 else 2500):    # one side not pushed out
        r.add(x, y)
    assert not r.done() and 0 in r.progress() and 2 in r.progress()
    for bad in ([2500] * 31, [2500] * 31 + [10], [2500] * 31 + [float("nan")], [9000] * 32):
        with pytest.raises(ValueError):
            sticks.Shape(bad)


def write(path, shapes, expires=None):
    with open(path, "w") as f:
        f.write(sticks.to_json(shapes, expires))


def test_files_trial_and_another_handheld(files, monkeypatch):
    a, b = sticks.Shape([2400] * 32), sticks.Shape([2600] * 32)
    assert sticks.load() == ({}, None)
    write(sticks.path(), {"left": a})
    assert "0123456789abcdef" not in open(sticks.path()).read()
    shapes, until = sticks.load()
    assert shapes["left"].reach == a.reach and "right" not in shapes and until is None
    write(sticks.trial_path(), {"left": b}, 100)
    assert sticks.load(now=90)[0]["left"].reach == b.reach and sticks.saved()["left"].reach == a.reach
    assert sticks.load(now=100)[0]["left"].reach == a.reach and not os.path.exists(sticks.trial_path())
    write(sticks.trial_path(), {}, 100)                  # trying it without a calibration
    assert sticks.load(now=90) == ({}, 100)
    write(sticks.trial_path(), {}, 1e9)                  # a claim to run for ever
    assert sticks.load(now=90)[0]
    (files / "serial").write_bytes(b"another\0")         # the card in another handheld
    assert sticks.load(now=90) == ({}, None) and os.path.exists(sticks.path())
    (files / "serial").write_bytes(b"0123456789abcdef\0")
    for bad in ("", "[]", '{"version": 2}', json.dumps({"version": 1, "unit": sticks.unit(), "sticks": {"left": [1]}}),
                json.dumps({"version": 1, "unit": sticks.unit(), "sticks": 7})):
        with open(sticks.path(), "w") as f:
            f.write(bad)
        assert sticks.load() == ({}, None)


def make(info=WIDE):
    d = daemon.Daemon.__new__(daemon.Daemon)
    d.core = daemon.Core()
    d.absinfo = dict.fromkeys(daemon.HW_AXES, info)
    d.axis_offset, d.hw, d.app_settings = {}, {}, True
    d.gamepad, d.dropped, d.lid = FakeGamepad(), set(), None
    d._run = lambda actions: None
    return d


def report(d, *axes):
    events = [_ev(E.EV_ABS, code, value) for code, value in axes]
    d.gamepad.read = lambda: events + [_ev(E.EV_SYN, E.SYN_REPORT)]
    assert d._on_device_events(GLib.IO_IN, d.gamepad)


def push(d, x, y):
    report(d, (E.ABS_X, x), (E.ABS_Y, y))
    return d.core.axes["lx"], d.core.axes["ly"]


def test_without_a_calibration_the_new_driver_feels_like_the_old_one():
    old, new = make(CUT), make(WIDE)
    for x, y in ((0, 0), (450, -900), (1799, 5), (1800, 1800)):
        assert push(old, x, y) == push(new, x, y) == (x / 1800, y / 1800)
    assert push(new, 2500, -2100) == (1.0, -1.0)
    assert sticks.nominal(types.SimpleNamespace(min=-32768, max=32767)) == 32767.5


def test_the_daemon_applies_a_calibration_in_every_mode():
    d = make()
    write(sticks.path(), {"left": sticks.Shape([2500] * 32)})
    push(d, 2500, 0)
    d._calib_reload(0)
    assert d.core.axes["lx"] == 1.0
    lx, ly = push(d, 1768, 1768)                        # 45 degrees, at the edge
    assert lx == pytest.approx(ly) == pytest.approx(0.7071, abs=1e-3)
    d.hw = {"invert_ly": True}
    assert push(d, 0, 1225)[1] == pytest.approx(-0.5, abs=1e-3)
    d.axis_offset = {E.ABS_Y: 100}
    assert push(d, 0, 1325)[1] == pytest.approx(-0.5, abs=1e-3)
    report(d, (E.ABS_RX, 1800))                      # the other stick has none
    assert d.core.axes["rx"] == 1.0
    sent = []
    d._run = sent.extend
    d.core.request_gamepad()
    d.axis_offset, d.hw = {}, {}
    push(d, -1225, 0)
    assert ("pad_abs", "ABS_X", pytest.approx(-16384, abs=20)) in sent


def test_calibration_is_not_used_in_rescue_mode_or_with_the_old_driver():
    write(sticks.path(), {"left": sticks.Shape([2500] * 32)})
    d = make(CUT)
    d._calib_reload(0)
    assert not d.shapes
    d = make()
    d._calib_reload(0)
    assert d.shapes
    d.app_settings = False
    d._calib_reload(0)
    assert not d.shapes


def test_the_calibration_page_measures_with_the_sticks_standing_still(files):
    d = make()
    want, feed = files / daemon.CALIB_WANT, files / daemon.CALIB_FEED
    want.write_text("7 roll\n")
    push(d, 900, 0)
    d._calib_check(0)
    assert d.core.axes["lx"] == 0.0
    for x, y in roll(2.2):
        assert push(d, round(x), round(y)) == (0.0, 0.0)
    d._calib_write()
    data = json.loads(feed.read_text())
    assert data["id"] == "7" and data["wide"] and len(data["reach"]["left"]) == 32 and "right" not in data["reach"]
    assert set(data["progress"]["left"]) == {2} and set(data["progress"]["right"]) == {0}
    push(d, 900, 0)
    want.write_text("7 show\n")
    d._calib_check(1)
    assert d.core.axes["lx"] == 0.5 and not d.calib_rec          # the stick works again at once
    want.write_text("7 roll\n")
    d._calib_check(2)
    old = time.time() - 5                               # the app is gone while they stand still
    os.utime(want, (old, old))
    d._calib_check(3)
    assert d.core.axes["lx"] == 0.5 and d.calib_id is None and not feed.exists()


def test_bad_files_cannot_take_down_input_or_the_other_stick(files):
    file = files / sticks.TRIAL
    file.write_text("[" * 3000 + "]" * 3000)
    assert sticks.load() == ({}, None)
    good = sticks.Shape([2600] * 32)
    data = json.loads(sticks.to_json({"right": good}, 100))
    file.write_text(json.dumps(data).replace('"right":', '"left": [' + '9' * 5000 + '], "right":'))
    assert "right" in sticks.load(now=90)[0]
    for bad in ([10**400] + [2400] * 31, ["2400"] * 32, {"2400": 1}):
        data["sticks"]["left"] = bad
        file.write_text(json.dumps(data))
        shapes, end = sticks.load(now=90)
        assert list(shapes) == ["right"] and shapes["right"].reach == good.reach and end == 100


def test_calibration_matches_driver_and_available_serial(files):
    data = json.loads(sticks.to_json({"left": sticks.Shape([2400] * 32)}))
    with open(sticks.path(), "w") as f:
        json.dump(dict(data, range=1800), f)
    assert not sticks.saved()
    with open(sticks.path(), "w") as f:
        json.dump(data, f)
    (files / "serial").unlink()
    assert sticks.saved()["left"].reach == [2400] * 32
    write(sticks.path(), {"left": sticks.Shape([2500] * 32)})
    (files / "serial").write_bytes(b"0123456789abcdef")
    assert sticks.saved()["left"].reach == [2500] * 32


def test_rescue_and_narrow_axes_skip_the_files(monkeypatch):
    monkeypatch.setattr(sticks, "stamp", lambda: pytest.fail("touched calibration"))
    d = make()
    d.app_settings = False
    d._calib_reload(0)
    make(CUT)._calib_reload(0)


def test_saved_shape_applies_to_first_report(pad_env, monkeypatch):
    write(sticks.path(), {"left": sticks.Shape([2500] * 32)})
    setup = daemon.Daemon._setup_gamepad

    def wide(d):
        setup(d)
        d.absinfo = dict.fromkeys(d.absinfo, WIDE)

    monkeypatch.setattr(daemon.Daemon, "_setup_gamepad", wide)
    d = pad_env.start()
    assert push(d, 1225, 0)[0] == pytest.approx(0.5)


def test_undo_during_load_is_seen_at_next_check(monkeypatch):
    write(sticks.trial_path(), {"right": sticks.Shape([2600] * 32)}, config.trial_clock() + 30)
    load = sticks.load

    def concurrent_undo():
        result = load()
        sticks.cancel_trial()
        return result

    monkeypatch.setattr(sticks, "load", concurrent_undo)
    d = make()
    d._calib_reload(0)
    d._calib_reload(0.1)
    assert not d.shapes and d.calib_until is None


def test_short_or_inconsistent_turns_need_more_travel():
    recorder = sticks.Recorder()
    for turn, radius in enumerate((1200, 1200, 2800, 2800)):
        for x, y in sticks.edge([radius] * sticks.BINS):
            recorder.add(x, y)
        assert recorder.done() == (turn == 3)
    for radius in (2200, 2600):
        recorder = sticks.Recorder()
        for x, y in roll(2.1, lambda a: radius * (1 + 0.15 * math.cos(a))):
            recorder.add(x, y)
        assert recorder.done()


def test_axes_wait_for_report_even_across_reads_and_resync():
    d = make()
    d.gamepad = dev = _dropped_gamepad([], axes={E.ABS_X: 2500})
    d.calib_phase = "roll"
    samples = []
    d.calib_rec = {"left": types.SimpleNamespace(add=lambda x, y: samples.append((x, y)))}

    def read(*events):
        dev.read = lambda: events
        assert d._on_device_events(GLib.IO_IN, dev)

    end = _ev(E.EV_SYN, E.SYN_REPORT)
    read(_ev(E.EV_ABS, E.ABS_X, 1700))
    assert not samples and not d.stick_raw
    read(_ev(E.EV_ABS, E.ABS_Y, 1800), end)
    read(_ev(E.EV_ABS, E.ABS_X, -2200), _ev(E.EV_SYN, E.SYN_DROPPED), end, end)
    assert samples == [(1700, 1800), (2500, 0)]


def test_local_pad_publishes_one_pair(pad_env):
    d = pad_env.start()
    d.shapes = {"left": sticks.Shape([2500] * 32)}
    d._run(d.core.request_gamepad())
    d.pad.events.clear()
    push(d, 1700, 1800)
    assert [e[:2] for e in d.pad.events] == [(E.EV_ABS, E.ABS_X), (E.EV_ABS, E.ABS_Y), (E.EV_SYN, E.SYN_REPORT)]


def reopen(d, monkeypatch):
    dev = FakeGamepad()
    dev.fd = d.gamepad.fd
    caps = d.gamepad.capabilities()
    dev.capabilities = lambda: {**caps, E.EV_KEY: [A]}
    dev.active_keys = lambda: []
    dev.absinfo = d.gamepad.absinfo
    monkeypatch.setattr(daemon.evdev, "InputDevice", lambda path: dev)
    return dev


@pytest.mark.parametrize("failure", ["setup", "watch", "keys", "sample"])
def test_recenter_restarts_on_incomplete_reopen(pad_env, monkeypatch, failure):
    d = pad_env.start()
    dev = reopen(d, monkeypatch)
    monkeypatch.setattr(GLib, "idle", [])

    def fail(*args):
        raise OSError("pad gone")

    if failure == "watch":
        monkeypatch.setattr(GLib, "io_add_watch", lambda *args: 0)
    else:
        setattr(dev, {"setup": "capabilities", "keys": "active_keys", "sample": "absinfo"}[failure], fail)
    assert not d._recenter()
    assert GLib.idle == [d._quit]
    d.cleanup()
    assert dev.closed


def test_recenter_recovers_button_release_during_reopen(pad_env, monkeypatch):
    d = pad_env.start()
    dev = reopen(d, monkeypatch)
    d._run(d.core.button("a", True, 1))
    assert d._recenter() and d.watches[dev.fd] in pad_env.watches
    assert "a" not in d.core.held


def test_a_push_during_the_recenter_is_told_and_measured_again(files, monkeypatch):
    d = make()
    want, feed = files / daemon.CALIB_WANT, files / daemon.CALIB_FEED
    calls = []
    monkeypatch.setattr(config, "trial_clock", lambda: 5)

    def recenter():
        calls.append(d.calib_phase)
        d.calib_moved = d.calib_phase == "centre" and len(calls) == 1
        return True
    d._recenter = recenter
    for text in ("7 prepare 5", "7 centre 5"):
        want.write_text(text)
        d._calib_check(1)
    d._calib_write()
    assert {k: json.loads(feed.read_text())[k] for k in ("phase", "moved")} == {"phase": "stopped", "moved": True}
    want.write_text("7 show")                       # given up: the bad centre doesn't stay
    d._calib_check(2)
    d._calib_check(3)
    assert calls == ["centre", "show"] and not d.calib_moved


@pytest.mark.parametrize("success", [True, False])
def test_only_confirm_the_requested_recenter_after_sampling(files, monkeypatch, success):
    d = make()
    want, feed = files / daemon.CALIB_WANT, files / daemon.CALIB_FEED
    calls = []
    monkeypatch.setattr(config, "trial_clock", lambda: 5)
    d._recenter = lambda: calls.append(True) or success
    want.write_text("7 prepare 5")
    d._calib_check(1)
    d._calib_write()
    assert push(d, 1500, 0) == (0, 0) and not calls
    want.write_text("7 centre 5")
    d._calib_check(2)
    d._calib_check(2.1)
    d._calib_write()
    assert calls == [True]
    assert json.loads(feed.read_text())["phase"] == ("centre" if success else "stopped")


@pytest.mark.parametrize("stop", ["mode", "select", "expired", "limit"])
def test_roll_cannot_keep_or_retake_the_pointer(files, monkeypatch, stop):
    d = make()
    want = files / daemon.CALIB_WANT
    clock = [1]
    monkeypatch.setattr(config, "trial_clock", lambda: clock[0])
    want.write_text("7 roll")
    d._calib_check(1)
    assert push(d, 1800, 0) == (0, 0)
    if stop == "mode":
        d.core.request_gamepad()
    elif stop == "select":
        d.core.button("select", True, 1)
    elif stop == "expired":
        os.utime(want, (time.time() + 3600,) * 2)
        clock[0] += 4
    else:
        clock[0] += 180
        want.write_text("7 roll")
    d._calib_check(3)
    assert d.core.axes["lx"] == 1 and "ls_" in d.core.stick_wait
    d.core.mode = "desktop"
    d.core.held.clear()
    want.write_text("7 roll")
    d._calib_check(4)
    assert push(d, 1800, 0) == (1, 0)


def test_measurement_needs_live_reports_and_a_fresh_request(files, monkeypatch):
    d = make()
    want = files / daemon.CALIB_WANT
    clock = [1]
    monkeypatch.setattr(config, "trial_clock", lambda: clock[0])
    d._recenter = lambda: True
    for phase in ("prepare", "centre", "roll"):
        want.write_text("8 " + phase + " 1")
        d._calib_check(1)
        assert d.calib_phase == phase
    push(d, 2300, 0)
    d._sticks_refresh(1)
    assert d.calib_rec["left"].passes[0] == [2300]
    clock[0] += 3
    d._calib_check(1)
    assert d.core.axes["lx"] == 1
    for phase in ("roll", "centre"):
        want.write_text("8 " + phase + " 4")
        d._calib_check(1)
        assert d.calib_phase == "stopped"
        restarted = make()
        restarted._recenter = lambda: pytest.fail("late re-centre")
        restarted._calib_check(1)
        assert restarted.calib_phase == "stopped"


def test_end_of_roll_waits_for_release_before_direction_actions(files):
    d = make()
    d.core.s["stick_left"] = "actions"
    d.core.bind["ls_right"] = "mode_gamepad"
    want = files / daemon.CALIB_WANT
    want.write_text("8 roll")
    d._calib_check(0)
    push(d, 2500, 0)
    want.write_text("8 show")
    d._calib_check(0.1)
    d.core.tick(0.11)
    assert d.core.mode == "desktop" and "ls_right" not in d.core.held
    push(d, 0, 0)
    d.core.tick(0.12)
    push(d, 2500, 0)
    d.core.tick(0.13)
    assert d.core.mode == "gamepad"


def test_external_pad_receives_just_the_final_axes(pad_env, monkeypatch):
    d = pad_env.start()
    sock = _external_socket(monkeypatch)
    d._request_bt()
    sock.sent.clear()
    d.shapes = {"left": sticks.Shape([2500] * 32)}
    report(d, (E.ABS_Y, 1800), (E.ABS_X, 1700))
    assert sock.sent == [(E.EV_ABS, code, round(d.core.axes[name] * 32767))
                         for code, name in ((E.ABS_X, "lx"), (E.ABS_Y, "ly"))]
