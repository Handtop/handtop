"""The Controls drawing and its paint-driven timer, without a GTK session."""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from handtop_controls import actions, art, buttons  # noqa: E402


@pytest.mark.parametrize("sticks", [0, 1, 2])
def test_only_editable_drawn_buttons_breathe(sticks):
    hh = buttons.Handheld(art.DARK, sticks)
    names = {name for name, _ in actions.BUTTONS}
    if sticks < 2:
        names.remove("r3")
    if sticks == 0:
        names.remove("l3")
    hh.set_editable(True, {"desktop.y", "settings.start"})
    assert hh.editable == names - {"y"}
    assert not hh.set_hover("y")
    part = art.DARK["PART"]
    for name in hh.editable:
        assert hh.idle_button_fill(name, part) != part
    assert hh.idle_button_fill("y", part) == part
    assert hh.idle_button_fill("up", part) == part
    hh.set_editable(False, set())
    assert not hh.editable
    assert all(hh.idle_button_fill(name, part) == part for name in names)


@pytest.mark.parametrize(("name", "x", "y"), [
    ("a", 274, 109), ("b", 260, 123), ("x", 260, 95), ("y", 246, 109),
    ("l3", 61, 156), ("r3", 260, 156), ("start", 246, 80), ("select", 73, 80),
    ("l1", 50, 58), ("r1", 270, 58), ("l2", 64, 57), ("r2", 253, 57),
])
def test_breathing_and_hover_change_the_actual_button_pixels(name, x, y):
    cairo = pytest.importorskip("cairo")
    hh = buttons.Handheld(art.DARK, 2)
    other_locks = {f"desktop.{key}" for key, _ in actions.BUTTONS if key != name}

    def pixel():
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, art.PW, art.PH)
        hh.draw_handheld(cairo.Context(surface))
        surface.flush()
        offset = surface.get_stride() * y + x * 4
        return bytes(surface.get_data()[offset:offset + 4])

    hh.set_editable(False, set())
    locked = pixel()
    hh.set_editable(True, other_locks)
    hh.highlight = buttons.MIN_HIGHLIGHT
    low = pixel()
    hh.highlight = buttons.MAX_HIGHLIGHT
    high = pixel()
    assert hh.set_hover(name)
    pressed = pixel()
    hh.highlight = buttons.MIN_HIGHLIGHT
    assert pixel() == pressed
    assert len({locked, low, high, pressed}) == 4
    hh.set_editable(True, other_locks | {f"desktop.{name}"})
    assert hh.set_hover(name)           # refresh clears a hover when its button becomes locked
    assert pixel() == locked


def test_breathing_phase_and_frame_rate():
    amount, period = buttons.breathing_amount, buttons.PERIOD
    assert 10 <= 1000 / buttons.FRAME_MS <= 15
    assert period >= 3
    assert amount(0) == amount(period) == buttons.MIN_HIGHLIGHT
    assert amount(period / 2) == buttons.MAX_HIGHLIGHT
    assert amount(period / 4) == pytest.approx(buttons.STILL_HIGHLIGHT)
    assert amount(3 * period / 4) == pytest.approx(buttons.STILL_HIGHLIGHT)
    assert amount(period / 8) < amount(period / 4) < amount(3 * period / 8)


@pytest.fixture
def make_highlight(monkeypatch, tmp_path):
    def build():
        glib = SimpleNamespace(timeout_add=Mock(return_value=7), source_remove=Mock(), Error=OSError)
        monitor = Mock()
        flag = Mock()
        flag.monitor_file.return_value = monitor
        flag.query_exists.return_value = False
        gio = SimpleNamespace(File=SimpleNamespace(new_for_path=Mock(return_value=flag)),
                              FileMonitorFlags=SimpleNamespace(NONE=0))
        gdk = SimpleNamespace(WindowState=SimpleNamespace(ICONIFIED=2, WITHDRAWN=1))
        monkeypatch.setitem(sys.modules, "gi.repository", SimpleNamespace(Gdk=gdk, Gio=gio, GLib=glib))
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
        settings = Mock()
        settings.get_property.return_value = True
        area, window = Mock(), Mock()
        area.get_settings.return_value = settings
        area.get_mapped.return_value = False
        window.get_mapped.return_value = True
        window.get_window.return_value.get_state.return_value = 0
        handheld = buttons.Handheld(art.DARK, 2)
        handheld.set_editable(True, set())
        redraw_buttons = Mock()
        invalidate = Mock()
        highlight = buttons.ButtonHighlight(area, window, handheld, redraw_buttons, invalidate)
        return SimpleNamespace(animation=highlight, area=area, window=window, settings=settings,
                               glib=glib, monitor=monitor, flag=flag, gio=gio,
                               redraw_buttons=redraw_buttons, invalidate=invalidate)

    monkeypatch.delenv("HANDTOP_TEST_OUT", raising=False)
    return build


