"""Pixel art shared by Controls and the External Controller status screen.

Drawn on a half-resolution canvas (PW x PH, whole pixels, no antialiasing) and shown scaled 2x.
Painter.draw_handheld() needs report() -> (buttons, hat, sticks, triggers) and pressed(name).
The colours come from the current theme's status.* entries (theme.env), with DARK as the fallback.
"""
from dataclasses import dataclass
from math import ceil, floor

PW, PH = 320, 240
SCALE = 2


@dataclass(frozen=True)
class Layout:
    body: tuple
    screen: tuple
    dpad: tuple
    face: tuple
    sticks: tuple
    select: tuple
    start: tuple
    led: tuple
    triggers: tuple
    shoulder_heights: tuple = (4, 6)
    lid: tuple | None = None
    round_dpad: bool = False
    spread: bool = False


LAYOUTS = {
    # Anbernic's RG35XX H product photo: ~2.07:1 body, large rounded corners,
    # 4:3 screen taking ~54% of the width. Keep the original canvas coordinates.
    "rg35xx-h": Layout(
        body=(30, 60, 260, 126, 18), screen=(90, 69, 140, 105),
        dpad=(61, 109, 20, 6), face=(260, 109, 14, 7),
        sticks=((61, 156, 19), (260, 156, 19)),
        select=(73, 80), start=(246, 80), led=(270, 83),
        triggers=((54, 77), (243, 266)), spread=True,
    ),
    # ports/evidence/rg35xx-sp.md and https://anbernic.com/products/rg35xxsp
    # Open clamshell, with the 4:3 display in the lid and the shoulder tabs by the hinge.
    "rg35xx-sp": Layout(
        body=(102, 127, 116, 62, 10), lid=(102, 52, 116, 76, 9),
        screen=(120, 56, 80, 60), dpad=(126, 151, 13, 4), face=(194, 151, 9, 5),
        sticks=(), select=(151, 172), start=(169, 172), led=(208, 177),
        triggers=((117, 132), (188, 203)), shoulder_heights=(3, 5),
    ),
    # ports/evidence/rg40xx-v.md and https://anbernic.com/products/rg-40xxv
    # A tall single shell, slim bezel, one stick at the lower left.
    "rg40xx-v": Layout(
        body=(115, 50, 90, 137, 10), screen=(120, 56, 80, 60),
        dpad=(135, 136, 13, 4), face=(185, 136, 9, 5),
        sticks=((134, 166, 11),), select=(151, 154), start=(169, 154), led=(160, 52),
        triggers=((131, 145), (175, 189)), shoulder_heights=(3, 5),
    ),
    # ports/evidence/rgcubexx.md and https://anbernic.com/products/rg-cubexx
    # Square display between the round D-pad and the grips, with both sticks below.
    "rgcubexx": Layout(
        body=(27, 43, 266, 154, 28), screen=(89, 49, 142, 142),
        dpad=(58, 96, 18, 6), face=(262, 96, 13, 7),
        sticks=((59, 145, 16), (261, 145, 16)),
        select=(56, 172), start=(264, 172), led=(280, 69),
        triggers=((58, 79), (241, 262)), round_dpad=True,
    ),
}


