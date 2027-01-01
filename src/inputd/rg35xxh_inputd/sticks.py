"""Stick calibration: how far each stick of this handheld really reaches, and what to make of it
(docs/services/input-daemon.md, "Stick calibration"). No evdev and no GTK: the input daemon applies
it, the Controls app measures and saves it.

Positions are in driver units around the centre, y down = +. A calibration is a stick's reach in
BINS directions; a position is divided by the reach in its direction, so the edge is 1.0 all round.
Without one, an axis is full at NOMINAL, each axis by itself, as it always was."""
import hashlib
import json
import logging
import math
import os
import statistics

from . import config

log = logging.getLogger("rg35xxh-inputd")

SIDES = (("left", "lx", "ly"), ("right", "rx", "ry"))
BINS = 32
# The H700 joypad driver used to cut each axis at 1800; with Handtop's patch it reports up to 3000
# (build/kernel/rocknix-joypad/0002-*). 1800 stays what counts as full without a calibration.
NOMINAL, WIDE = 1800, 3000
MIN_REACH, MAX_REACH = 0.5 * NOMINAL, 1.5 * WIDE      # anything else is not a measured stick
MARGIN = 0.98                   # full a little before the measured edge, so it is always reached
FILE, TRIAL = "sticks.json", "rg35xxh-controls-calibration-trial.json"
SERIAL = "/proc/device-tree/serial-number"
VERSION = 1


def nominal(info):
    """What counts as full on an axis (its AbsInfo) without a calibration."""
    half = (info.max - info.min) / 2.0
    return NOMINAL if half == WIDE else half


def plain(x, y, full=NOMINAL):
    """Position without a calibration: each axis cut by itself (so an edge that lies beyond full in
    every direction comes out as a square)."""
    return max(-1.0, min(1.0, x / full)), max(-1.0, min(1.0, y / full))


class Shape:
    """One stick's reach by direction."""

    def __init__(self, reach):
        # Check bounds before converting: a JSON integer can be too large for a float.
        if not isinstance(reach, list) or len(reach) != BINS or not all(
                isinstance(r, (int, float)) and MIN_REACH <= r <= MAX_REACH for r in reach):
            raise ValueError("not a stick's reach")
        self.reach = [float(r) for r in reach]

    def at(self, x, y):
        """Reach in the direction of x, y (between two measured directions: in proportion)."""
        a = math.atan2(y, x) / math.tau * BINS % BINS
        i = int(a)
        f = a - i
        return self.reach[i % BINS] * (1 - f) + self.reach[(i + 1) % BINS] * f

    def apply(self, x, y):
        r = math.hypot(x, y)
        if not r:
            return 0.0, 0.0
        k = min(1.0, r / (self.at(x, y) * MARGIN)) / r
        return x * k, y * k


class Recorder:
    """Collects a stick rolled around its edge. Every direction has to be passed PASSES times, near
    the edge; its reach is the middle one of what the passes reached."""
    PASSES = 2
    ON_EDGE = 0.45 * NOMINAL        # closer to the centre than this is not rolling
    NEAR = 0.75                     # a direction counts from this share of the others' reach

    def __init__(self):
        self.passes = [[] for _ in range(BINS)]
        self.bin = None

    def add(self, x, y):
        r = math.hypot(x, y)
        if r < self.ON_EDGE:
            self.bin = None
            return
        i = round(math.atan2(y, x) / math.tau * BINS) % BINS
        if i != self.bin:
            self.bin = i
            self.passes[i].append(r)
            del self.passes[i][:-8]
        else:
            self.passes[i][-1] = max(self.passes[i][-1], r)

    def _near(self, passes):
        # A short first pass and a full second pass mustn't average out to a completed roll.
        least = self.NEAR * max(passes)
        return [r for r in passes if r >= least]

    def reach(self):
        return [statistics.median(self._near(p)) if p else 0.0 for p in self.passes]

    def progress(self):
        """Per direction: 0 not yet near the edge, 1 passed once, PASSES measured well enough."""
        reach = self.reach()
        seen = [r for r in reach if r]
        # Repeated small circles agree too, so a direction also has to come near what normally
        # counts as full. A weak stick still gets there.
        least = self.NEAR * max(NOMINAL, statistics.median(seen) if seen else 0)
        return [min(self.PASSES, len(self._near(p))) if r >= least else 0 for p, r in zip(self.passes, reach)]

    def done(self):
        return min(self.progress()) == self.PASSES


