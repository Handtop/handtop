#!/usr/bin/env python3
"""Make the "around you" test sound of the Sound app: something that circles the listener.

  python3 tools/sound/make_around.py KIND OUTPUT.wav        (then to Ogg Vorbis, see docs/apps/sound.md)

The source is generated here. Each ear hears it through the head measurements of MIT's KEMAR dummy head
(Bill Gardner and Keith Martin, MIT Media Lab, 1994: free to use, authors credited), which Debian's
libmysofa1 installs. Needs numpy, scipy and h5py."""
import sys
import wave

import h5py
import numpy as np
from scipy.signal import butter, fftconvolve, lfilter, minimum_phase, resample_poly, sosfilt

RATE = 48000
SOFA = "/usr/share/libmysofa/MIT_KEMAR_normal_pinna.sofa"
LAP, LAPS = 6.0, 2                                # seconds, times around


def head(path):
    """Impulse responses for every 5 degrees at ear height, clockwise from the front, at RATE."""
    with h5py.File(path) as f:
        ir, where, rate = f["Data.IR"][:], f["SourcePosition"][:], float(f["Data.SamplingRate"][0])
    assert rate == 44100
    level = np.abs(where[:, 1]) < 0.1
    ir, angle = ir[level], np.round(-where[level, 0]) % 360          # SOFA counts counterclockwise
    ir = np.stack([ir[int(np.argmin(np.abs(angle - a)))] for a in range(0, 360, 5)])
    # Headphones already have a flat response: take out what all directions share.
    size = 1024
    shared = np.sqrt((np.abs(np.fft.rfft(ir, size, axis=-1)) ** 2).mean(axis=(0, 1)))
    smooth = np.convolve(np.pad(shared, 8, mode="edge"), np.hanning(17) / np.hanning(17).sum(), "valid")
    inverse = 1 / np.maximum(smooth, smooth.max() * 0.05)
    taps = np.fft.irfft(inverse, size)
    taps = minimum_phase(np.roll(np.fft.irfft(inverse ** 2, size), size // 2)[1:], method="homomorphic", half=True)
    ir = np.stack([[np.convolve(e, taps) for e in pair] for pair in ir])
    return resample_poly(ir, 160, 147, axis=-1)


def band(x, low, high):
    return sosfilt(butter(2, [low, high], "band", fs=RATE, output="sos"), x)


def shaker(n, rng):
    """Shaker in eighths with a woodblock on every beat."""
    x, step = np.zeros(n), 0.25
    for k in range(int(n / RATE / step)):
        start, size = int(k * step * RATE), int(0.11 * RATE)
        t = np.arange(size) / RATE
        burst = band(rng.standard_normal(size), 3500, 14000) * np.minimum(t / 0.012, 1) * np.exp(-t / 0.028)
        x[start:start + size] += burst * (0.9 if k % 2 else 0.6)
        if k % 2 == 0:
            f = 1150 if k % 8 else 1550
            x[start:start + size] += 1.1 * np.exp(-t / 0.018) * (np.sin(2 * np.pi * f * t)
                                                                 + 0.5 * np.sin(2 * np.pi * f * 2.63 * t))
    return x


def bee(n, rng):
    t = np.arange(n) / RATE
    slow = lfilter([1 - 0.9997], [1, -0.9997], rng.standard_normal(n))
    slow /= np.abs(slow).max()
    phase = np.cumsum(205 + 14 * np.sin(2 * np.pi * 0.55 * t) + 18 * slow) / RATE
    x = sum(np.sin(2 * np.pi * k * phase) / k ** 0.85 for k in range(1, 40))
    return band(x, 180, 9000) * (0.8 + 0.2 * np.sin(2 * np.pi * 11 * t)) + 0.05 * rng.standard_normal(n)


def steps(n, rng):
    """Footsteps on gravel."""
    x = np.zeros(n)
    for k in range(int(n / RATE / 0.5)):
        start = int((k * 0.5 + 0.02) * RATE)
        for part, loud in ((0.0, 1.0), (0.13, 0.7)):      # heel, then toe
            for _ in range(38):
                at = start + int((part + abs(rng.normal(0, 0.045))) * RATE)
                size = int(rng.uniform(0.002, 0.012) * RATE)
                if at + size < n:
                    grain = rng.standard_normal(size) * np.exp(-np.arange(size) / size * 5)
                    x[at:at + size] += grain * loud * rng.uniform(0.2, 1)
        size = int(0.09 * RATE)
        if start + size < n:
            t = np.arange(size) / RATE
            x[start:start + size] += 2.2 * np.sin(2 * np.pi * 85 * t) * np.exp(-t / 0.025)
    return band(x, 60, 11000)


def circle(x, ir, turn):
    """x, circling: every direction's version, faded into the next one."""
    out = np.zeros((2, len(x) + ir.shape[-1] - 1))
    at = (np.arange(len(x)) / RATE / LAP + turn) % 1 * 72
    for k in range(72):
        near = np.maximum(0, 1 - np.abs((at - k + 36) % 72 - 36))
        if near.any():
            for ear in (0, 1):
                out[ear] += fftconvolve(x * near, ir[k, ear])
    return out[:, :len(x)]


def main(kind, target):
    rng, n = np.random.default_rng(35), int(LAP * LAPS * RATE)
    x = {"shaker": shaker, "bee": bee, "steps": steps}[kind](n, rng)
    x /= np.sqrt((x ** 2).mean())
    ir = head(SOFA)
    out = circle(x, ir, 0)
    # A little room, or it sounds as if it were inside the head: first echoes and a short tail.
    for delay, gain, turn in ((0.011, 0.22, 0.17), (0.017, 0.18, 0.71), (0.023, 0.14, 0.42)):
        d = int(delay * RATE)
        out[:, d:] += gain * circle(x, ir, turn)[:, :-d]
    size = int(0.35 * RATE)
    tail = np.stack([band(rng.standard_normal(size), 200, 7000) for _ in (0, 1)]) * np.exp(-np.arange(size) / RATE / 0.07)
    tail /= np.sqrt((tail ** 2).sum(axis=1, keepdims=True))
    out += 0.16 * np.stack([fftconvolve(x, ear)[:n] for ear in tail])
    fade = int(0.25 * RATE)
    out[:, :fade] *= np.linspace(0, 1, fade)
    out[:, -fade:] *= np.linspace(1, 0, fade)
    out = np.tanh(out / np.percentile(np.abs(out), 99.9) * 0.75) / np.tanh(1) * 0.8
    with wave.open(target, "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(out, -1, 1).T * 32767).astype("<i2").tobytes())


if __name__ == "__main__":
    main(*sys.argv[1:3])
