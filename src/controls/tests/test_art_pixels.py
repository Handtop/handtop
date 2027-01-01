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
    # Changed since: Pocket's pressed face buttons, which had the colour of idle ones.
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


def handheld_image(painter):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, art.PW, art.PH)
    painter.draw_handheld(cairo.Context(surface))
    surface.flush()
    return surface


@pytest.mark.parametrize("model,axis,start,end,changed", [
    ("rg35xx-h", "lx", 0.42, 0.43, True),     # one pixel after rounding to a report byte
    ("rg40xx-v", "ly", 0.10, 0.20, True),     # the smaller cap travels four pixels
    ("rgcubexx", "ry", -0.09, -0.10, True),   # only the edge lights up
    ("rg40xx-v", "lx", 0.24, 0.26, False),    # same position and edge
    ("rg35xx-sp", "lx", 0.0, 1.0, False),     # no sticks to draw
])
def test_button_test_redraw_matches_stick_pixels(model, axis, start, end, changed):
    profile = profile_for(model)
    hh = buttons.Handheld(art.DARK, profile.get("input.sticks"), profile.get("input.l3_r3"), model)
    hh.set_test({axis: start})
    before = bytes(handheld_image(hh).get_data())
    redraw = hh.set_test({axis: end})
    assert (bytes(handheld_image(hh).get_data()) != before) == changed
    assert redraw == changed


@pytest.mark.parametrize("model", ["rg35xx-sp", "rg40xx-v", "rgcubexx"])
def test_small_buttons_match_their_hit_areas_and_status_bits(model):
    profile = profile_for(model)
    hh = buttons.Handheld(art.DARK, profile.get("input.sticks"), profile.get("input.l3_r3"), model)
    status = StatusHandheld(art.DARK, profile, IDLE)
    layout = hh.layout
    areas = hh.hit_areas()
    assert areas.keys() == hh.damage_areas().keys()
    assert set(areas) == ({"a", "b", "x", "y", "l1", "l2", "r1", "r2", "select", "start", "f"}
                          | {name for _, name in hh._sticks()})
    if layout.speaker:
        x, y = layout.speaker
        assert not any(l <= x <= r and t <= y <= b for l, t, r, b in areas.values())

    def pixels(painter, bounds):
        l, t, r, b = bounds
        surface = handheld_image(painter)
        data, stride = surface.get_data(), surface.get_stride()
        return b"".join(data[y * stride + 4 * l:y * stride + 4 * r] for y in range(t, b))

    for name, bit, (x, y) in (("select", 6, layout.select), ("start", 7, layout.start),
                              ("f", 10, layout.function[:2])):
        assert [k for k, (l, t, r, b) in areas.items() if l <= x <= r and t <= y <= b] == [name]
        hh.set_editable(True, {f"desktop.{name}"})
        assert not hh.set_hover(name)
        idle = pixels(hh, areas[name])
        hh.set_editable(True, set())
        highlighted = pixels(hh, areas[name])
        assert hh.set_hover(name)
        pressed = pixels(hh, areas[name])
        assert len({idle, highlighted, pressed}) == 3
        status.state = (1 << bit, *IDLE[1:])
        assert pixels(status, areas[name]) == pressed
        hh.set_hover(None)


def part_pixels(draw, bounds):
    """Render just one part on a transparent canvas, keeping both fill and rim colours."""
    x, y, right, bottom = bounds
    w, h = right - x, bottom - y
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surface)
    cr.set_antialias(cairo.ANTIALIAS_NONE)
    cr.translate(-x, -y)
    draw(cr)
    surface.flush()
    data = surface.get_data().cast("I")
    rows = [list(data[i:i + w]) for i in range(0, w * h, w)]
    assert any(rows[0]) and any(rows[-1])
    assert any(row[0] for row in rows) and any(row[-1] for row in rows)
    return rows


def mirror(rows):
    return [row[::-1] for row in rows]


@pytest.mark.parametrize("model", ["rg35xx-sp", "rg40xx-v", "rgcubexx"])
@pytest.mark.parametrize("lit", [False, True])
def test_rear_pill_symmetry_and_label_center(model, lit, monkeypatch):
    painter = StatusHandheld(art.DARK, profile_for(model), BUSY if lit else IDLE)
    painter.show_rear = True

    def draw(cr):
        painter._draw_rear_buttons(cr, painter.report()[3])

    tabs = {}
    for name, x, y in painter.rear_buttons():
        bounds = painter.damage_areas()[name]
        assert bounds == (x - 10, y - 5, x + 11, y + 6)
        printed = part_pixels(draw, bounds)
        with monkeypatch.context() as mp:
            mp.setattr(painter, "_mark", lambda *_: None)
            shape = part_pixels(draw, bounds)
        assert shape == mirror(shape) == shape[::-1]
        assert not shape[0][0] and shape[0][10]
        changes = [(i, j) for j, row in enumerate(printed)
                   for i, pixel in enumerate(row) if pixel != shape[j][i]]
        xs, ys = zip(*changes)
        assert (min(xs), max(xs), min(ys), max(ys)) == (7, 13, 3, 7)
        tabs[name] = shape
    assert all(shape == mirror(tabs["l2"]) for shape in tabs.values())


