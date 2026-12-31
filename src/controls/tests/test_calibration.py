"""The Calibration page's own parts, without a window."""
import os
import sys
from pathlib import Path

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
    assert Path(r.want).read_text().split() == [r.id, "roll"]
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
