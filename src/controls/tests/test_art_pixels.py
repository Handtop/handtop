"""Headless pixel checks for Controls and External Controller art."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "src" / part) for part in ("controls", "theme", "profile")]
from handtop_controls import art, buttons  # noqa: E402
from handtop_profile import load_files  # noqa: E402
from handtop_theme import current, schema, theme  # noqa: E402

cairo = pytest.importorskip("cairo")
THEMES = ROOT / "src" / "theme" / "themes"
THEME_IDS = (
    "handtop-christmas", "handtop-dark", "handtop-debian", "handtop-glass", "handtop-grayscale",
    "handtop-high-contrast", "handtop-light", "handtop-pocket", "handtop-retro", "handtop-signal",
)
IDLE = (0, 8, (128, 128, 128, 128), (0, 0))
BUSY = (0x3FF, 1, (0, 255, 255, 0), (255, 255))


def theme_art(theme_id, tmp_path, monkeypatch, painter_module=art):
    # Resolve status colours without requiring unrelated wallpaper and icon assets.
    data = json.loads((THEMES / theme_id / "theme.json").read_text(encoding="utf-8"))
    base_id = f"handtop-{data['base']}"
    base = json.loads((THEMES / base_id / "theme.json").read_text(encoding="utf-8"))
    palette = base["palette"] | data.get("palette", {})
    overrides = data.get("colors", {})
    env = ""
    for key, (rule, _, _) in schema.COLORS.items():
        if key.startswith("status."):
            color = overrides[key] if key in overrides else theme.derive(rule, palette)
            env += f"COLOR_{key.replace('.', '_').upper()}='{color or ''}'\n"
    (tmp_path / "theme.env").write_text(env, encoding="utf-8")
    monkeypatch.setattr(current, "STATE", str(tmp_path))
    palette = painter_module.status_palette()
    assert palette is not None
    return palette, current.colors("status")


class StatusHandheld(art.Painter):
    def __init__(self, palette, profile, report):
        self.layout = art.layout_for(profile.id)
        self.pal = palette
        self.show_sticks = profile.get("input.sticks")
        self.stick_clicks = profile.get("input.l3_r3")
        self.state = report

    def report(self):
        return self.state

    def pressed(self, name):
        return bool(self.state[0] & (1 << art.BIT[name]))


def profile_for(model):
    root = ROOT / "ports" / "profiles"
    return load_files(root / "models" / f"{model}.toml", root / "platforms" / "h700.toml")


@pytest.mark.parametrize("theme_id", THEME_IDS)
@pytest.mark.parametrize("busy", [False, True])
def test_h_matches_base_pixels(theme_id, busy, tmp_path, monkeypatch):
    # The two columns (idle/busy) and rows above were rendered from art.py at 6909c01,
    # using that revision's built-in palettes and the IDLE/BUSY reports in this module.
    fixture = Path(__file__).with_name("fixtures") / "rg35xx-h-6909c01.png"
    reference = cairo.ImageSurface.create_from_png(str(fixture))
    expected = cairo.ImageSurface(cairo.FORMAT_ARGB32, art.PW, art.PH)
    cr = cairo.Context(expected)
    cr.set_source_surface(reference, -int(busy) * art.PW, -THEME_IDS.index(theme_id) * art.PH)
    cr.paint()
    actual = cairo.ImageSurface(cairo.FORMAT_ARGB32, art.PW, art.PH)
    pal, _ = theme_art(theme_id, tmp_path, monkeypatch)
    painter = StatusHandheld(pal, profile_for("rg35xx-h"), BUSY if busy else IDLE)
    painter.draw_handheld(cairo.Context(actual))
    actual.flush()
    expected.flush()
    assert bytes(actual.get_data()) == bytes(expected.get_data())


@pytest.mark.parametrize("model,clicks", [
    ("rg35xx-h", {"l3", "r3"}), ("rg35xx-sp", set()),
    ("rg40xx-v", {"l3"}), ("rgcubexx", {"l3", "r3"}),
])
def test_art_uses_profile_geometry_and_clicks(model, clicks):
    profile = profile_for(model)
    layout = art.layout_for(model)
    hh = buttons.Handheld(art.DARK, profile.get("input.sticks"), profile.get("input.l3_r3"), model)
    hh.set_editable(True, set())
    assert len(hh._sticks()) == profile.get("input.sticks")
    assert hh.editable & {"l3", "r3"} == clicks
    for (x, y, _), name in hh._sticks():
        l, t, r, b = hh.hit_areas()[name]
        assert l <= x < r and t <= y < b
        assert hh.set_hover(name)
        assert hh.pressed(name)
    assert art.layout_for("other") is art.LAYOUTS["rg35xx-h"]
    assert layout.screen[2] * profile.get("display.height") == layout.screen[3] * profile.get("display.width")
    x0, y0, w, h = hh.controls_bounds()
    assert w * art.SCALE <= profile.get("display.width")
    assert h * art.SCALE + 120 <= profile.get("display.height")
    assert all(x0 <= l < r <= x0 + w and y0 <= t < b <= y0 + h
               for l, t, r, b in hh.hit_areas().values())
    for label, (x, y) in hh.face_centres():
        l, t, r, b = hh.hit_areas()[label.lower()]
        assert l <= x <= r and t <= y <= b


@pytest.mark.parametrize("model", art.LAYOUTS)
@pytest.mark.parametrize("extra", [0, 39])
def test_damage_regions_match_full_redraw(model, extra, tmp_path, monkeypatch):
    # Use the translucent palette to catch double painting or an uncleared background.
    pal, colors = theme_art("handtop-light", tmp_path, monkeypatch)
    profile = profile_for(model)
    hh = buttons.Handheld(pal, profile.get("input.sticks"), profile.get("input.l3_r3"), model)
    if hh.layout.spread:
        hh.extra_width = extra
    hh.set_editable(True, {"desktop.x", "desktop.r2"})
    hh.set_hover("y")
    width = 640 + 2 * hh.extra_width
    ox, oy = 3, 5

    def repaint(surface, damage=False):
        cr = cairo.Context(surface)
        if damage:
            for name, (l, t, r, b) in hh.damage_areas().items():
                if name in hh.editable and name != hh.hover:
                    cr.rectangle(ox + l * 2, oy + t * 2, (r - l) * 2, (b - t) * 2)
            cr.clip()
        art.src(cr, current.rgba(colors["bg"]))
        cr.paint()
        art.paint_pixels(cr, hh, ox, oy)
        surface.flush()
        return bytes(surface.get_data())

    partial = cairo.ImageSurface(cairo.FORMAT_ARGB32, width + ox, 480 + oy)
    full = cairo.ImageSurface(cairo.FORMAT_ARGB32, width + ox, 480 + oy)
    hh.highlight = buttons.MIN_HIGHLIGHT
    original = repaint(partial)
    hh.highlight = buttons.MAX_HIGHLIGHT
    expected = repaint(full)
    assert expected != original
    assert repaint(partial, damage=True) == expected



def draw_buttons(drawing, width, color, amount, animating, surface=None, damage=()):
    height = drawing.hh.controls_bounds()[3] * art.SCALE
    if surface is None:
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    cr = cairo.Context(surface)
    if damage:
        for rect in damage:
            cr.rectangle(*rect)
        cr.clip()
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
    drawing.paint(cr, width, height, 1, color, amount, animating)
    surface.flush()
    return surface


def flatten(surface, background):
    flattened = cairo.ImageSurface(cairo.FORMAT_ARGB32, surface.get_width(), surface.get_height())
    cr = cairo.Context(flattened)
    art.src(cr, background)
    cr.paint()
    cr.set_source_surface(surface)
    cr.paint()
    flattened.flush()
    return flattened


def clear_rects(surface, rectangles):
    cr = cairo.Context(surface)
    for rect in rectangles:
        cr.rectangle(*rect)
    cr.clip()
    cr.set_operator(cairo.OPERATOR_CLEAR)
    cr.paint()
    surface.flush()


@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_cached_breathing_matches_current_renderer(theme_id, tmp_path, monkeypatch):
    pal, colors = theme_art(theme_id, tmp_path, monkeypatch)
    foreground = current.rgba(colors["text"])
    background = current.rgba(colors["bg"])
    hh = buttons.Handheld(pal, 2)
    hh.set_editable(True, set())
    drawing = buttons.ButtonDrawing(hh)
    reference = buttons.ButtonDrawing(hh)
    width = 632
    draw_buttons(drawing, width, foreground, buttons.STILL_HIGHLIGHT, True)

    for amount in (buttons.MIN_HIGHLIGHT, 0.1944, 0.2112, 0.24, buttons.STILL_HIGHLIGHT,
                   0.36, buttons.MAX_HIGHLIGHT):
        damage = []
        drawing.queue_animation(lambda *rect: damage.append(rect))
        assert damage
        got = draw_buttons(drawing, width, foreground, amount, True)
        want = draw_buttons(reference, width, foreground, amount, False)
        got_flat = flatten(got, background)
        want_flat = flatten(want, background)
        worst = max(abs(a - b) for a, b in zip(got_flat.get_data(), want_flat.get_data()))
        limit = 4 if theme_id == "handtop-light" else 2
        if amount in (buttons.MIN_HIGHLIGHT, buttons.MAX_HIGHLIGHT):
            limit = 0
        assert worst <= limit, (theme_id, amount, worst)

        # The blend also runs with GTK's full clip if another paint is coalesced with the tick.
        clear_rects(got, damage)
        clear_rects(want, damage)
        assert bytes(got.get_data()) == bytes(want.get_data())

    for amount in (0, buttons.STILL_HIGHLIGHT):
        drawing.queue_animation(lambda *_: None)
        got = draw_buttons(drawing, width, foreground, amount, False)
        want = draw_buttons(reference, width, foreground, amount, False)
        assert bytes(got.get_data()) == bytes(want.get_data())


@pytest.mark.parametrize("change", ["theme", "mapping", "hover", "resize"])
def test_next_paint_rebuilds_changed_button_cache(change, tmp_path, monkeypatch):
    pal, colors = theme_art("handtop-light", tmp_path, monkeypatch)
    fg = current.rgba(colors["text"])
    hh = buttons.Handheld(pal, 2)
    hh.set_editable(True, set())
    drawing = buttons.ButtonDrawing(hh)
    width = 632
    draw_buttons(drawing, width, fg, buttons.STILL_HIGHLIGHT, True)
    previous = drawing.endpoints
    drawing.queue_animation(lambda *_: None)

    if change == "theme":
        hh.pal, colors = theme_art("handtop-pocket", tmp_path, monkeypatch)
        fg = current.rgba(colors["text"])
        drawing.invalidate()
    elif change == "mapping":
        hh.set_editable(True, {"desktop.a", "desktop.r3"})
        drawing.invalidate()
    elif change == "hover":
        assert hh.set_hover("b")
        drawing.invalidate()
    else:
        width = 718

    got = draw_buttons(drawing, width, fg, 0.2112, True)
    fresh = buttons.ButtonDrawing(hh)
    want = draw_buttons(fresh, width, fg, 0.2112, True)
    assert bytes(got.get_data()) == bytes(want.get_data())
    assert drawing.endpoints is not previous
    assert drawing.areas == fresh.areas
    assert drawing.damage == fresh.damage

    for candidate in (drawing, fresh):
        candidate.queue_animation(lambda *_: None)
    got = draw_buttons(drawing, width, fg, 0.37, True)
    want = draw_buttons(fresh, width, fg, 0.37, True)
    assert bytes(got.get_data()) == bytes(want.get_data())


def test_cached_tick_uses_only_the_dirty_rectangles(monkeypatch):
    hh = buttons.Handheld(art.DARK, 2)
    hh.set_editable(True, {"desktop.y"})
    assert hh.set_hover("l3")
    drawing = buttons.ButtonDrawing(hh)
    foreground = (1, 1, 1)
    width = 632
    partial = draw_buttons(drawing, width, foreground, buttons.MIN_HIGHLIGHT, True)

    def unexpected(*_):
        pytest.fail("The animation tick walked the drawing, hit areas or labels")

    monkeypatch.setattr(hh, "draw_handheld", unexpected)
    monkeypatch.setattr(hh, "hit_areas", unexpected)
    monkeypatch.setattr(hh, "button_tags", unexpected)
    monkeypatch.setattr(hh, "face_centres", unexpected)
    monkeypatch.setattr(drawing, "_paint", unexpected)

    damage = []
    drawing.queue_animation(lambda *rect: damage.append(rect))
    assert 0 < len(damage) == len(hh.editable) - 1
    draw_buttons(drawing, width, foreground, 0.2112, True, partial, damage)
    drawing.queue_animation(lambda *_: None)
    full = draw_buttons(drawing, width, foreground, 0.2112, True)
    assert bytes(partial.get_data()) == bytes(full.get_data())
