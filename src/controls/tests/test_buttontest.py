"""The button test: the request file, the line under the drawing and the drawing itself."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from handtop_controls import art, buttons, buttontest  # noqa: E402


def test_request_ignores_answers_to_another_test(tmp_path):
    now = [0.0]
    r = buttontest.Request(str(tmp_path), clock=lambda: now[0])
    want, feed = tmp_path / buttontest.WANT, tmp_path / buttontest.FEED
    assert want.read_text().split() == [r.id, "0.0"]
    assert r.read() is None
    for bad in ("", "{", "[]", json.dumps({"id": "older", "held": ["a"]})):
        feed.write_text(bad)
        assert r.read() is None
    now[0] = 1.5
    feed.write_text(json.dumps({"id": r.id, "at": 1.5, "held": ["a"]}) + "\n")
    assert r.read()["held"] == ["a"]
    now[0] = 3.4
    assert not r.silent()
    now[0] = 3.6
    assert r.silent()
    r.close()
    r.close()
    assert not want.exists()


def test_old_answer_cannot_keep_a_test_alive(tmp_path):
    now = [10.0]
    r = buttontest.Request(str(tmp_path), clock=lambda: now[0])
    feed = tmp_path / buttontest.FEED
    for stamp in (None, 7, 11, "oops"):
        feed.write_text(json.dumps({"id": r.id, "at": stamp}))
        assert r.read() is None
    feed.write_text(json.dumps({"id": r.id, "at": 10.0}))
    assert r.read() is not None
    now[0] = 11.9
    r.read()
    now[0] = 12.1
    assert r.read() is None and r.silent()


def test_line_names_the_buttons():
    line = buttontest.line
    assert line({}) == ("Press a button: it stays marked", "Hold Start or Select to stop")
    assert line({"left": 30}) == ("Press a button: it stays marked", "Hold Start or Select to stop")
    assert line({"held": ["vol_up", "l3", "a"], "left": 30})[0] == "A + L3 + Volume +"
    assert line({"last": "power", "left": 25})[0] == "Last: Power"
    assert line({"last": "f", "left": 7}) == ("Last: F", "Stops in 7 s without a press")


def test_report_follows_the_pressed_buttons():
    hh = buttons.Handheld(art.DARK, 2)
    hh.set_editable(True, set())
    hh.set_hover("a")
    assert hh.set_test({})
    assert hh.hover is None and hh.report() == (0, buttons.HAT_CENTRE, [128] * 4, [0, 0])
    assert hh.set_test({"held": ["up", "right", "l2", "a"], "lx": -1.0, "ry": 1.0})
    _, hat, sticks, trig = hh.report()
    assert art.HAT_DIRS[hat] == "ur" and sticks == [1, 128, 128, 255] and trig == [255, 0]
    assert hh.pressed("xb") and not hh.pressed("xa")     # printed A is the Xbox layout's B
    assert not hh.set_test({"held": ["up", "right", "l2", "a"], "lx": -1.0, "ry": 1.0, "left": 12})
    hh.set_test({"held": ["left", "right"]})
    assert hh.report()[1] == buttons.HAT_CENTRE
    assert hh.set_test(None)
    assert hh.report()[1] == buttons.HAT_CENTRE and not hh.pressed("xb")


@pytest.mark.parametrize(("name", "x", "y"), [
    ("a", 274, 109), ("l3", 61, 156), ("start", 246, 80), ("l1", 50, 58), ("r2", 253, 57),
    ("up", 61, 94), ("left", 46, 109),
])
def test_drawing_tells_pressed_worked_and_untouched_apart(name, x, y):
    cairo = pytest.importorskip("cairo")
    hh = buttons.Handheld(art.DARK, 2)
    hh.set_editable(True, set())

    def pixel(data):
        hh.set_test(data)
        hh.highlight = buttons.STILL_HIGHLIGHT
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, art.PW, art.PH)
        hh.draw_handheld(cairo.Context(surface))
        surface.flush()
        offset = surface.get_stride() * y + x * 4
        return bytes(surface.get_data()[offset:offset + 4])

    untouched, pressed, worked = pixel({}), pixel({"held": [name], "seen": [name]}), pixel({"seen": [name]})
    assert len({untouched, pressed, worked}) == 3
