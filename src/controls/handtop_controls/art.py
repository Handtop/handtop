"""Pixel art shared by Controls and the External Controller status screen.

Drawn on a half-resolution grid (whole pixels, no antialiasing) and shown scaled 2x.
Painter.draw_handheld() needs report() -> (buttons, hat, sticks, triggers) and pressed(name).
The colours come from the current theme's status.* entries (theme.env), with DARK as the fallback.
"""
from dataclasses import dataclass
from functools import lru_cache
from itertools import groupby
from math import ceil, floor, isqrt, sqrt

PW, PH = 320, 240
SCALE = 2
TAB_W, TAB_H, TAB_GAP = 21, 11, 5
TAB_BODY_GAP = 4


@dataclass(frozen=True)
class Layout:
    body: tuple
    screen: tuple
    dpad: tuple
    face: tuple
    sticks: tuple
    select: tuple
    start: tuple
    leds: tuple = ()
    function: tuple | None = None  # x, y, radius, printed letter (if any)
    pill: tuple | None = None      # Select/Start half-width, half-height and rise at each end
    tag_offset: int = 8
    bezel: int = 3
    triggers: tuple = ()
    shoulder_heights: tuple = (4, 6)
    rear: tuple = ()              # back buttons on each side, top to bottom
    lid: tuple | None = None
    speaker: tuple | None = None
    dpad_well: int = 0
    face_well: int = 0
    stick_surround: int = 0
    bottom_right: int | None = None
    grips: bool = False
    spread: bool = False


LAYOUTS = {
    # Anbernic's RG35XX H product photo: ~2.07:1 body, large rounded corners,
    # 4:3 screen taking ~54% of the width. Keep the original canvas coordinates.
    "rg35xx-h": Layout(
        body=(30, 60, 260, 126, 18), screen=(90, 69, 140, 105),
        dpad=(61, 109, 20, 6), face=(260, 109, 14, 7),
        sticks=((61, 156, 19), (260, 156, 19)),
        select=(73, 80), start=(246, 80), leds=((270, 83, 2, 2),),
        triggers=((54, 77), (243, 266)), spread=True,
    ),
    # ports/evidence/rg35xx-sp.md and https://anbernic.com/products/rg35xxsp
    # Front view: the hinge separates two nearly square halves of the open clamshell.
    "rg35xx-sp": Layout(
        body=(117, 119, 86, 71, 5), lid=(117, 38, 86, 71, 5),
        screen=(122, 45, 76, 57), bezel=2, rear=(2, 1),
        dpad=(140, 146, 10, 3), face=(180, 146, 8, 4), sticks=(), dpad_well=17, face_well=17,
        function=(160, 129, 4, "M"), speaker=(160, 164),
        select=(152, 181), start=(168, 181), tag_offset=-8,
        leds=((200, 130, 4, 2), (200, 135, 4, 2)),
    ),
    # ports/evidence/rg40xx-v.md and https://anbernic.com/products/rg-40xxv
    # The shell curves around the speaker. Only the left well holds a stick.
    "rg40xx-v": Layout(
        body=(110, 38, 100, 152, 5), bottom_right=18,
        screen=(114, 42, 92, 69), bezel=2, rear=(2, 1),
        dpad=(131, 135, 12, 4), face=(189, 135, 9, 4),
        sticks=((140, 169, 12),), stick_surround=15, speaker=(193, 174),
        function=(160, 126, 4, None),
        select=(152, 144), start=(168, 144), pill=(5, 2, 1), tag_offset=6,
    ),
    # ports/evidence/rgcubexx.md and https://anbernic.com/products/rg-cubexx
    # The front bumpers follow the top of the grips. Only L2/R2 are on the back.
    "rgcubexx": Layout(
        body=(18, 39, 284, 162, 28), grips=True, screen=(88, 45, 144, 144), bezel=1,
        dpad=(57, 85, 19, 6), dpad_well=22, face=(266, 85, 15, 8),
        sticks=((58, 143, 19), (261, 143, 19)), function=(69, 178, 6, "M"),
        select=(251, 178), start=(270, 178), pill=(7, 4, 0), leds=((241, 69, 2, 2),),
        rear=(2,),
    ),
}


def layout_for(model_id):
    return LAYOUTS.get(model_id, LAYOUTS["rg35xx-h"])


