"""The button test on the Buttons tab: the drawing lights what is pressed, and nothing pressed does
anything else. The input daemon holds the gamepad, so it does the work: this asks for a test with a
file in the runtime directory and reads the answer from another (docs/services/input-daemon.md,
"Button test")."""
import json
import os
import time

from . import actions as A

RUNTIME = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
WANT = "rg35xxh-controls-test.want"
FEED = "rg35xxh-controls-test"
ANSWER_SECONDS = 2.0        # no answer for this long: the input daemon isn't running
WARN_SECONDS = 10           # the line counts down from here
KEEP_MS, READ_MS = 1000, 50


class Request:
    """One test, asked for with an id of its own, so an old answer is never taken for a new one."""
    NAMES = WANT, FEED

    def __init__(self, runtime=None, clock=time.monotonic):
        self.want, self.feed = (os.path.join(runtime or RUNTIME, n) for n in self.NAMES)
        self.clock = clock
        self.id = str(time.monotonic_ns())
        self.last_answer = clock()
        self.answered = False
        self.keep()

    def text(self):
        return f"{self.id} {self.clock()}"

    def keep(self):
        """Every second: the daemon stops 2 s after the last one."""
        with open(self.want + ".tmp", "w") as f:
            f.write(self.text() + "\n")
        os.replace(self.want + ".tmp", self.want)

    def read(self):
        """The daemon's answer to this request, or None (not there yet, or for another test)."""
        try:
            with open(self.feed) as f:
                data = json.loads(f.readline() or "null")
        except (OSError, ValueError, RecursionError):
            data = None
        if not isinstance(data, dict) or data.get("id") != self.id:
            return None
        now = self.clock()
        if self.NAMES[0] == WANT:          # calibration has its own request and answer format
            # Re-reading an unchanged answer must never extend its lifetime.
            at = data.get("at")
            if type(at) not in (int, float) or not now - ANSWER_SECONDS < at <= now:
                return None
            self.last_answer = at
        else:
            self.last_answer = now
        self.answered = True
        return data

    def silent(self):
        return self.clock() - self.last_answer >= ANSWER_SECONDS

    def close(self):
        try:
            os.unlink(self.want)
        except OSError:
            pass


def short_name(button):
    """ "L3 (press left stick)" -> "L3", "Power (tap)" -> "Power"."""
    return A.button_name(button).split(" (")[0]


def line(data):
    """(buttons, hint) for the line under the drawing."""
    held, last, left = data.get("held") or [], data.get("last"), data.get("left", WARN_SECONDS + 1)
    if held:
        order = list(A.BUTTON_NAMES)
        names = " + ".join(short_name(b) for b in sorted(held, key=lambda b: order.index(b) if b in order else 99))
    else:
        names = f"Last: {short_name(last)}" if last else "Press a button: it stays marked"
    if left <= WARN_SECONDS and not held:
        return names, f"Stops in {left} s without a press"
    return names, "Hold Start or Select to stop"
