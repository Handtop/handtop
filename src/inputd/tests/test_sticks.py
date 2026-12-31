"""Stick calibration: the arithmetic, the files, and the input daemon applying them."""
import json
import math
import os
import sys
import time
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_daemon import E, daemon  # noqa: E402  (evdev and GLib replaced by fakes)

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
    d._run = lambda actions: None
    return d


def push(d, x, y):
    d._stick_in(E.ABS_X, x, 0)
    d._stick_in(E.ABS_Y, y, 0)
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
    d._stick_in(E.ABS_RX, 1800, 0)                      # the other stick has none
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