@pytest.mark.parametrize("model", ["rg35xx-sp", "rg40xx-v", "rgcubexx"])
@pytest.mark.parametrize("lit", [False, True])
def test_small_parts_mirror(model, lit, monkeypatch):
    painter = StatusHandheld(art.DARK, profile_for(model), (0x7ff, *BUSY[1:]) if lit else IDLE)
    layout = painter.layout
    monkeypatch.setattr(painter, "_mark", lambda *_: None)
    x, y, r, _ = layout.function
    function = part_pixels(painter._draw_small_buttons, (x - r, y - r, x + r + 1, y + r + 1))
    assert function == mirror(function) == function[::-1]
    w, h, rise = layout.pill or (6, 6, 0)
    pair = [part_pixels(painter._draw_small_buttons, (x - w, y - h - rise, x + w + 1, y + h + rise + 1))
            for _, (x, y) in painter.small_buttons()]
    assert pair[0] == pair[1]
    if rise:  # Both V pills slant up towards the right.
        assert pair[0] != mirror(pair[0])
    else:
        assert pair[0] == mirror(pair[1]) == pair[0][::-1]
    if layout.grips:
        left, right = [part_pixels(painter._draw_bumpers, bounds) for _, bounds in painter.bumpers()]
        assert left == mirror(right)
    if layout.lid:
        x, y, w, h, _ = layout.lid
        hinge = part_pixels(painter._draw_lid, (x + 1, y + h, x + w - 1, layout.body[1]))
        assert hinge == mirror(hinge) == hinge[::-1]


@pytest.mark.parametrize("model", ["rg35xx-sp", "rg40xx-v", "rgcubexx"])
@pytest.mark.parametrize("status", [False, True])
def test_rear_tabs_stay_close_to_the_shell(model, status):
    profile = profile_for(model)
    if status:
        painter = StatusHandheld(art.DARK, profile, BUSY)
        margin = 20
    else:
        painter = buttons.Handheld(art.DARK, profile.get("input.sticks"), profile.get("input.l3_r3"), model)
        painter.set_editable(True, set())
        drawing = buttons.ButtonDrawing(painter)
        margin = 0
    width = profile.get("display.width") - (0 if status else 8)
    height = profile.get("display.height") if status else painter.controls_bounds()[3] * 2
    sizes = [(width, height), (width + 100, height + 100)]
    if not status:
        minimum = painter.controls_bounds()[2] * 2
        if model == "rgcubexx":
            assert minimum == 632
        sizes.append((minimum, height))
    for width, height in sizes:
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        cr = cairo.Context(surface)
        if status:
            ox, oy = (width - 640) // 2, (height - 480) // 2
            art.paint_pixels(cr, painter, ox, oy)
        else:
            drawing.paint(cr, width, height, 1, (1, 1, 1), buttons.STILL_HIGHLIGHT, False)
            ox, oy = drawing.origin
        surface.flush()
        pixels = surface.get_data().cast("I")
        body_left = ox + 2 * painter.layout.body[0]
        tabs = {}
        for name, x, y in painter.rear_buttons():
            l, t, r, b = painter.damage_areas()[name]
            l, t, r, b = ox + 2 * l, oy + 2 * t, ox + 2 * r, oy + 2 * b
            assert (r - l, b - t) == (42, 22)
            assert margin < l < r < width - margin
            row = (t + b) // 2 * width
            assert all(pixels[row + l:row + r])
            if not status:
                assert drawing.areas[name] == (x - 11, y - 6, x + 11, y + 6)
                assert (l, t, r - l, b - t) in drawing.damage
            tabs[name] = l, t, r, b
        for number in painter.layout.rear:
            l, t, r, b = tabs[f"l{number}"]
            assert tabs[f"r{number}"] == (width - r, t, width - l, b)
            if model == "rgcubexx":
                # The trigger sits beside the bumper, clear of both its hit area and the grip.
                assert (l, t) == (ox + 6, oy + 76)
                bl, bt, _, bb = painter.hit_areas()["l1"]
                assert r < ox + 2 * bl and oy + 2 * bt < (t + b) // 2 < oy + 2 * bb
            else:
                assert body_left - r == 8
                assert tabs[f"r{number}"][0] - (width - body_left) == 8
        if model != "rgcubexx":
            assert abs(tabs["l2"][1] + tabs["l1"][3] - height) <= 2
            assert tabs["l1"][1] - tabs["l2"][3] == 10


