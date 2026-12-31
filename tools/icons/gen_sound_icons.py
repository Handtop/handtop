"""The Sound app's icons for Handtop dark and light (pixel art, nearest-neighbour).

  app-sound[-light].png         app drawer, 56x56 (28x28 art x2): a loudspeaker with blue sound waves
  sound-<where>[-light].png     taskbar, 23x23, no frame: where sound plays now
      speaker (two waves; -medium: one; -low: none), headphones,
      display, bluetooth (headphones with blue ear cups), muted

Usage: python3 gen_sound_icons.py <icon folder>      (overlay/usr/local/share/rg35xxh/icons)"""
import math
import sys

from PIL import Image

WHITE, SHADE, DARK = (240, 242, 246), (176, 184, 198), (110, 120, 138)
BLUE, BLUE_DEEP = (96, 160, 250), (74, 140, 230)
GREY, RED, SCREEN, INK = (128, 137, 152), (232, 84, 76), (30, 36, 48), (30, 36, 48)
LIGHT = {WHITE: (44, 52, 68), SHADE: (84, 94, 114), DARK: (120, 130, 148), BLUE: (61, 104, 176),
         BLUE_DEEP: (61, 104, 176), GREY: (136, 144, 158), RED: (200, 48, 44), SCREEN: (222, 230, 242)}


class Art:
    def __init__(self, size):
        self.size, self.points = size, {}

    def box(self, x0, y0, x1, y1, color):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self.points[(x, y)] = color

    def horn(self, x, middle, box, half, cone, color, shade):
        """A loudspeaker from the side: the magnet, then a cone that opens to the right."""
        self.box(x, middle - half, x + box - 1, middle + half, shade)
        for i in range(cone):
            grow = half + 1 + i
            self.box(x + box + i, middle - grow, x + box + i, middle + grow, color)

    def wave(self, middle, steps, color):
        """A sound wave, 2 wide. steps: (rows from the middle, x), from the middle outwards."""
        row = 0
        for until, x in steps:
            for r in range(row, until + 1):
                for y in (middle - r, middle + r):
                    self.points[(x, y)] = self.points[(x + 1, y)] = color
            row = until + 1

    def image(self, scale=1, light=False):
        image = Image.new("RGBA", (self.size, self.size), (0, 0, 0, 0))
        for (x, y), color in self.points.items():
            if 0 <= x < self.size and 0 <= y < self.size:
                image.putpixel((x, y), (LIGHT[color] if light else color) + (255,))
        return image.resize((self.size * scale,) * 2, Image.NEAREST)


def app():
    art = Art(28)
    art.horn(2, 14, 4, 3, 7, WHITE, SHADE)
    art.box(12, 4, 13, 24, SHADE)                         # the rim, in shadow
    art.wave(14, ((2, 18), (4, 17), (5, 16)), BLUE)
    art.wave(14, ((3, 23), (6, 22), (8, 21), (9, 20), (10, 19)), BLUE)
    return art


def speaker(color=WHITE, waves=2):
    art = Art(23)
    art.horn(2, 11, 3, 2, 6, color, color)
    if waves:
        art.wave(11, ((2, 14), (3, 13)), color)
    if waves == 2:
        art.wave(11, ((3, 19), (5, 18), (7, 17)), color)
    return art


def muted():
    art = speaker(GREY, waves=0)
    for i in range(6):
        for dx in (0, 1):
            art.points[(14 + i + dx, 8 + i)] = art.points[(14 + i + dx, 13 - i)] = RED
    return art


def headphones(cups=WHITE):
    art = Art(23)
    for y in range(3, 13):                                # the band
        for x in range(23):
            if 7.4 <= math.hypot(x - 11, y - 11) < 8.7:
                art.points[(x, y)] = WHITE
    for x0, x1 in ((2, 5), (17, 20)):                     # ear cups
        art.box(x0, 12, x1, 18, cups)
    for x, y in ((2, 12), (2, 18), (20, 12), (20, 18)):
        art.points.pop((x, y), None)
    return art


def display():
    art = Art(23)
    art.box(1, 3, 21, 16, WHITE)
    art.box(2, 4, 20, 15, SCREEN)
    art.box(9, 17, 13, 17, WHITE)
    art.box(7, 18, 15, 18, WHITE)
    art.box(6, 8, 7, 11, WHITE)                           # a loudspeaker on the screen
    art.box(8, 7, 8, 12, WHITE)
    art.box(9, 6, 9, 13, WHITE)
    for x, y0, y1 in ((12, 8, 11), (15, 7, 12)):
        art.box(x, y0, x, y1, BLUE)
    art.points[(11, 7)] = art.points[(11, 12)] = BLUE
    art.points[(14, 6)] = art.points[(14, 13)] = BLUE
    return art


def taskbar():
    return {"speaker": speaker(), "speaker-medium": speaker(waves=1), "speaker-low": speaker(waves=0),
            "headphones": headphones(), "display": display(), "bluetooth": headphones(BLUE_DEEP),
            "muted": muted()}


def main(folder):
    for light in (False, True):
        end = "-light" if light else ""
        app().image(2, light).save(f"{folder}/app-sound{end}.png", optimize=True)
        for name, art in taskbar().items():
            art.image(1, light).save(f"{folder}/sound-{name}{end}.png", optimize=True)


if __name__ == "__main__":
    main(sys.argv[1])