# Insets from the left edge of the CubeXX shell, one per scanline. The same steps
# define the right edge and the seam under each bumper, including in translucent themes.
GRIP_TOP = (45, 33, 29, 25, 22, 20, 18, 16, 15, 14, 13, 12, 11, 10, 9)
GRIP_BOTTOM = (9, 9, 10, 10, 11, 11, 12, 12, 13, 14, 15, 16, 18, 19, 21, 24, 28, 35)
BUMPER_TOP = (42, 35, 30, 26, 22)
BUMPER_LEFT = BUMPER_TOP + (19, 17, 16, 15, 14, 13, 13, 13, 13)
BUMPER_RIGHT = (52, 53, 54, 54, 54) + GRIP_TOP[:9]


def _pixel_paths(rows):
    """Trace integer spans because Cairo can round opposite curves to different pixels."""
    import cairo

    cr = cairo.Context(cairo.RecordingSurface(cairo.CONTENT_ALPHA, None))

    def path(spans):
        cr.new_path()
        y = 0
        for (left, right), group in groupby(spans):
            height = sum(1 for _ in group)
            if right > left:
                cr.rectangle(left, y, right - left, height)
            y += height
        return cr.copy_path()

    # Keep a one-pixel rim along horizontal steps as well as the sides.
    inside = [(0, 0)]
    for above, (left, right), below in zip(rows, rows[1:], rows[2:]):
        inside.append((max(above[0], left + 1, below[0]), min(above[1], right - 1, below[1])))
    return path(rows), path(inside)


@lru_cache
def _shell_paths(width, height, radius, bottom_right=None, grips=False):
    if grips:
        # Each pair gives the length and inset of a vertical step in the side curve.
        steps = ((3, 8), (5, 7), (5, 6), (6, 5), (6, 4), (7, 3), (8, 2), (10, 1),
                 (44, 0), (8, 1), (5, 2), (5, 3), (4, 4), (4, 5), (3, 6), (3, 7), (3, 8))
        side = tuple(x for n, x in steps for _ in range(n))
        left = right = GRIP_TOP + side + GRIP_BOTTOM
        assert len(left) == height
    else:
        def corner(r):
            return tuple(round(r - sqrt(r * r - (r - y - 0.5) ** 2)) for y in range(r))

        top = corner(radius)
        bottom = corner(bottom_right) if bottom_right else top
        left = top + (0,) * (height - 2 * radius) + top[::-1]
        right = top + (0,) * (height - radius - len(bottom)) + bottom[::-1]
    return _pixel_paths([(l, width - r) for l, r in zip(left, right)])


@lru_cache
def _pill_paths(half_width, radius):
    """Odd-sized pills and discs with a whole pixel at the centre of each round end."""
    rows = []
    for dy in range(-radius, radius + 1):
        # Include pixel centres within radius + 0.5 of either end's centre.
        inset = radius - isqrt(radius * (radius + 1) - dy * dy)
        rows.append((inset, 2 * half_width + 1 - inset))
    return _pixel_paths(rows)


@lru_cache
def _bumper_paths():
    return _pixel_paths(list(zip(BUMPER_LEFT, BUMPER_RIGHT)))


