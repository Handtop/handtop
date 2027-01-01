"""The Calibration page's own parts, without a window."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("gi")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "inputd"))
try:
    from handtop_controls import calibration
except (ImportError, ValueError):               # gi without GTK 3
    pytest.skip("GTK 3 not available", allow_module_level=True)
sticks = calibration.sticks


@pytest.fixture(autouse=True)
def dirs(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))


def test_request_carries_its_phase(tmp_path):
    r = calibration.Request(str(tmp_path))
    assert Path(r.want).read_text().split() == [r.id, "show"]
    r.set_phase("roll")
    req, phase, renewed = Path(r.want).read_text().split()
    assert (req, phase) == (r.id, "roll") and float(renewed) <= calibration.config.trial_clock()
    r.close()
    assert not os.path.exists(r.want)


def test_trial_keep_and_reset():
    shapes = {"left": sticks.Shape([2500] * 32)}
    calibration.start_trial(shapes)
    assert sticks.load()[0] and not sticks.saved()
    calibration.save(shapes)
    assert sticks.saved() and not os.path.exists(sticks.trial_path())
    calibration.start_trial({})
    assert not sticks.load()[0] and sticks.saved()
    calibration.save({})
    calibration.save({})
    assert not sticks.saved() and sticks.load() == ({}, None)


def test_shapes_shown():
    assert sticks.unevenness(calibration.before([2700] * 32)) > 20      # a square
    t = calibration.Trace()
    t.add(0.1, 0.1)
    assert not t.points
    for x, y in sticks.edge([1.0] * 32):
        t.add(x * 0.9, y * 0.9)
        t.add(x, y)
    assert t.full() and sticks.unevenness(t.outline()) < 1e-6


@pytest.fixture
def page(tmp_path, monkeypatch):
    p = calibration.CalibrationMixin()
    p.win = SimpleNamespace(is_active=lambda: True)
    p.cal_req = calibration.Request(str(tmp_path))
    p.cal_drawn, p.cal_data, p.cal_timers = None, None, []
    p.sticks = 1
    p.cal_view, p._cal_show = Mock(), Mock()
    p.clock = 10
    monkeypatch.setattr(calibration.config, "trial_clock", lambda: p.clock)
    monkeypatch.setattr(calibration.GLib, "timeout_add", lambda *args: 1, raising=False)
    monkeypatch.setattr(calibration.GLib, "source_remove", lambda *args: None, raising=False)
    return p


def answer(p, phase, **data):
    Path(p.cal_req.feed).write_text(json.dumps(dict(id=p.cal_req.id, phase=phase, renewed=p.clock, **data)))
    p._cal_read()


def test_roll_prompt_waits_for_this_recenter(page):
    p = page
    p._cal_start()
    old = p.cal_req.id
    p._cal_undo()
    p._cal_start()
    assert p.cal_req.id != old
    p.clock += calibration.HANDS_OFF_SECONDS
    p._cal_read()
    assert p.cal_state == p.cal_req.phase == "centre"
    Path(p.cal_req.feed).write_text(json.dumps(dict(id=old, phase="centre", renewed=p.clock)))
    p._cal_read()
    assert p.cal_state == "centre"
    answer(p, "centre")
    assert p.cal_req.phase == p.cal_state == "roll"


def test_a_push_during_the_recenter_starts_the_countdown_again(page):
    p = page
    p._cal_start()
    first = p.cal_req.id
    p.clock += calibration.HANDS_OFF_SECONDS
    p._cal_read()
    answer(p, "stopped", moved=True)
    assert p.cal_state == "centre" and p.cal_req.phase == "prepare" and p.cal_req.id != first
    assert "a stick moved" in p.cal_again
    p.clock += calibration.HANDS_OFF_SECONDS
    p._cal_read()
    answer(p, "centre", moved=False)
    assert p.cal_state == "roll"


@pytest.mark.parametrize("reason", ["timeout", "failed", "focus"])
def test_interrupted_measurement_restores_controls(page, reason):
    p = page
    p._cal_start()
    if reason == "timeout":
        p.clock += 10
    elif reason == "focus":
        p.win.is_active = lambda: False
    else:
        answer(p, "stopped")
    p._cal_read()
    assert p.cal_state == "idle" and p.cal_req.phase == "show"


def test_real_edge_beyond_measured_reach_undoes_trial_before_keep(page):
    p = page
    p.cal_reach = {"left": [2000] * sticks.BINS}
    p._cal_measured()
    for x, y in sticks.edge([1] * sticks.BINS):
        answer(p, "show", now={"lx": x, "ly": y}, raw={"lx": 2800*x, "ly": 2800*y})
        if p.cal_state == "idle":
            break
    assert p.cal_state == "idle" and not os.path.exists(sticks.trial_path())


def test_previous_driver_has_its_own_instructions(page, monkeypatch):
    p = page
    p.cal_data, p.cal_state, p.cal_until, p.cal_reach = {"wide": False}, "idle", 0, {}
    p.cfg = SimpleNamespace(app_settings=True)
    p.cal_buttons = {"start": Mock()}
    p.cal_text, p.cal_note = Mock(), Mock()
    monkeypatch.setattr(os.path, "isfile", lambda path: "updates/handtop-recovery" in path)
    monkeypatch.setattr(os, "uname", lambda: SimpleNamespace(release="test"), raising=False)
    calibration.CalibrationMixin._cal_show(p)
    note = p.cal_note.set_text.call_args.args[0]
    assert "joypad=current" in note and "recovery.txt" in note


def test_no_roll_from_a_stale_confirmation(page):
    p = page
    p._cal_start()
    p.clock += calibration.HANDS_OFF_SECONDS
    p._cal_read()
    p.clock += 2.5
    Path(p.cal_req.feed).write_text(json.dumps(dict(id=p.cal_req.id, phase="centre", renewed=p.clock - 2.5)))
    p._cal_read()
    assert p.cal_state != "roll"


def test_normal_variation_can_be_kept(page):
    p = page
    p.sticks = 2
    p.cal_reach = {"left": [2400] * sticks.BINS, "right": [2760] * sticks.BINS}
    p._cal_measured()
    for x, y in sticks.edge([1] * sticks.BINS):
        answer(p, "show", now={"lx": x, "ly": y, "rx": x, "ry": y},
               raw={"lx": 2700*x, "ly": 2700*y, "rx": 2500*x, "ry": 2500*y})
    assert p.cal_state == "trial"
    p._cal_keep()
    assert set(sticks.saved()) == {"left", "right"}