def unevenness(points):
    """How far an edge is from a circle of radius 1, in percent (root mean square); points = its
    positions (x, y) in different directions."""
    return 100 * math.sqrt(sum((math.hypot(x, y) - 1) ** 2 for x, y in points) / len(points)) if points else 0.0


def edge(reach):
    """A reach as positions around the centre, one per direction."""
    return [(r * math.cos(math.tau * i / BINS), r * math.sin(math.tau * i / BINS)) for i, r in enumerate(reach)]


# ------------------------------------------------------------------------- files
def path():
    return os.path.join(config.controls_dir(), FILE)


def trial_path():
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), TRIAL)


def unit():
    """This handheld, without giving its serial number away. "" if it has none."""
    try:
        with open(SERIAL, "rb") as f:
            serial = f.read(64).strip(b"\0\n ")
    except OSError:
        return ""
    return hashlib.sha256(b"handtop sticks " + serial).hexdigest()[:16] if serial else ""


def to_json(shapes, expires=None):
    """shapes: {"left": Shape, ...}, empty = no calibration."""
    data = {"version": VERSION, "unit": unit(), "range": WIDE,
            "sticks": {side: [round(r) for r in s.reach] for side, s in shapes.items()}}
    if expires is not None:
        data["expires"] = expires
    return json.dumps(data) + "\n"


def _read(file):
    try:
        with open(file, encoding="utf-8") as f:
            # One enormous integer mustn't trip the JSON decoder's digit limit for both sticks.
            data = json.loads(f.read(16384), parse_int=lambda s: int(s) if len(s) <= 20 else None)
        if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != VERSION:
            raise ValueError("unknown version")
        if data.get("range") != WIDE or not isinstance(data.get("sticks"), dict):
            raise ValueError("invalid stick data or range")
        saved_unit = data.get("unit")
        if not isinstance(saved_unit, str):
            raise ValueError("missing unit")
        current = unit()
        if saved_unit and current and saved_unit != current:
            log.info("%s: made on another handheld, not used", file)
            return None
        return data
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError, OverflowError) as e:
        log.warning("%s: %s (ignored)", file, e)
        return None


def _shapes(data, file):
    """The calibration in data, if it was made on this handheld."""
    out = {}
    for side, _, _ in SIDES:
        reach = data["sticks"].get(side)
        if reach is not None:
            try:
                out[side] = Shape(reach)
            except (TypeError, ValueError, OverflowError):
                log.warning("%s: %s stick: not usable (ignored)", file, side)
    return out


def load(now=None):
    """(shapes in use, end of the trial they are on or None). A trial whose time is up is deleted, so
    it is undone even if the app is gone."""
    trial = _read(trial_path())
    if trial is not None:
        now = config.trial_clock() if now is None else now
        end = trial.get("expires")
        if isinstance(end, (int, float)) and now < end <= now + config.TRIAL_MAX_SECONDS:
            return _shapes(trial, trial_path()), end
        cancel_trial()
        log.info("calibration: trial ended without Keep, undone")
    data = _read(path())
    return ({} if data is None else _shapes(data, path())), None


def saved():
    """The kept calibration, without a trial."""
    data = _read(path())
    return {} if data is None else _shapes(data, path())


def cancel_trial():
    try:
        os.unlink(trial_path())
    except OSError:
        pass


def stamp():
    """Changes when one of the files does."""
    out = []
    for p in (path(), trial_path()):
        try:
            st = os.stat(p)
            out.append((st.st_ino, st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)
