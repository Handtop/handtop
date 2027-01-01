"""Output selection, volume and mute with a stand-in for WirePlumber."""
from pathlib import Path
import re
import shutil
import subprocess

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "overlay/usr/local/share/wireplumber/scripts/handtop-volume.lua"
LUA = shutil.which("lua5.4") or shutil.which("lua")


@pytest.mark.skipif(not LUA, reason="lua5.4 missing")
def test_volume_rules():
    out = subprocess.run([LUA, str(HERE / "volume_rules.lua"), str(SCRIPT)], capture_output=True, text=True, timeout=20)
    assert out.returncode == 0 and out.stdout == "ok\n", out.stdout + out.stderr


@pytest.mark.skipif(not LUA, reason="lua5.4 missing")
def test_take_over():
    out = subprocess.run([LUA, str(HERE / "take_over_rules.lua"), str(SCRIPT.with_name("handtop-take-over.lua"))],
                         capture_output=True, text=True, timeout=20)
    assert out.returncode == 0 and out.stdout == "ok\n", out.stdout + out.stderr


def test_first_volume_without_routes():
    """The stream restore hook reads this on the ALSA sink before node-added."""
    conf = HERE.parent / "overlay/etc/wireplumber/wireplumber.conf.d/50-rg35xxh.conf"
    rules = re.sub(r"#.*", "", conf.read_text(encoding="utf-8")).split("monitor.alsa.rules")[-1]
    assert 'media.class = "Audio/Sink", device.routes = "0"' in rules
    assert 'media.class = "Audio/Sink", device.routes = null' in rules
    assert re.search(r"update-props\s*=\s*\{\s*state\.default-volume\s*=\s*0\.064\s*\}", rules)


@pytest.mark.skipif(not LUA, reason="lua5.4 missing")
def test_mono_and_one_speaker():
    """handtop-mono.lua: the setting mixes every output, a handheld with one speaker only that one."""
    out = subprocess.run([LUA, str(HERE / "mono_rules.lua"), str(SCRIPT.with_name("handtop-mono.lua"))],
                         capture_output=True, text=True, timeout=20)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stdout + out.stderr
