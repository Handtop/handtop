"""The startup helper also runs on desktops with a personal labwc autostart."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "overlay/usr/local/bin/handtop-sound-status"


@pytest.mark.skipif(os.name != "posix", reason="dash integration")
def test_init_retries_failed_setting_and_reads_it_back(tmp_path):
    for name, body in {
        "handtop-profile": "echo 1",
        "wpctl": """echo "$*" >> "$XDG_RUNTIME_DIR/calls"
if [ "$#" = 2 ]; then
  if [ -e "$XDG_RUNTIME_DIR/checked" ]; then echo 'Value: true (Saved: false)'
  else touch "$XDG_RUNTIME_DIR/checked"; echo 'Value: false'; fi
  exit
fi
if [ ! -e "$XDG_RUNTIME_DIR/ready" ]; then
  touch "$XDG_RUNTIME_DIR/ready"
  echo "Failed to set setting 'handtop.one-speaker' to: true"
else
  echo "Updated setting 'handtop.one-speaker' to: true"
fi""",
        "sleep": "exit 0",
    }.items():
        tool = tmp_path / name
        tool.write_text("#!/bin/sh\n" + body + "\n")
        tool.chmod(0o755)
    env = dict(os.environ, XDG_RUNTIME_DIR=str(tmp_path), PATH=f"{tmp_path}:/usr/bin:/bin")
    subprocess.run(["dash", str(SCRIPT), "--wireplumber-started"], env=env, check=True, timeout=5)
    assert (tmp_path / "handtop-one-speaker").is_file()
    assert (tmp_path / "calls").read_text().splitlines() == [
        "settings handtop.one-speaker true",
        "settings handtop.one-speaker true", "settings handtop.one-speaker",
        "settings handtop.one-speaker true", "settings handtop.one-speaker"]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux /proc command lines")
@pytest.mark.parametrize("name,should_rebind", [("handtop-sound", True), ("another-monitor", False)])
def test_legacy_missing_pid_only_rebinds_our_follower(tmp_path, name, should_rebind):
    # dash -n waits for the FIFO before parsing. Give it the exact argv of the metadata client.
    os.mkfifo(tmp_path / name)
    with subprocess.Popen(["pw-metadata", "-n", name, "-m"], executable="/bin/dash", cwd=tmp_path) as client:
        try:
            (tmp_path / "handtop-sound-follow").write_text(f" {client.pid}\n")
            pidof = tmp_path / "pidof"
            pidof.write_text("#!/bin/sh\necho 314\n")
            pidof.chmod(0o755)
            env = dict(os.environ, PATH=f"{tmp_path}:/usr/bin:/bin", XDG_RUNTIME_DIR=str(tmp_path),
                       WAYLAND_DISPLAY="")
            subprocess.run(["dash", str(SCRIPT)], env=env, check=True, capture_output=True, timeout=5)
            if should_rebind:
                assert client.wait(timeout=2) < 0
            else:
                assert client.poll() is None
        finally:
            client.kill()


@pytest.mark.skipif(os.name != "posix", reason="dash and FIFO integration")
def test_watcher_passes_each_original_event_in_order(tmp_path):
    events = [
        ("output", "usb ", {"kind": "usb", "name": "Sam's headset", "key": "usb.1", "time": 1}),
        ("recording", "", {"recorders": ["App 'key:muted'"], "streams": ["42"], "time": 2}),
    ]
    tools = tmp_path / "bin"
    tools.mkdir()
    lines = [f"update: id:0 key:'{key}' value:'{kind}{json.dumps(data)}' type:'Spa:String'"
             for key, kind, data in events]
    (tmp_path / "metadata").write_text("\n".join(lines) + "\n")
    for name, body in {
        "pw-metadata": 'cat "$XDG_RUNTIME_DIR/metadata"; exec sleep 10',
        "handtop-sound": 'echo "$HANDTOP_SOUND_EVENT" >> "$XDG_RUNTIME_DIR/events"',
        "handtop-profile": "echo 2",
        "pidof": "exit 1",
    }.items():
        tool = tools / name
        tool.write_text("#!/bin/sh\n" + body + "\n")
        tool.chmod(0o755)
    env = dict(os.environ, PATH=f"{tools}:/usr/bin:/bin", XDG_RUNTIME_DIR=str(tmp_path))
    watch = subprocess.Popen(["sh", str(SCRIPT), "--watch"], env=env, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        delivered = tmp_path / "events"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if delivered.exists() and len(delivered.read_text().splitlines()) == 2:
                break
            time.sleep(0.05)
        assert [json.loads(line) for line in delivered.read_text().splitlines()] == [e[2] for e in events]
    finally:
        os.killpg(watch.pid, signal.SIGKILL)
        watch.wait(timeout=6)