def layout_for(model_id):
    return LAYOUTS.get(model_id, LAYOUTS["rg35xx-h"])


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
BIT = {"xa": 0, "xb": 1, "xx": 2, "xy": 3, "l1": 4, "r1": 5, "select": 6, "start": 7, "l3": 8, "r3": 9}
FACE = {"X": "xy", "A": "xb", "B": "xa", "Y": "xx"}      # physical label -> Xbox button
HAT_DIRS = {0: "u", 1: "ur", 2: "r", 3: "dr", 4: "d", 5: "dl", 6: "l", 7: "ul"}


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

    def controls_bounds(self):
        """Canvas crop for Controls, with room for its shoulder and small-button labels."""
        x, y, w, h, _ = self.layout.body
        top = min(y - 13, self.layout.lid[1]) if self.layout.lid else y - 13
        return x - 4, top, w + 8 + self.extra_width, y + h + 2 - top

    def small_buttons(self):
        return (("select", self.layout.select), ("start", self.layout.start))

    def shoulders(self):
        """Corner caps and slanted inner tabs, from left to right."""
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
        x, y, w, _, _ = self.layout.body
        cap_up, tab_up = self.layout.shoulder_heights
        left, right = self.layout.triggers
        return (("L2", sum(left) / 2, y - tab_up - 5),
                ("R2", self.expanded_x(sum(right) / 2), y - tab_up - 5),
                ("L1", x + 4, y - cap_up - 5),
                ("R1", self.expanded_x(x + w - 4), y - cap_up - 5),
                *((name.capitalize(), self.expanded_x(bx), by + 8)
                  for name, (bx, by) in self.small_buttons()))

    def _sticks(self):
        """The sticks drawn: (centre, name of its click), left first. show_sticks may be a count or,
        from older callers, True / False (two sticks / none)."""
        n = self.show_sticks
        n = 2 if n is True else 0 if n is False else int(n)
        return tuple(zip(self.layout.sticks[:n], ("l3", "r3")))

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
    def rrect(cr, x, y, w, h, r, fill, edge=None):
        cr.new_path()
        cr.arc(x + w - r, y + r, r, -1.5708, 0)
        cr.arc(x + w - r, y + h - r, r, 0, 1.5708)
        cr.arc(x + r, y + h - r, r, 1.5708, 3.1416)
        cr.arc(x + r, y + r, r, 3.1416, 4.7124)
        cr.close_path()
        src(cr, fill)
        if edge:
            cr.fill_preserve()
            src(cr, edge)
            cr.set_line_width(1)
            cr.stroke()
        else:
            cr.fill()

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

    def draw_handheld(self, cr):
        import cairo

        cr.set_antialias(cairo.ANTIALIAS_NONE)
        P = self.pal
        _, hat, sticks, trig = self.report()
        hat_dir = HAT_DIRS.get(hat, "")
        layout = self.layout
        bx, by, bw, bh, br = layout.body
        cap_up, _ = layout.shoulder_heights
        width = bw + self.extra_width
        shoulders = self.shoulders()
        if layout.lid:
            self.rrect(cr, *layout.lid, P["BODY"], P["BODY_EDGE"])
            self.rrect(cr, bx + 32, by - 7, bw - 64, 9, 3, P["BODY_SHADE"], P["BODY_EDGE"])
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
            src(cr, P["LIT"] if lit else self.idle_button_fill(name, P["PART"]))
            cr.fill_preserve()
            edge = P["LIT_EDGE"] if lit else P["PART_EDGE"]
            src(cr, edge)
            cr.set_line_width(1)
            cr.stroke()
            cr.restore()
        # L2 / R2: slanted tabs above the top edge (the body drawn next covers their base)
        for (name, _, (x0, x1)), value in zip(shoulders, trig):
            name = name[0] + "2"
            lit = value > 0
            cr.save()
            self.clip_outside(cr, self.body_path)
            cr.new_path()
            self.tab_path(cr, x0, x1)
            src(cr, P["LIT"] if lit else self.idle_button_fill(name, P["PART"]))
            cr.fill_preserve()
            src(cr, (P["LIT_EDGE"] if lit else P["PART_EDGE"]))
            cr.set_line_width(1)
            cr.stroke()
            cr.restore()
        # body
        self.rrect(cr, bx, by, width, bh, br, P["BODY"], P["BODY_EDGE"])
        # screen with its black bezel
        sx, sy, sw, sh = layout.screen
        sw += self.extra_width
        self.rect(cr, sx - 3, sy - 3, sw + 6, sh + 6, P["BEZEL"], P["BEZEL_EDGE"])
        self.rect(cr, sx, sy, sw, sh, P["SCREEN"])
        # power LED
        x, y = layout.led
        self.rect(cr, self.expanded_x(x), y, 2, 2, P["LED"])
        # D-pad (upper left): one plus shape, 2*A+1 px long and T px thick (both odd, so the
        # centre pixel is DPAD itself). Edge = the 1 px ring between the plus and the plus inset
        # by 1 px (even-odd), fill = the inset plus: no seam where the bars cross, and nothing is
        # painted twice (matters for the translucent light-theme style).
        cx, cy, A, h = layout.dpad
        T = 2 * h + 1
        if layout.round_dpad:
            self.circle(cr, cx, cy, A + 2, P["BODY_SHADE"], P["PART_EDGE"], odd=True)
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
            if d in hat_dir:
                self.rect(cr, x, y, w, hh, P["LIT"])
        # face buttons (upper right): X top, A right, B bottom, Y left, as printed on the handheld
        radius = layout.face[3]
        self.face = {}
        for label, (x, y) in self.face_centres():
            lit = self.pressed(FACE[label])
            fill = P["FACE"][label] if lit else self.idle_button_fill(label.lower(), P["PART"])
            self.circle(cr, x, y, radius, fill, P["LIT_EDGE"] if lit else P["PART_EDGE"], odd=True)
            self.face[label] = (x, y, lit)
        # sticks (lower left / lower right): recessed ring + cap that moves
        for i, ((x, y, radius), btn) in enumerate(self._sticks()):
            ax, ay = sticks[2 * i], sticks[2 * i + 1]
            x = self.expanded_x(x)
            self.circle(cr, x, y, radius, P["BODY_SHADE"], P["PART_EDGE"])
            travel = round(radius * 6 / 19)
            ox, oy = round((ax - 128) / 128 * travel), round((ay - 128) / 128 * travel)
            lit = self.stick_clicks and self.pressed(btn)
            moved = abs(ax - 128) > 12 or abs(ay - 128) > 12
            self.circle(cr, x + ox, y + oy, round(radius * 12 / 19), P["LIT"] if lit else self.idle_button_fill(btn, P["PART"]),
                        P["LIT_EDGE"] if (lit or moved) else P["PART_EDGE"])
            self.circle(cr, x + ox, y + oy, round(radius * 8 / 19), P["LIT"] if lit else self.idle_button_fill(btn, P["CAP"]))
        # Select / Start: small round buttons above the D-pad and the face buttons
        for name, (x, y) in self.small_buttons():
            lit = self.pressed(name)
            self.circle(cr, self.expanded_x(x), y, 4, P["LIT"] if lit else self.idle_button_fill(name, P["PART"]),
                        P["LIT_EDGE"] if lit else P["PART_EDGE"])

    def hit_areas(self):
        """Button -> clickable rectangle on the canvas."""
        reach = self.layout.face[3] + 2
        areas = {label.lower(): (x - reach, y - reach, x + reach + 1, y + reach + 1)
                 for label, (x, y) in self.face_centres()}
        if self.stick_clicks:
            for (x, y, radius), name in self._sticks():
                x = self.expanded_x(x)
                reach = radius + 1
                areas[name] = (x - reach, y - reach, x + reach, y + reach)
        # Narrow shells put these two buttons closer together.
        for name, (x, y) in self.small_buttons():
            x = self.expanded_x(x)
            areas[name] = (x - 9, y - 7, x + 9, y + 7)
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
        for label, (x, y) in self.face_centres():
            r = self.layout.face[3]
            areas[label.lower()] = (x - r, y - r, x + r + 1, y + r + 1)
        for name, (x, y) in self.small_buttons():
            x = self.expanded_x(x)
            areas[name] = (x - 4, y - 4, x + 4, y + 4)
        if self.stick_clicks:
            for (x, y, radius), name in self._sticks():
                x = self.expanded_x(x)
                r = round(radius * 12 / 19)  # Controls uses centred caps.
                areas[name] = (x - r, y - r, x + r, y + r)
        return areas
