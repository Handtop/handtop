"""Profile-dependent choices and pixel-art geometry, without a display."""
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from handtop_controls import actions, art, device  # noqa: E402


@pytest.mark.parametrize("model,sticks,clicks,lid", [
    ("rg35xx-h", 2, True, False), ("rg35xx-sp", 0, False, True),
    ("rg40xx-v", 1, True, False), ("rgcubexx", 2, True, False),
])
def test_capabilities_from_profile(monkeypatch, model, sticks, clicks, lid):
    profile = ModuleType("handtop_profile")
    fields = {"input.sticks": sticks, "input.l3_r3": clicks, "input.lid": lid}
    profile.load = lambda: SimpleNamespace(id=model, get=fields.get)
    monkeypatch.setitem(sys.modules, "handtop_profile", profile)
    assert device.capabilities() == (model, sticks, clicks, lid)


def test_missing_helper_uses_h_controls(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "handtop_profile", None)
    assert device.capabilities() == ("rg35xx-h", 2, True, False)
    assert len(caplog.records) == 1
    assert "profile helper unavailable" in caplog.text


def test_missing_profile_uses_h_controls(monkeypatch):
    profile = ModuleType("handtop_profile")
    profile.load = lambda: None
    monkeypatch.setitem(sys.modules, "handtop_profile", profile)
    assert device.capabilities() == ("rg35xx-h", 2, True, False)


def test_buttons_and_actions_match_available_hardware():
    assert actions.button_actions("y", 2) == actions.SIMPLE
    assert actions.button_actions("up", 2) == [("pointer", "Move the pointer")] + actions.SIMPLE
    for sticks in (0, 1):                     # no scroll stick: the scroll button is offered
        assert actions.button_actions("y", sticks) == [
            ("scroll_modifier", "Hold to scroll"),
        ] + actions.SIMPLE
    assert actions.describe("scroll_modifier") == "Hold to scroll"
    assert {"copy", "paste"} <= dict(actions.button_actions("y", 0)).keys()
    assert all(actions.available(k, 2) for k, _ in actions.BUTTONS)
    assert all(not actions.available(k, 0) for k in ("l3", "r3", "a+l3", "r3+down"))
    assert actions.available("y+down", 0)
    # one stick (the left one): L3 exists, R3 doesn't
    assert actions.available("l3", 1) and actions.available("a+l3", 1)
    assert not actions.available("r3", 1) and not actions.available("l3+r3", 1)
    assert "when a stick drifts" in actions.warning("up", 1)
    assert actions.warning("up", 0).startswith("The D-pad moves the pointer in desktop mode.")


@pytest.mark.parametrize("width,extra", [(618, 0), (640, 0), (641, 0), (698, 29), (720, 40), (1280, 320)])
def test_art_width_changes_in_whole_pixels(width, extra):
    assert art.extra_width(width) == extra


def test_wider_art_moves_the_right_targets_without_changing_their_size():
    painter = art.Painter()
    baseline = painter.hit_areas()
    painter.extra_width = art.extra_width(720)
    wide = painter.hit_areas()
    for button in ("l1", "l2", "l3", "select"):
        assert wide[button] == baseline[button]
    for button in ("r1", "r2", "r3", "start", "a", "b", "x", "y"):
        x0, y0, x1, y1 = baseline[button]
        assert wide[button] == (x0 + 40, y0, x1 + 40, y1)
    painter.show_sticks = 1
    assert painter.hit_areas() == {k: v for k, v in wide.items() if k != "r3"}
    painter.show_sticks = 0
    assert painter.hit_areas() == {k: v for k, v in wide.items() if k not in ("l3", "r3")}
    painter.show_sticks = False               # older callers: a bool
    assert painter.hit_areas() == {k: v for k, v in wide.items() if k not in ("l3", "r3")}
    painter.show_sticks = True
    assert painter.hit_areas() == wide


def test_open_sp_proportions_and_controls():
    sp = art.layout_for("rg35xx-sp")
    x, y, w, h, _ = sp.body
    _, top, lid_width, lid_height, _ = sp.lid
    assert 0.54 < w / (y + h - top) < 0.58
    assert w == lid_width and top + lid_height < y
    assert 0.84 * w < sp.screen[2] < w
    assert sp.dpad_well > sp.dpad[2] and sp.face_well > sum(sp.face[2:])
    assert sp.function[1] < sp.dpad[1] == sp.face[1] < sp.speaker[1] < sp.select[1]
    assert sp.select[0] < x + w // 2 < sp.start[0] and sp.pill is None
    assert len(sp.leds) == 2 and all(l + width >= x + w and width > height for l, _, width, height in sp.leds)


def test_vertical_shell_and_controls():
    v = art.layout_for("rg40xx-v")
    x, y, w, h, corner = v.body
    assert v.bottom_right >= 3 * corner and v.screen[2] >= 0.9 * w
    assert v.screen[1] + v.screen[3] < v.function[1] < v.dpad[1] < v.select[1] < v.sticks[0][1]
    assert v.dpad[0] < v.select[0] < x + w // 2 < v.start[0] < v.face[0]
    assert v.pill[0] > v.pill[1] and v.stick_surround > v.sticks[0][2]
    assert v.sticks[0][0] < x + w // 2 < v.speaker[0] and v.speaker[1] < y + h


def test_cube_screen_margins_and_controls():
    cube = art.layout_for("rgcubexx")
    _, y, _, h, _ = cube.body
    sx, sy, sw, sh = cube.screen
    assert sw == sh and 0 < sy - y < y + h - sy - sh <= 0.08 * h
    assert cube.function[0] < sx < sx + sw < cube.select[0] < cube.start[0]
    assert cube.pill[0] > cube.pill[1] and cube.select[1] == cube.start[1] > cube.sticks[1][1]
    x, y, gap, radius = cube.face
    led_x, led_y, width, _ = cube.leds[0]
    assert sx + sw < led_x and led_x + width <= x - gap - radius
    assert abs(led_y - (y - gap)) <= 2


@pytest.mark.parametrize(("value", "lights"), [(True, True), (False, False), (None, False)])
def test_stick_lights_from_profile(monkeypatch, value, lights):
    profile = ModuleType("handtop_profile")
    fields = {} if value is None else {"outputs.rgb_leds": value}
    profile.load = lambda: SimpleNamespace(get=fields.get)
    monkeypatch.setitem(sys.modules, "handtop_profile", profile)
    assert device.stick_lights() is lights
    profile.load = lambda: None
    assert device.stick_lights() is False
    monkeypatch.setitem(sys.modules, "handtop_profile", None)
    assert device.stick_lights() is False