@pytest.mark.parametrize("model", ["rg35xx-sp", "rg40xx-v"])
def test_rear_controls_leave_the_front_outline_clear(model):
    # The status screen shows the back-button tabs idle and lights them while pressed.
    status = StatusHandheld(art.DARK, profile_for(model), IDLE)
    idle = handheld_image(status)
    status.state = BUSY
    busy = handheld_image(status)
    x, y, w, _, _ = status.layout.lid or status.layout.body
    assert not any(idle.get_data()[:(y - 1) * idle.get_stride()])
    assert {name for name, _, _ in status.rear_buttons()} == {"l1", "l2", "r1", "r2"}
    for name, cx, cy in status.rear_buttons():
        assert cx < x or cx > x + w
        start = cy * idle.get_stride() + 4 * cx
        assert any(idle.get_data()[start:start + 4]), name
        assert idle.get_data()[start:start + 4] != busy.get_data()[start:start + 4], name


@pytest.mark.parametrize("model", ["rg35xx-sp", "rg40xx-v", "rgcubexx"])
@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_shell_pixels_mirror_horizontally(model, theme_id, tmp_path, monkeypatch):
    pal, _ = theme_art(theme_id, tmp_path, monkeypatch)
    status = StatusHandheld(pal, profile_for(model), IDLE)
    # Mask just the face controls, grille and LEDs. Keep every shell pixel, the
    # screen, the SP hinge and both CubeXX bumpers, including their shared seams.
    monkeypatch.setattr(status, "_draw_front_controls", lambda *_: None)
    # The back-button tabs carry mirrored labels; their shapes are checked by the rear pill tests.
    monkeypatch.setattr(status, "_draw_rear_buttons", lambda *_: None)
    surface = handheld_image(status)
    pixels = surface.get_data().cast("I")
    x, top, width, height, radius = status.layout.body
    bottom = top + height
    corner = status.layout.bottom_right or 0
    assert any(pixels)

    def row(y):
        return pixels[y * art.PW:(y + 1) * art.PW]

    for y in range(art.PH):
        left, right = row(y)[:art.PW // 2], row(y)[art.PW // 2:][::-1]
        if bottom - corner <= y < bottom:
            # The larger speaker corner is the only exception. Still check the
            # opposite corner against the top left, reflected vertically.
            assert left[:x] == right[:x]
            assert left[x + corner:] == right[x + corner:]
            # Compare through the first outline pixel. The bezel starts just inside it.
            upper = row(top + bottom - 1 - y)
            edge = next(i for i in range(x, x + radius) if upper[i])
            assert left[x:edge + 1] == upper[x:edge + 1]
        else:
            assert left == right, (model, theme_id, y)
    if model == "rg40xx-v":
        assert row(bottom - 1)[x + radius] and not row(bottom - 1)[x + width - 1 - radius]


@pytest.mark.parametrize("name,buttons_down,triggers,point", [
    ("l1", 1 << 4, (0, 0), (60, 37)), ("r1", 1 << 5, (0, 0), (259, 37)),
    ("l2", 0, (255, 0), (13, 43)), ("r2", 0, (0, 255), (306, 43)),
])
def test_cube_front_bumpers_and_rear_triggers(name, buttons_down, triggers, point):
    model = "rgcubexx"
    status = StatusHandheld(art.DARK, profile_for(model), IDLE)
    hh = buttons.Handheld(art.DARK, 2, model_id=model)
    hh.set_editable(True, set())
    assert {key for key, _, _ in hh.rear_buttons()} == {"l2", "r2"}
    x, y = point
    assert [key for key, (l, t, r, b) in hh.hit_areas().items() if l <= x <= r and t <= y <= b] == [name]
    l, t, r, b = hh.damage_areas()[name]
    assert l <= x < r and t <= y < b

    idle = handheld_image(status)
    status.state = (buttons_down, 8, IDLE[2], triggers)
    pressed = handheld_image(status)
    assert hh.set_hover(name)
    hover = handheld_image(hh)
    offset = y * idle.get_stride() + x * 4
    assert any(idle.get_data()[offset:offset + 4])   # bumpers and trigger tabs show while idle
    assert any(pressed.get_data()[offset:offset + 4])
    assert bytes(pressed.get_data()) != bytes(idle.get_data())
    for cy in range(t, b):
        start = cy * pressed.get_stride() + l * 4
        end = start + (r - l) * 4
        assert pressed.get_data()[start:end] == hover.get_data()[start:end]
    # A trigger cannot light a bumper and vice versa. Only the selected part changes.
    for image in (idle, pressed):
        clear_rects(image, [(l - 1, t - 1, r - l + 2, b - t + 2)])
    assert bytes(pressed.get_data()) == bytes(idle.get_data())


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
@pytest.mark.parametrize("model", art.LAYOUTS)
def test_cached_breathing_matches_current_renderer(theme_id, model, tmp_path, monkeypatch):
    pal, colors = theme_art(theme_id, tmp_path, monkeypatch)
    foreground = current.rgba(colors["text"])
    background = current.rgba(colors["bg"])
    profile = profile_for(model)
    hh = buttons.Handheld(pal, profile.get("input.sticks"), profile.get("input.l3_r3"), model)
    hh.set_editable(True, set())
    drawing = buttons.ButtonDrawing(hh)
    reference = buttons.ButtonDrawing(hh)
    width = profile.get("display.width") - 8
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
