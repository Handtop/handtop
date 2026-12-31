"""handtop-sound-status: the taskbar icon for each state, and what --watch does with each change."""
import os
from pathlib import Path
import signal
import subprocess
import time

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "overlay/usr/local/bin/handtop-sound-status"


@pytest.fixture
def env(tmp_path):
    (tmp_path / "state/rg35xxh/theme/icons").mkdir(parents=True)
    tools = tmp_path / "bin"
    tools.mkdir()
    return tmp_path, tools, os.environ | {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(tmp_path),
                                          "XDG_RUNTIME_DIR": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state")}


def tool(folder, name, body):
    (folder / name).write_text("#!/bin/sh\n" + body)
    (folder / name).chmod(0o755)


@pytest.mark.parametrize("now,icon", [
    (None, "speaker"), ("", "speaker"), ("speaker 0 3", "speaker"), ("speaker 0 2", "speaker-medium"),
    ("speaker 0 1", "speaker-low"), ("speaker 0 0", "muted"), ("speaker 1 3", "muted"), ("headphones 0 1", "headphones"),
    ("headphones 0 0", "muted"), ("usb 0 1", "headphones"), ("bluetooth 0 2", "bluetooth"), ("bluetooth 1 2", "muted"),
    ("display 0 3", "display"), ("other 0 2", "speaker-medium"), ("speaker 0", "speaker")])
def test_icon(env, now, icon):
    folder, _tools, environ = env
    if now is not None:
        (folder / "handtop-sound-now").write_text(now + "\n")
    out = subprocess.run(["sh", str(SCRIPT)], env=environ, capture_output=True, text=True, timeout=5)
    assert out.stdout.rsplit("/", 1)[1] == f"sound-{icon}.png\n" and out.returncode == 0


def test_watch_follows_each_change_and_notifies_only_for_moves(env):
    folder, tools, environ = env
    tool(tools, "pw-metadata", """[ -e "$0.done" ] && exec sleep 9; : > "$0.done"
echo "Found \\"handtop-sound\\" metadata 45"
echo "update: id:0 key:'output' value:'bluetooth bluez_output.C4_14.1' type:'Spa:String'"
echo "update: id:0 key:'muted' value:'1' type:'Spa:String'"
echo "update: id:0 key:'level' value:'1' type:'Spa:String'"
echo "update: id:0 key:'recording' value:'54 60' type:'Spa:String'"
echo "remove: id:0 key:'recording'"
""")
    tool(tools, "handtop-sound", f'echo "$*" >> {folder}/calls\n')
    tool(tools, "pidof", "exit 1\n")
    watch = subprocess.Popen(["sh", str(SCRIPT), "--watch"], env=environ, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    calls = folder / "calls"
    try:
        end = time.monotonic() + 5
        while time.monotonic() < end and not (calls.exists() and len(calls.read_text().splitlines()) == 3):
            time.sleep(0.05)
        assert calls.read_text().splitlines() == ["changed --quiet"] * 3      # moved, recording, stopped
        assert (folder / "handtop-sound-now").read_text() == "bluetooth 1 1\n"
    finally:
        os.killpg(watch.pid, signal.SIGKILL)
        watch.wait()


@pytest.mark.parametrize("speakers, told", [("1", 2), ("2", 0), ("", 0)])
def test_one_speaker_is_told_after_every_wireplumber_start(env, speakers, told):
    """Until it answers: at log-in WirePlumber may not be there yet."""
    folder, tools, environ = env
    tool(tools, "pw-metadata", "exit 0\n")                                    # WirePlumber keeps restarting
    tool(tools, "pidof", "exit 1\n")
    tool(tools, "sleep", "exec /usr/bin/sleep 0.1\n")
    tool(tools, "handtop-profile", f"[ \"$*\" = 'get outputs.speakers' ] && echo {speakers}\n")
    tool(tools, "wpctl", f'[ -e "$0.up" ] || {{ : > "$0.up"; exit 1; }}\necho "$*" >> {folder}/told\n')
    watch = subprocess.Popen(["sh", str(SCRIPT), "--watch"], env=environ, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    lines = lambda: (folder / "told").read_text().splitlines() if (folder / "told").exists() else []
    try:
        end = time.monotonic() + (5 if told else 1)
        while time.monotonic() < end and len(lines()) < max(told, 1):
            time.sleep(0.05)
        assert set(lines()) == ({"settings handtop.one-speaker true"} if told else set()) and len(lines()) >= told
    finally:
        os.killpg(watch.pid, signal.SIGKILL)
        watch.wait()
