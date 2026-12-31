"""The real Music window with real mpv, controlled from outside as headphones and media keys do, then
closed. In its own process, with its own session bus and display: closing once waited for itself."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import wave

import pytest

SRC = Path(__file__).resolve().parents[1]
APP = '''
import sys, time
sys.path.insert(0, %r)
from handtop_media import music
import mpv
real = mpv.MPV
mpv.MPV = lambda **k: real(ao="null", **k)          # no sound device here
music.run()
print("closed", flush=True)
'''
DRIVE = '''
import subprocess, sys, time
def ctl(*a):
    r = subprocess.run(["playerctl", "-p", "handtop_music", *a], capture_output=True, text=True, timeout=5)
    return r.stdout.strip() or r.stderr.strip()
def until(want, *a):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        got = ctl(*a)
        if got == want: return
        time.sleep(.1)
    sys.exit(f"{a}: {got!r} instead of {want!r}")
app = subprocess.Popen([sys.executable, "-c", APP], stdout=subprocess.PIPE, text=True)
until("Stopped", "status")
call = ["gdbus", "call", "--session", "--dest", "org.mpris.MediaPlayer2.handtop_music", "--object-path", "/org/mpris/MediaPlayer2"]
# start the first song as a click in the window does
subprocess.run(["xdotool", "search", "--sync", "--name", "^Music$", "windowfocus", "key", "Down", "Return"], check=False)
until("Playing", "status"); until("1 one", "metadata", "title")
ctl("next"); until("2 two", "metadata", "title")
ctl("previous"); until("1 one", "metadata", "title")
ctl("play-pause"); until("Paused", "status")
ctl("pause"); until("Paused", "status")
ctl("play"); until("Playing", "status")
assert float(ctl("position")) >= 0
subprocess.run(call + ["--method", "org.mpris.MediaPlayer2.Quit"], check=True, timeout=5, stdout=subprocess.DEVNULL)
assert app.wait(10) == 0 and app.stdout.read() == "closed\\n"
print("ok")
'''


@pytest.mark.skipif(not all(map(shutil.which, ("xvfb-run", "dbus-run-session", "playerctl", "xdotool"))), reason="tools missing")
def test_controls_from_outside_and_closing(tmp_path):
    pytest.importorskip("mpv")
    pytest.importorskip("gi")
    (tmp_path / "Music").mkdir()
    for name in ("1 one", "2 two"):
        with wave.open(str(tmp_path / "Music" / f"{name}.wav"), "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", ""))
            w.writeframes(bytes(2 * 8000 * 60))
    script = "APP = %r\n" % (APP % str(SRC)) + DRIVE
    env = os.environ | {"HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path), "XDG_CACHE_HOME": str(tmp_path / "c"),
                        "GDK_BACKEND": "x11"}
    env.pop("WAYLAND_DISPLAY", None)
    r = subprocess.run(["xvfb-run", "-a", "dbus-run-session", sys.executable, "-c", script], env=env, capture_output=True,
                       text=True, timeout=90)
    assert r.returncode == 0 and r.stdout.strip().endswith("ok"), r.stdout + r.stderr
