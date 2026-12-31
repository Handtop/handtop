"""The Sound icons of the themes with smooth shapes (Glass, Signal, Christmas), drawn with gen_glass.V."""


def speaker(v, colour, wave, waves=2, x=0.0, y=0.0, k=1.0, width=1.9):
    """A loudspeaker with 0-2 waves on a 23 px grid, moved to (x, y) and enlarged k times."""
    at = lambda *points: [(x + a * k, y + b * k) for a, b in points]        # noqa: E731
    body = at((2.5, 8.6), (5.6, 8.6), (10.4, 4.6), (10.4, 18.4), (5.6, 14.4), (2.5, 14.4))
    v.poly(body, colour)
    v.line(body + body[:2], 0.9 * k, colour)                                # soft corners
    for radius, spread in ((5.0, 38), (9.2, 42))[:waves]:
        v.arc(x + 9.6 * k, y + 11.5 * k, radius * k, -spread, spread, width, wave)


def headphones(v, colour, cups, width=1.9):
    v.arc(11.5, 12, 8, 180, 360, width, colour)
    v.line([(3.5, 12), (3.5, 15)], width, colour)
    v.line([(19.5, 12), (19.5, 15)], width, colour)
    v.rrect(2.2, 12.4, 6.8, 19, 1.4, fill=cups)
    v.rrect(16.2, 12.4, 20.8, 19, 1.4, fill=cups)


def display(v, colour, wave, stand, width=1.8):
    v.rrect(1.6, 3, 21.4, 16.4, 1.8, outline=colour, width=width)
    v.line([(11.5, 16.4), (11.5, 19.6)], width, stand)
    v.line([(7.6, 19.6), (15.4, 19.6)], width, stand)
    speaker(v, colour, wave, 1, 5.4, 3.9, 0.5, 1.4)


def muted(v, grey, red, width=2.0):
    speaker(v, grey, grey, 0)
    v.line([(14.4, 8.6), (20.2, 14.4)], width, red)
    v.line([(14.4, 14.4), (20.2, 8.6)], width, red)


def taskbar(v, name, ink, accent, grey, red):
    """Draw the taskbar icon sound-<name> on the 23 px canvas v."""
    if name.startswith("speaker"):
        speaker(v, ink, ink, {"speaker": 2, "speaker-medium": 1, "speaker-low": 0}[name])
    elif name == "headphones":
        headphones(v, ink, ink)
    elif name == "bluetooth":
        headphones(v, ink, accent)
    elif name == "display":
        display(v, ink, accent, ink)
    else:
        muted(v, grey, red)
    return v.final()
