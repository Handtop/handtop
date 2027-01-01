from array import array
import io
import time
from types import SimpleNamespace

import pytest

from handtop_sound import level, state


def test_loudness_is_on_a_decibel_scale():
    assert level.loudness([]) == 0 and level.loudness([0, 0]) == 0
    assert level.loudness([-32768]) == 1 and level.loudness([32]) == 0          # below the floor
    assert level.loudness([0, -3277, 5]) == pytest.approx(1 - 20 / 54, abs=0.01)


@pytest.fixture
def recorder(monkeypatch):
    """pw-record printing given bytes."""
    box = SimpleNamespace(data=b"", args=None, stopped=0)

    def start(args, **_kw):
        box.args = args
        stopped = []
        return SimpleNamespace(stdout=io.BufferedReader(io.BytesIO(box.data)), poll=lambda: 0 if stopped else None,
                               terminate=lambda: stopped.append(1), wait=lambda _t=None: 0)
    monkeypatch.setattr(level.subprocess, "Popen", start)
    return box


def finish(capture, got, count):
    end = time.monotonic() + 2
    while len(got) < count and time.monotonic() < end:
        time.sleep(0.005)
    capture.stop()


def test_capture_reports_levels_and_keeps_the_sound_only_if_asked(recorder):
    recorder.data = array("h", [16384] * 4800).tobytes() + b"\x01"               # an odd byte at the end
    got = []
    kept = level.Capture(7, got.append, keep=True)
    finish(kept, got, 2)
    assert got[0] == pytest.approx(1 - 6 / 54, abs=0.01) and kept.sound() == recorder.data[:-1]
    assert "7" in recorder.args and recorder.args[-1] == "-"
    assert recorder.args[recorder.args.index("-P") + 1] == state.OUR_STREAM
    assert "stream.monitor=true" not in " ".join(recorder.args)
    kept.forget()
    assert kept.sound() == b""
    got = []
    live = level.Capture(7, got.append)
    finish(live, got, 2)
    assert live.sound() == b""
    assert "stream.monitor=true" in " ".join(recorder.args)


def test_stubborn_recorder_is_reaped_after_kill(monkeypatch, recorder):
    capture = level.Capture(7, lambda _: None)
    calls = []

    def wait(seconds):
        calls.append("wait")
        if "kill" not in calls:
            raise level.subprocess.TimeoutExpired("pw-record", seconds)

    capture.process.wait = wait
    capture.process.kill = lambda: calls.append("kill")
    capture.stop()
    assert calls == ["wait", "kill", "wait"]


def test_capture_without_pw_record(monkeypatch):
    def gone(*_a, **_k):
        raise FileNotFoundError("pw-record")
    monkeypatch.setattr(level.subprocess, "Popen", gone)
    capture = level.Capture(7, lambda v: None)
    capture.stop()
    assert capture.sound() == b""


def stream(i, name, **props):
    return {"id": i, "type": "PipeWire:Interface:Node", "info": {
        "props": {"media.class": "Stream/Input/Audio", "node.name": name, **props}, "params": {}}}


def test_our_own_listening_is_not_an_app_recording():
    # Else the level bars would hold a Bluetooth headset in call mode after the app stopped.
    ours, plumbing = stream(1, state.OURS), stream(2, "x", **{"node.link-group": "loopback-1"})
    assert not state.recording(state.Graph([ours, plumbing]))
    assert state.recording(state.Graph([ours, stream(3, "Chromium input")]))