def test_one_timer_per_paint_until_the_page_unmaps(make_highlight):
    s = make_highlight()
    assert s.animation.frame() == buttons.STILL_HIGHLIGHT
    s.glib.timeout_add.assert_not_called()
    s.area.get_mapped.return_value = True
    on_map = dict(args for args, _ in s.area.connect_after.call_args_list)["map"]
    on_map(s.area)
    s.area.queue_draw.assert_called_once()
    s.invalidate.assert_called_once()
    s.animation.frame()
    s.animation.frame()
    s.glib.timeout_add.assert_called_once()
    delay, tick = s.glib.timeout_add.call_args.args
    assert delay == buttons.FRAME_MS
    s.area.queue_draw.reset_mock()
    assert tick() is False
    s.area.queue_draw.assert_not_called()
    s.redraw_buttons.assert_called_once()
    s.glib.timeout_add.assert_called_once()    # no new timer until the compositor allows a paint
    s.animation.frame()
    s.area.get_mapped.return_value = False
    on_unmap = dict(args for args, _ in s.area.connect.call_args_list)["unmap"]
    on_unmap(s.area)
    s.glib.source_remove.assert_called_once_with(7)
    s.area.get_mapped.return_value = True
    on_map(s.area)
    s.animation.frame()
    assert s.glib.timeout_add.call_count == 3


def test_minimize_screen_off_and_reduced_motion_cancel_and_resume(make_highlight, monkeypatch):
    monkeypatch.setattr(buttons, "monotonic", lambda: 0)
    s = make_highlight()
    s.area.get_mapped.return_value = True
    assert s.animation.frame() == buttons.MIN_HIGHLIGHT
    get_state = s.window.get_window.return_value.get_state
    on_state = dict(args for args, _ in s.window.connect_after.call_args_list)["window-state-event"]
    get_state.return_value = 2
    on_state(s.window, None)
    s.glib.source_remove.assert_called_once_with(7)
    assert s.animation.frame() == buttons.STILL_HIGHLIGHT
    get_state.return_value = 0
    on_state(s.window, None)
    assert s.animation.frame() == buttons.MIN_HIGHLIGHT

    on_screen = s.monitor.connect.call_args.args[1]
    s.flag.query_exists.return_value = True
    on_screen()
    assert s.animation.frame() == buttons.STILL_HIGHLIGHT
    s.flag.query_exists.return_value = False
    on_screen()
    assert s.animation.frame() == buttons.MIN_HIGHLIGHT

    on_settings = s.settings.connect.call_args.args[1]
    s.settings.get_property.return_value = False
    on_settings(s.settings, None)
    assert s.animation.frame() == buttons.STILL_HIGHLIGHT
    assert s.glib.source_remove.call_count == 3
    s.settings.get_property.return_value = True
    on_settings(s.settings, None)
    assert s.animation.frame() == buttons.MIN_HIGHLIGHT

    on_destroy = dict(args for args, _ in s.window.connect.call_args_list)["destroy"]
    on_destroy(s.window)
    s.monitor.cancel.assert_called_once()
    s.settings.disconnect.assert_called_once()
    assert s.glib.source_remove.call_count == 4


def test_virtual_harness_always_renders_the_same_frame(make_highlight, monkeypatch):
    monkeypatch.setenv("HANDTOP_TEST_OUT", "/tmp/handtop-test/virtual/out")
    s = make_highlight()
    s.area.get_mapped.return_value = True
    for seconds in (1, 2, 3):
        monkeypatch.setattr(buttons, "monotonic", lambda: seconds)
        assert s.animation.frame() == buttons.STILL_HIGHLIGHT
    s.glib.timeout_add.assert_not_called()
    s.gio.File.new_for_path.assert_not_called()
