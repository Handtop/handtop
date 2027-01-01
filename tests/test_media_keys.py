"""handtop-media: which player a media key goes to, with a stand-in for playerctl."""
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest

TOP = Path(__file__).resolve().parents[1]
SCRIPT = TOP / "overlay/usr/local/bin/handtop-media"


def press(tmp_path, players, command="play-pause"):
    (tmp_path / "playerctl").write_text(
        "#!/bin/sh\n[ $1 = -l ] && { printf '%s\\n' " + " ".join(players or ["''"]) + "; exit; }\n"
        "[ $3 = status ] && case $2 in "
        + " ".join(f"{p}) echo {s};;" for p, s in players.items()) + " x) ;; esac && exit\n"
        f"echo $2 $3 >> {tmp_path}/sent\n")
    (tmp_path / "playerctl").chmod(0o755)
    code = subprocess.run(["sh", str(SCRIPT), command], env=os.environ | {"PATH": f"{tmp_path}:/usr/bin:/bin"},
                          capture_output=True).returncode
    sent = tmp_path / "sent"
    return code, sent.read_text().split("\n")[:-1] if sent.exists() else []


@pytest.mark.parametrize("players, want", [
    ({"mpv": "Paused", "chromium.instance12": "Playing"}, ["chromium.instance12 play-pause"]),
    ({"chromium.instance12": "Stopped", "mpv": "Paused", "mpv.instance9": "Paused"}, ["mpv play-pause"]),
    ({"chromium.instance12": "Stopped"}, []),
    ({"chromium.instance12": "Stopped", "handtop_music": "Stopped"}, ["handtop_music play-pause"]),
    ({"handtop_music": "Stopped", "mpv": "Paused"}, ["mpv play-pause"]),
    ({}, []),
])
def test_the_playing_one_then_the_paused_one(tmp_path, players, want):
    assert press(tmp_path, players) == (0, want)


def test_only_play_starts_a_stopped_song(tmp_path):
    assert press(tmp_path, {"handtop_music": "Stopped"}, "next") == (0, [])
    assert press(tmp_path, {"handtop_music": "Stopped"}, "play") == (0, ["handtop_music play"])


def test_refuses_anything_else(tmp_path):
    assert press(tmp_path, {"mpv": "Playing"}, "volume") == (2, [])


def test_every_media_key_has_its_command():
    keys = {k.get("key"): k[0].get("command") for k in ET.parse(TOP / "overlay/etc/xdg/labwc/rc.xml").iter()
            if k.tag.endswith("keybind") and len(k)}
    assert {k: v for k, v in keys.items() if "handtop-media" in (v or "")} == {
        "XF86AudioPlay": "handtop-media play-pause", "XF86AudioPause": "handtop-media pause",
        "XF86AudioStop": "handtop-media stop", "XF86AudioNext": "handtop-media next",
        "XF86AudioPrev": "handtop-media previous"}


def test_a_proxy_for_each_bluetooth_adapter():
    """AirPods send "next" only over an adapter with a player: Debian's own proxy serves one adapter."""
    units = TOP / "overlay/etc/systemd/user"
    assert "ExecStart=/usr/local/bin/handtop-mpris-proxy --index %i\n" in (units / "handtop-mpris-proxy@.service").read_text()
    assert "ConditionPathExists=!/usr/local/bin/handtop-mpris-proxy" in (units / "mpris-proxy.service.d/handtop.conf").read_text()
