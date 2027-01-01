"""Listens to a microphone: its level for the bars, and its sound for the test. Nothing is written to
disk here. Reading a microphone switches a Bluetooth headset to call mode."""
from array import array
import logging
import math
import subprocess
import sys
from threading import Lock, Thread

from . import state

RATE = 48000
FLOOR = -54.0                 # dB shown as no bars
MOST = RATE * 2 * 30          # bytes kept at most (30 s)
RAW = ("--raw", "--format", "s16", "--rate", str(RATE), "--channels", "1")


def loudness(samples):
    """0 to 1 for the bars, from 16-bit samples: the peak, on a decibel scale."""
    peak = max((abs(s) for s in samples), default=0)
    if peak <= 0:
        return 0.0
    return min(max((20 * math.log10(peak / 32768) - FLOOR) / -FLOOR, 0.0), 1.0)


def stop_process(process):
    """Reap our child even if it didn't handle SIGTERM."""
    if not process or process.poll() is not None:
        return
    try:
        process.terminate()
        try:
            process.wait(2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(2)
    except (OSError, subprocess.SubprocessError) as e:
        logging.warning("stopping audio child: %s", e)


class Capture:
    """Records from a node until stop(). on_level is called from its thread, about 20 times a second."""

    def __init__(self, serial, on_level, keep=False):
        self.on_level, self.keep = on_level, keep
        self.data, self.lock, self.ended = bytearray(), Lock(), False
        try:
            # Only an explicit test may make a headset switch to call mode.
            props = state.OUR_STREAM if keep else state.METER_STREAM
            self.process = subprocess.Popen(
                ["pw-record", "--target", str(serial), *RAW, "-P", props, "-"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as e:
            logging.warning("pw-record: %s", e)
            self.process = None
            return
        Thread(target=self._read, daemon=True).start()

    def _read(self):
        rest = b""
        while True:
            chunk = self.process.stdout.read1(RATE // 20 * 2)
            if not chunk:
                return
            chunk = rest + chunk
            whole = len(chunk) & ~1
            rest, chunk = chunk[whole:], chunk[:whole]
            samples = array("h")
            samples.frombytes(chunk)
            if sys.byteorder == "big":
                samples.byteswap()
            with self.lock:
                if self.keep and len(self.data) < MOST:
                    self.data += chunk
            if not self.ended:
                self.on_level(loudness(samples))

    def forget(self):
        with self.lock:
            self.data.clear()

    def sound(self):
        with self.lock:
            return bytes(self.data)

    def stop(self):
        self.ended = True
        stop_process(self.process)
