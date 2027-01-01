"""Music's button and idle timer with simulated playback, display, clock and suspend."""
import importlib.util
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

SRC = Path(__file__).resolve().parents[1]
BIN = SRC.parents[1] / "overlay/usr/local/bin"


def test_button_starts_watcher_only_during_playback(monkeypatch):
    # Exercise the real callback without starting GTK, mpv or a session bus.
    for name in ("gi.repository", "app", "app.player", "app.mpris"):
        monkeypatch.setitem(sys.modules, name, Mock())
    spec = importlib.util.spec_from_file_location("app.music", SRC / "handtop_media/music.py")
    music = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(music)
    music.subprocess = Mock()
    window = SimpleNamespace(player=SimpleNamespace(playing=False))
    music.Music.screen_off(window)
    music.subprocess.Popen.assert_not_called()
    window.player.playing = True
    music.Music.screen_off(window)
    assert music.subprocess.Popen.call_args.args[0] == ["rg35xxh-music-idle", "--now"]


def run(folder, *args, tick="rm -f rg35xxh-music-playing", restore="exit 0"):
    def tool(name, body):
        path = folder / "bin" / name
        path.write_bytes(("#!/bin/sh\n" + body + "\n").encode())
        path.chmod(0o755)

    def script(name):
        s = (BIN / name).read_text()
        for root in ("etc", "sys", "proc", "run"):
            s = s.replace(f"/{root}/", f"./{root}/")
        return s

    (folder / "bin").mkdir()
    (folder / ".local/state/session").mkdir(parents=True)
    (folder / "proc/42").mkdir(parents=True)
    (folder / "proc/42/cmdline").write_bytes(b"python3\0rg35xxh-music\0")
    (folder / "rg35xxh-music-playing").write_bytes(b"42\n")
    tool("rg35xxh-autosleep", script("rg35xxh-autosleep"))
    tool("rg35xxh-screen-off", 'echo "off $*" >> events; echo music > rg35xxh-screen-off')
    tool("rg35xxh-screen-on", "echo on >> events; rm -f rg35xxh-screen-off; " + restore)
    tool("rg35xxh-sleep", "echo suspend >> events")
    # End playback on the first 10 s check. Bound the fake clock even if the watch gets stuck.
    setup = """
    export HOME=. XDG_RUNTIME_DIR=. PATH="$PWD/bin:$PATH" MUSIC_STOPPED_SECONDS=20
    ticks=0
    sleep() {
        ticks=$((ticks + 1))
        [ "$ticks" -le 4 ] || { echo stuck >> events; exit 1; }
        echo "$1" >> events
        %s
    }
    """ % tick
    (folder / "events").touch()
    subprocess.run(["dash", "-c", setup + script("rg35xxh-music-idle") + "\nwait\n", "idle", *args],
                   cwd=folder, check=True, timeout=8)
    return (folder / "events").read_text().splitlines()


@pytest.mark.parametrize("args", [(), ("--now",)])
def test_pause_restores_screen_before_sleep(tmp_path, args):
    assert run(tmp_path, *args) == ["off --music", "10", "10", "on", "suspend"]


@pytest.mark.parametrize("args", [(), ("--now",)])
def test_hdmi_blocks_automatic_blanking_and_sleep_but_button_still_works(tmp_path, args):
    port = tmp_path / "sys/class/drm/card0-HDMI-A-1"
    port.mkdir(parents=True)
    (port / "status").write_bytes(b"connected\n")
    assert run(tmp_path, *args) == (["off --music", "10", "10", "on"] if args else [])


def test_wake_and_another_screen_off_cancel_the_old_watch(tmp_path):
    # The lid closes again before the old 10 s sleep ends.
    events = run(tmp_path, "--now", tick="""
        rm -f rg35xxh-screen-off rg35xxh-music-playing
        (exec 7>>rg35xxh-music-idle.lock; flock -n 7) || echo locked >> events
        echo music > rg35xxh-screen-off
    """)
    assert events == ["off --music", "10"]
    assert (tmp_path / "rg35xxh-screen-off").exists()


def test_no_suspend_with_low_power_still_active(tmp_path):
    (tmp_path / "run/rg35xxh-lowpower").mkdir(parents=True)
    assert run(tmp_path, "--now") == ["off --music", "10", "10", "on"]


def test_failed_screen_on_cannot_suspend(tmp_path):
    assert run(tmp_path, "--now", restore="exit 1") == ["off --music", "10", "10", "on"]


@pytest.mark.parametrize("block", ["sys/class/power_supply/axp20x-usb/online", "rg35xxh-bt-mode"])
def test_charger_or_controller_keeps_device_awake_after_restore(tmp_path, block):
    path = tmp_path / block
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"1\n")
    assert run(tmp_path, "--now") == ["off --music", "10", "10", "on"]


def test_resume_resets_quiet_time(tmp_path):
    events = run(tmp_path, "--now", tick="""
        if [ "$ticks" = 2 ]; then echo 42 > rg35xxh-music-playing; else rm -f rg35xxh-music-playing; fi
    """)
    assert events == ["off --music", "10", "10", "10", "10", "on", "suspend"]


def test_existing_screen_off_is_left_alone(tmp_path):
    (tmp_path / "rg35xxh-screen-off").touch()
    assert run(tmp_path, "--now") == []