def extra_width(width):
    """Grow the H body on wider allocations, in whole pixels of the half-resolution canvas."""
    return max(0, width // SCALE - PW)


def paint_pixels(cr, painter, ox, oy):
    """Paint the art through GTK's dirty clip, preserving the original 2x pixel grid."""
    import cairo

    left, top, right, bottom = cr.clip_extents()
    x0, y0 = max(0, floor((left - ox) / SCALE)), max(0, floor((top - oy) / SCALE))
    x1 = min(PW + painter.extra_width, ceil((right - ox) / SCALE))
    y1 = min(PH, ceil((bottom - oy) / SCALE))
    if x1 <= x0 or y1 <= y0:
        return
    canvas = cairo.ImageSurface(cairo.FORMAT_ARGB32, x1 - x0, y1 - y0)
    pixels = cairo.Context(canvas)
    pixels.translate(-x0, -y0)
    # The clip can have several disjoint rectangles, or a shape Cairo cannot express as
    # rectangles. Round outward on the half-resolution grid, then use GTK's exact clip to paint.
    try:
        dirty = cr.copy_clip_rectangle_list()
    except cairo.Error:
        pass
    else:
        for x, y, w, h in dirty:
            l, t = floor((x - ox) / SCALE), floor((y - oy) / SCALE)
            r, b = ceil((x + w - ox) / SCALE), ceil((y + h - oy) / SCALE)
            pixels.rectangle(l, t, r - l, b - t)
        pixels.clip()
    painter.draw_handheld(pixels)
    cr.save()
    cr.translate(ox, oy)
    cr.scale(SCALE, SCALE)
    cr.set_source_surface(canvas, x0, y0)
    cr.get_source().set_filter(cairo.FILTER_NEAREST)
    cr.paint()
    cr.restore()


BG = (0.071, 0.082, 0.110)
BODY, BODY_EDGE, BODY_SHADE = (0.17, 0.18, 0.21), (0.30, 0.32, 0.37), (0.12, 0.13, 0.15)
PART, PART_EDGE = (0.09, 0.10, 0.12), (0.34, 0.36, 0.42)      # black buttons, like the real one
LABEL_COL = {"X": (0.36, 0.52, 1.0), "Y": (0.35, 0.82, 0.42), "A": (0.95, 0.30, 0.30), "B": (0.98, 0.85, 0.25)}
LIT, LIT_EDGE = (0.62, 0.76, 1.0), (0.85, 0.91, 1.0)

# Handtop dark's handheld ("solid", like the real black handheld): used until a theme has been
# rendered. The current theme's colours (status.* in its theme.env) replace it at start; Handtop
# light draws a "hologram" (translucent blue body, deep-blue outlines). Colours may carry alpha.
DARK = {"BODY": BODY, "BODY_EDGE": BODY_EDGE, "BODY_SHADE": BODY_SHADE, "PART": PART,
        "PART_EDGE": PART_EDGE, "LIT": LIT, "LIT_EDGE": LIT_EDGE, "BEZEL": (0.05, 0.05, 0.06),
        "BEZEL_EDGE": (0.24, 0.26, 0.30), "SCREEN": (0.03, 0.04, 0.05), "LED": (0.30, 0.85, 0.40),
        "CAP": (0.12, 0.13, 0.15), "FACE": LABEL_COL, "LABEL": None, "LABEL_LIT": (0.071, 0.082, 0.110)}


def src(cr, c):
    """Set a cairo source from an (r, g, b) or (r, g, b, a) tuple."""
    if len(c) == 4:
        cr.set_source_rgba(*c)
    else:
        cr.set_source_rgb(*c)
# HID report (rg35xxh-btpad): bytes 0-1 buttons, 2 hat (0-7, 8 = centre), 3-6 sticks LX LY RX RY,
# 7-8 triggers. Button bits follow the Xbox layout; the handheld's face labels are Nintendo-style.
BIT = {"xa": 0, "xb": 1, "xx": 2, "xy": 3, "l1": 4, "r1": 5, "select": 6, "start": 7, "l3": 8, "r3": 9,
       "f": 10}  # BTN_MODE (Home) in the services' generic status report
FACE = {"X": "xy", "A": "xb", "B": "xa", "Y": "xx"}      # physical label -> Xbox button
ARMS = {"u": "up", "d": "down", "l": "left", "r": "right"}
HAT_DIRS = {0: "u", 1: "ur", 2: "r", 3: "dr", 4: "d", 5: "dl", 6: "l", 7: "ul"}
MARKS = {
    "M": ("10001", "11011", "10101", "10001", "10001"),
    "L": ("100", "100", "100", "100", "111"),
    "R": ("110", "101", "110", "101", "101"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"),
}


def status_palette():
    """The current theme's handheld colours (status.* in its theme.env, rendered by rg35xxh-theme)
    as a DARK-like dict, or None if no theme has been rendered (or it lacks them)."""
    import sys
    if "/usr/local/lib/rg35xxh-theme" not in sys.path:
        sys.path.insert(0, "/usr/local/lib/rg35xxh-theme")
    try:
        from handtop_theme import current
    except ImportError:
        return None
    c = current.colors("status")
    try:
        r = current.rgba
        pal = {k.upper(): r(c[k]) for k in ("body", "body_edge", "body_shade", "part", "part_edge", "lit",
                                            "lit_edge", "bezel", "bezel_edge", "screen", "led", "cap",
                                            "label", "label_lit")}
        pal["FACE"] = {b: r(c[f"face_{b.lower()}"]) for b in "XYAB"}
    except (KeyError, ValueError):
        return None
    return pal


class Painter:
    """Mixin: pixel-art helpers and the handheld. self.pal is the palette (DARK or status_palette())."""

    extra_width = 0
    layout = LAYOUTS["rg35xx-h"]
    show_sticks = 2
    stick_clicks = True
    show_rear = True  # back-button tabs: idle, or lit while pressed
    rear_mid_y = PH // 2

    def controls_bounds(self):
        """Canvas crop for Controls, with room for its shoulder and small-button labels."""
        x, y, w, h, _ = self.layout.body
        if self.layout.grips:
            # The trigger tabs fit in the space beside the curved top corners.
            return 2, y - 13, PW - 4, h + 15
        if self.layout.rear:
            top = (self.layout.lid or self.layout.body)[1] - 2
            return x - 32, top, w + 64, y + h + 2 - top
        top = y - 13
        return x - 4, top, w + 8 + self.extra_width, y + h + 2 - top

    def small_buttons(self):
        return (("select", self.layout.select), ("start", self.layout.start))

    def face_label_size(self):
        return min(15, self.layout.face[3] * 2 + 2)

    def rear_buttons(self):
        if not self.layout.rear:
            return ()
        bx, by, _, _, _ = self.layout.body
        if self.layout.grips:
            # CubeXX triggers sit beside the front bumpers, above the flared grips.
            x, y = bx - 5, by + 4
        else:
            x, y = bx - TAB_BODY_GAP - TAB_W // 2 - 1, self.rear_mid_y
        step = TAB_H + TAB_GAP
        top = y - (len(self.layout.rear) - 1) * step // 2
        return tuple((f"{side}{number}", cx, top + i * step)
                     for side, cx in (("l", x), ("r", PW - 1 - x))
                     for i, number in enumerate(self.layout.rear))

    def bumpers(self):
        """CubeXX front bumpers, in half-resolution canvas coordinates."""
        if not self.layout.grips:
            return ()
        x, y, w, _, _ = self.layout.body
        outer, inner = min(BUMPER_LEFT), max(BUMPER_RIGHT)
        top = y - len(BUMPER_TOP)
        bottom = top + len(BUMPER_LEFT)
        return (("l1", (x + outer, top, x + inner, bottom)),
                ("r1", (x + w - inner, top, x + w - outer, bottom)))

    def shoulders(self):
        """Corner caps and slanted inner tabs, from left to right."""
        if not self.layout.triggers:
            return ()
        x, _, w, _, _ = self.layout.body
        left, right = self.layout.triggers
        right = tuple(self.expanded_x(pos) for pos in right)
        return (("l1", (x - 1, left[0] + 3), left),
                ("r1", (right[1] - 3, x + w + self.extra_width + 1), right))

    def face_centres(self):
        fx, fy, gap, _ = self.layout.face
        fx = self.expanded_x(fx)
        return (("X", (fx, fy - gap)), ("A", (fx + gap, fy)),
                ("B", (fx, fy + gap)), ("Y", (fx - gap, fy)))

    def button_tags(self):
        """Shoulder and small-button labels for the Controls crop."""
        small = tuple((name.capitalize(), self.expanded_x(bx), by + self.layout.tag_offset)
                      for name, (bx, by) in self.small_buttons())
        if not self.layout.triggers:
            return tuple((name.upper(), (l + r - 1) // 2, top - 5)
                         for name, (l, top, r, _) in self.bumpers()) + small
        x, y, w, _, _ = self.layout.body
        cap_up, tab_up = self.layout.shoulder_heights
        left, right = self.layout.triggers
        return (("L2", sum(left) / 2, y - tab_up - 5),
                ("R2", self.expanded_x(sum(right) / 2), y - tab_up - 5),
                ("L1", x + 4, y - cap_up - 5),
                ("R1", self.expanded_x(x + w - 4), y - cap_up - 5),
                *small)

    def _sticks(self):
        """The sticks drawn: (centre, name of its click), left first. show_sticks may be a count or,
        from older callers, True / False (two sticks / none)."""
        n = self.show_sticks
        n = 2 if n is True else 0 if n is False else int(n)
        return tuple(zip(self.layout.sticks[:n], ("l3", "r3")))

    def _stick_caps(self, sticks):
        """Use the same pixel offsets and highlights for drawing and deciding when to redraw."""
        for i, ((x, y, radius), btn) in enumerate(self._sticks()):
            ax, ay = sticks[2 * i], sticks[2 * i + 1]
            travel = round(radius * 6 / 19)
            ox, oy = round((ax - 128) / 128 * travel), round((ay - 128) / 128 * travel)
            lit = self.stick_clicks and self.pressed(btn)
            moved = abs(ax - 128) > 12 or abs(ay - 128) > 12
            edge = self.pal["LIT_EDGE"] if lit or moved else self.pal["PART_EDGE"]
            yield (x, y, radius), btn, ox, oy, lit, edge

    def expanded_x(self, x):
        """Move the right-hand controls outward as the body and its screen get wider."""
        return x + self.extra_width if self.layout.spread and x > PW // 2 else x

    def idle_button_fill(self, name, color):
        """Fill for an unpressed button. Controls can tint editable buttons."""
        return color

    # pixel-art helpers (canvas coordinates, whole pixels, no antialiasing)
    @staticmethod
    def rect(cr, x, y, w, h, fill, edge=None):
        cr.rectangle(x, y, w, h)
        src(cr, fill)
        cr.fill()
        if edge:
            src(cr, edge)
            cr.rectangle(x + 0.5, y + 0.5, w - 1, h - 1)
            cr.set_line_width(1)
            cr.stroke()

    def clip_outside(self, cr, path_fn):
        """Intersect the clip with 'everything outside path_fn's shape' (even-odd with the canvas)."""
        import cairo

        cr.new_path()
        path_fn(cr)                                   # (may start its own path: add the canvas after)
        cr.rectangle(-10, -10, PW + self.extra_width + 20, PH + 20)
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        cr.clip()
        cr.set_fill_rule(cairo.FILL_RULE_WINDING)

    def body_path(self, cr):
        x, y, w, h, r = self.layout.body
        self.rrect_path(cr, x, y, w + self.extra_width, h, r)

    @staticmethod
    def _panel(cr, paths, x, y, fill, edge, mirror=False):
        import cairo

        outer, inner = paths
        cr.save()
        cr.translate(x, y)
        if mirror:
            cr.scale(-1, 1)
        cr.new_path()
        cr.append_path(outer)
        src(cr, fill)
        cr.fill_preserve()
        cr.append_path(inner)
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        src(cr, edge)
        cr.fill()
        cr.restore()

    def tab_path(self, cr, x0, x1):
        y = self.layout.body[1]
        up = self.layout.shoulder_heights[1]
        cr.move_to(x0, y + 2)
        cr.line_to(x0 + 2, y - up + 1)
        cr.line_to(x0 + 3, y - up)
        cr.line_to(x1 - 3, y - up)
        cr.line_to(x1 - 2, y - up + 1)
        cr.line_to(x1, y + 2)
        cr.close_path()

    @staticmethod
    def cross_path(cr, cx, cy, a, h):
        """Plus shape covering pixels cx-a..cx+a x cy-h..cy+h and cx-h..cx+h x cy-a..cy+a."""
        l, r, t, b = cx - a, cx + a + 1, cy - a, cy + a + 1
        il, ir, it, ib = cx - h, cx + h + 1, cy - h, cy + h + 1
        cr.move_to(il, t)                             # new sub-path (don't join the previous one)
        for x, y in ((ir, t), (ir, it), (r, it), (r, ib), (ir, ib), (ir, b), (il, b),
                     (il, ib), (l, ib), (l, it), (il, it)):
            cr.line_to(x, y)
        cr.close_path()

    @staticmethod
    def rrect_path(cr, x, y, w, h, r):
        cr.new_path()
        cr.arc(x + w - r, y + r, r, -1.5708, 0)
        cr.arc(x + w - r, y + h - r, r, 0, 1.5708)
        cr.arc(x + r, y + h - r, r, 1.5708, 3.1416)
        cr.arc(x + r, y + r, r, 3.1416, 4.7124)
        cr.close_path()

    @staticmethod
    def fill_path(cr, fill, edge=None):
        src(cr, fill)
        if edge:
            cr.fill_preserve()
            src(cr, edge)
            cr.set_line_width(1)
            cr.stroke()
        else:
            cr.fill()

    def rrect(self, cr, x, y, w, h, r, fill, edge=None):
        self.rrect_path(cr, x, y, w, h, r)
        self.fill_path(cr, fill, edge)

    @staticmethod
    def circle(cr, x, y, r, fill, edge=None, odd=False):
        """odd=True: centre on pixel (x, y) itself -> 2r+1 px wide, symmetric around that pixel.
        Otherwise the centre is the corner between pixels (2r wide)."""
        cr.new_path()
        c = 0.5 if odd else 0
        cr.arc(x + c, y + c, r, 0, 6.2832)
        src(cr, fill)
        if edge:
            cr.fill_preserve()
            src(cr, edge)
            cr.set_line_width(1)
            cr.stroke()
        else:
            cr.fill()

    def _draw_lid(self, cr):
        p = self.pal
        x, y, w, h, r = self.layout.lid
        self._panel(cr, _shell_paths(w, h, r), x, y, p["BODY"], p["BODY_EDGE"])
        top = y + h
        height = self.layout.body[1] - top
        self._panel(cr, _shell_paths(w - 2, height, 3), x + 1, top, p["BODY_SHADE"], p["BODY_EDGE"])
        self.rect(cr, x + 3, top + 2, w - 6, height - 4, p["BODY"])
        for offset in (7, 13):
            self.rect(cr, x + offset, top, 1, height, p["BODY_EDGE"])
            self.rect(cr, x + w - 1 - offset, top, 1, height, p["BODY_EDGE"])
        self.rect(cr, x + w // 2 - 1, top, 2, height, p["BODY_EDGE"])

    def _draw_speaker(self, cr):
        p = self.pal
        x, y = self.layout.speaker
        if self.layout.lid:
            for dx in range(-6, 7, 4):
                for dy in range(-6, 7, 4):
                    self.rect(cr, x + dx, y + dy, 1, 1, p["PART_EDGE"])
        else:
            self.circle(cr, x, y, 12, p["BODY_SHADE"], p["PART_EDGE"])
            self.circle(cr, x, y, 10, p["PART"], p["BODY_EDGE"])
            cr.save()
            cr.arc(x, y, 8, 0, 6.2832)
            cr.clip()
            for dx in range(-12, 13, 4):
                cr.move_to(x + dx - 8, y + 8)
                cr.line_to(x + dx + 8, y - 8)
            src(cr, p["PART_EDGE"])
            cr.set_line_width(1)
            cr.stroke()
            cr.restore()

    def _mark(self, cr, label, x, y, lit):
        """Keep small printed marks on the same pixel grid as their buttons."""
        p = self.pal
        width = sum(len(MARKS[c][0]) for c in label) + len(label) - 1
        x -= width // 2
        for c in label:
            for row, line in enumerate(MARKS[c]):
                for col, pixel in enumerate(line):
                    if pixel == "1":
                        cr.rectangle(x + col, y + row - 2, 1, 1)
            x += len(MARKS[c][0]) + 1
        src(cr, p["LABEL_LIT"] if lit else (p["LABEL"] or p["LIT"]))
        cr.fill()

    def _pill(self, cr, x, y, w, h, fill, edge):
        self._panel(cr, _pill_paths(w, h), x - w, y - h, fill, edge)

    def _draw_small_buttons(self, cr):
        p = self.pal
        for name, (x, y) in self.small_buttons():
            x = self.expanded_x(x)
            lit = self.pressed(name)
            fill = p["LIT"] if lit else self.idle_button_fill(name, p["PART"])
            edge = p["LIT_EDGE"] if lit else p["PART_EDGE"]
            if self.layout.pill:
                w, h, rise = self.layout.pill
                if not rise:
                    self._pill(cr, x, y, w, h, fill, edge)
                    continue
                # Centre the two round ends on pixels, as for the face buttons.
                cr.new_path()
                cr.arc(x + w - h + 0.5, y - rise + 0.5, h, -1.5708, 1.5708)
                cr.arc(x - w + h + 0.5, y + rise + 0.5, h, 1.5708, 4.7124)
                cr.close_path()
                self.fill_path(cr, fill, edge)
            elif self.layout.lid:
                self._pill(cr, x, y, 6, 6, p["BODY_SHADE"], p["BODY_EDGE"])
                self._pill(cr, x, y, 4, 4, fill, edge)
            else:
                self.circle(cr, x, y, 4, fill, edge)
        if self.layout.function:
            x, y, radius, letter = self.layout.function
            lit = self.pressed("f")
            self._pill(cr, x, y, radius, radius,
                       p["LIT"] if lit else self.idle_button_fill("f", p["PART"]),
                       p["LIT_EDGE"] if lit else p["PART_EDGE"])
            if letter:
                self._mark(cr, letter, x, y, lit)

    def _draw_rear_buttons(self, cr, trig):
        p = self.pal
        # Controls and the status screen both show the back buttons: idle, or lit while pressed.
        for name, x, y in self.rear_buttons():
            lit = self.pressed(name) if name.endswith("1") else trig[0 if name == "l2" else 1] > 0
            if self.show_rear or lit:
                self._pill(cr, x, y, TAB_W // 2, TAB_H // 2,
                           p["LIT"] if lit else self.idle_button_fill(name, p["PART"]),
                           p["LIT_EDGE"] if lit else p["PART_EDGE"])
                self._mark(cr, name.upper(), x, y, lit)

    def _draw_bumpers(self, cr):
        p = self.pal
        x, _, w, _, _ = self.layout.body
        for name, (_, top, _, _) in self.bumpers():
            lit = self.pressed(name)
            self._panel(cr, _bumper_paths(), x if name == "l1" else x + w, top,
                        p["LIT"] if lit else self.idle_button_fill(name, p["PART"]),
                        p["LIT_EDGE"] if lit else p["PART_EDGE"], mirror=name == "r1")

    def draw_handheld(self, cr):
        import cairo

        cr.set_antialias(cairo.ANTIALIAS_NONE)
        P = self.pal
        _, hat, sticks, trig = self.report()
        layout = self.layout
        bx, by, bw, bh, br = layout.body
        cap_up, _ = layout.shoulder_heights
        width = bw + self.extra_width
        shoulders = self.shoulders()
        if layout.lid:
            self._draw_lid(cr)
        self._draw_rear_buttons(cr, trig)
        self._draw_bumpers(cr)
        # L1 / R1: corner caps. Outer shape = the body's rounded rect raised by L1_UP at the top
        # with radius L1_R, so it is L1_UP thick on top and tapers to 0 down the side. Each cap
        # runs under the L2/R2 tab (drawn next, in front), so its top outline meets the tab's
        # slanted side and the two read as one continuous line.
        for name, (x0, x1), tab in shoulders:
            lit = self.pressed(name)
            cr.save()
            cr.rectangle(x0, by - cap_up - 1, x1 - x0, br + cap_up + 1)
            cr.clip()
            self.clip_outside(cr, self.body_path)                   # only the part above the body
            self.clip_outside(cr, lambda c: self.tab_path(c, *tab))  # ... and not under the tab
            self.rrect_path(cr, bx, by - cap_up, width, bh + cap_up, br)
            self.fill_path(cr, P["LIT"] if lit else self.idle_button_fill(name, P["PART"]),
                           P["LIT_EDGE"] if lit else P["PART_EDGE"])
            cr.restore()
        # L2 / R2: slanted tabs above the top edge (the body drawn next covers their base)
        for (name, _, (x0, x1)), value in zip(shoulders, trig):
            name = name[0] + "2"
            lit = value > 0
            cr.save()
            self.clip_outside(cr, self.body_path)
            cr.new_path()
            self.tab_path(cr, x0, x1)
            self.fill_path(cr, P["LIT"] if lit else self.idle_button_fill(name, P["PART"]),
                           P["LIT_EDGE"] if lit else P["PART_EDGE"])
            cr.restore()
        # body
        if layout.spread:
            self.body_path(cr)
            self.fill_path(cr, P["BODY"], P["BODY_EDGE"])
        else:
            paths = _shell_paths(bw, bh, br, layout.bottom_right, layout.grips)
            self._panel(cr, paths, bx, by, P["BODY"], P["BODY_EDGE"])
        # screen with its black bezel
        sx, sy, sw, sh = layout.screen
        sw += self.extra_width
        b = layout.bezel
        self.rect(cr, sx - b, sy - b, sw + 2 * b, sh + 2 * b, P["BEZEL"], P["BEZEL_EDGE"])
        self.rect(cr, sx, sy, sw, sh, P["SCREEN"])
        self._draw_front_controls(cr, hat, sticks)

    def _draw_front_controls(self, cr, hat, sticks):
        import cairo

        P = self.pal
        layout = self.layout
        hat_dir = HAT_DIRS.get(hat, "")
        if layout.speaker:
            self._draw_speaker(cr)
        for x, y, w, h in layout.leds:
            self.rect(cr, self.expanded_x(x), y, w, h, P["LED"])
        # D-pad (upper left): one plus shape, 2*A+1 px long and T px thick (both odd, so the
        # centre pixel is DPAD itself). Edge = the 1 px ring between the plus and the plus inset
        # by 1 px (even-odd), fill = the inset plus: no seam where the bars cross, and nothing is
        # painted twice (matters for the translucent light-theme style).
        cx, cy, A, h = layout.dpad
        T = 2 * h + 1
        if layout.dpad_well:
            self.circle(cr, cx, cy, layout.dpad_well, P["BODY_SHADE"], P["PART_EDGE"], odd=True)
        if layout.face_well:
            self.circle(cr, *layout.face[:2], layout.face_well, P["BODY_SHADE"], P["PART_EDGE"], odd=True)
        cr.new_path()
        self.cross_path(cr, cx, cy, A, h)
        self.cross_path(cr, cx, cy, A - 1, h - 1)
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        src(cr, P["PART_EDGE"])
        cr.fill()
        cr.set_fill_rule(cairo.FILL_RULE_WINDING)
        self.cross_path(cr, cx, cy, A - 1, h - 1)
        src(cr, P["PART"])
        cr.fill()
        arms = {"u": (cx - h + 1, cy - A + 1, T - 2, A - h - 1), "d": (cx - h + 1, cy + h + 1, T - 2, A - h - 1),
                "l": (cx - A + 1, cy - h + 1, A - h - 1, T - 2), "r": (cx + h + 1, cy - h + 1, A - h - 1, T - 2)}
        for d, (x, y, w, hh) in arms.items():
            fill = P["LIT"] if d in hat_dir else self.idle_button_fill(ARMS[d], P["PART"])
            if fill != P["PART"]:
                self.rect(cr, x, y, w, hh, fill)
        # face buttons (upper right): X top, A right, B bottom, Y left, as printed on the handheld
        radius = layout.face[3]
        self.face = {}
        for label, (x, y) in self.face_centres():
            lit = self.pressed(FACE[label])
            fill = P["FACE"][label] if lit else self.idle_button_fill(label.lower(), P["PART"])
            self.circle(cr, x, y, radius, fill, P["LIT_EDGE"] if lit else P["PART_EDGE"], odd=True)
            self.face[label] = (x, y, lit)
        # sticks (lower left / lower right): recessed ring + cap that moves
        for (x, y, radius), btn, ox, oy, lit, edge in self._stick_caps(sticks):
            x = self.expanded_x(x)
            if layout.stick_surround:
                r = layout.stick_surround
                self.rrect(cr, x - r, y - r, r * 2, r * 2, 5, P["BODY_SHADE"], P["BODY_EDGE"])
            self.circle(cr, x, y, radius, P["BODY_SHADE"], P["PART_EDGE"])
            self.circle(cr, x + ox, y + oy, round(radius * 12 / 19),
                        P["LIT"] if lit else self.idle_button_fill(btn, P["PART"]), edge)
            self.circle(cr, x + ox, y + oy, round(radius * 8 / 19), P["LIT"] if lit else self.idle_button_fill(btn, P["CAP"]))
        self._draw_small_buttons(cr)

    def hit_areas(self):
        """Button -> clickable rectangle on the canvas."""
        reach = self.layout.face[3] + 2
        if not self.layout.spread:
            reach = self.layout.face[2] // 2
        areas = {label.lower(): (x - reach, y - reach, x + reach + 1, y + reach + 1)
                 for label, (x, y) in self.face_centres()}
        if self.stick_clicks:
            for (x, y, radius), name in self._sticks():
                x = self.expanded_x(x)
                reach = radius + 1
                areas[name] = (x - reach, y - reach, x + reach, y + reach)
        # Keep the central pair distinct even on the narrow shells.
        reach = min(9, (self.layout.start[0] - self.layout.select[0] - 1) // 2)
        for name, (x, y) in self.small_buttons():
            x = self.expanded_x(x)
            areas[name] = (x - reach, y - 7, x + reach, y + 7)
        if self.layout.function:
            x, y, radius, _ = self.layout.function
            r = radius + 3
            areas["f"] = (x - r, y - r, x + r, y + r)
        for name, x, y in self.rear_buttons():
            w, h = TAB_W // 2 + 1, TAB_H // 2 + 1
            areas[name] = (x - w, y - h, x + w, y + h)
        for name, (l, t, r, b) in self.bumpers():
            areas[name] = (l, t - 7, r, b)
        by = self.layout.body[1]
        cap_up, tab_up = self.layout.shoulder_heights
        shoulders = self.shoulders()
        for name, _, (tab_left, tab_right) in shoulders:
            areas[name[0] + "2"] = (tab_left, by - tab_up - 6, tab_right, by + 2)
        for name, (x0, x1), (tab_left, tab_right) in shoulders:
            if name == "l1":
                areas[name] = (x0 - 1, by - cap_up - 6, tab_left - 1, by + 10)
            else:
                areas[name] = (tab_right + 1, by - cap_up - 6, x1 + 1, by + 10)
        return areas

    def damage_areas(self):
        """Bounds of the animated fills, as exclusive rectangles on the canvas."""
        _, y, _, _, radius = self.layout.body
        cap_up, tab_up = self.layout.shoulder_heights
        areas = {name: (x0, y - cap_up - 1, x1, y + radius)
                 for name, (x0, x1), _ in self.shoulders()}
        for name, _, (x0, x1) in self.shoulders():
            areas[name[0] + "2"] = (x0 - 1, y - tab_up - 1, x1 + 1, y + 3)
        for name, x, y in self.rear_buttons():
            w, h = TAB_W // 2, TAB_H // 2
            areas[name] = (x - w, y - h, x + w + 1, y + h + 1)
        areas.update(self.bumpers())
        for label, (x, y) in self.face_centres():
            r = self.layout.face[3]
            areas[label.lower()] = (x - r, y - r, x + r + 1, y + r + 1)
        w, h, rise = self.layout.pill or (4, 4, 0)
        # Only the original H uses even-sized Select and Start buttons.
        odd = 0 if self.layout.spread else 1
        for name, (x, y) in self.small_buttons():
            x = self.expanded_x(x)
            areas[name] = (x - w, y - h - rise, x + w + odd, y + h + rise + odd)
        if self.layout.function:
            x, y, r, _ = self.layout.function
            areas["f"] = (x - r, y - r, x + r + 1, y + r + 1)
        if self.stick_clicks:
            for (x, y, radius), name in self._sticks():
                x = self.expanded_x(x)
                r = round(radius * 12 / 19)  # Controls uses centred caps.
                areas[name] = (x - r, y - r, x + r, y + r)
        return areas
