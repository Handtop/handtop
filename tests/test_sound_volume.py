"""handtop-volume.lua: volume and mute when the output changes, with a stand-in for WirePlumber."""
from pathlib import Path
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
def test_mono_and_one_speaker():
    """handtop-mono.lua: the setting mixes every output, a handheld with one speaker only that one."""
    out = subprocess.run([LUA, str(HERE / "mono_rules.lua"), str(SCRIPT.with_name("handtop-mono.lua"))],
                         capture_output=True, text=True, timeout=20)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stdout + out.stderr
