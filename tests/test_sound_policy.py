"""Policy defaults and the quiet mono filter used by the image."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1] / "overlay"
SCRIPTS = ROOT / "usr/local/share/wireplumber/scripts"
CONF = ROOT / "etc/wireplumber/wireplumber.conf.d"


def test_only_bluetooth_midi_is_disabled():
    config = (CONF / "57-handtop-bluetooth-midi.conf").read_text()
    assert "main = { monitor.bluez-midi = disabled }" in config
    assert "monitor.bluez = disabled" not in config


def test_mono_uses_an_index_and_omits_device_identifiers_from_logs():
    mono = (SCRIPTS / "handtop-mono.lua").read_text()
    assert '"audioconvert.filter-graph.0"' in mono
    for path in ("handtop-mono.lua", "handtop-status.lua"):
        for line in (SCRIPTS / path).read_text().splitlines():
            if "log:notice" in line or "log:warning" in line:
                assert "node.name" not in line and "(node," not in line


@pytest.mark.parametrize("fixture,script", [
    ("sound_mix_feedback.lua", "handtop-mono.lua"),
    ("sound_status_events.lua", "handtop-status.lua"),
])
def test_sound_policy_events(fixture, script):
    lua = shutil.which("lua5.4") or shutil.which("lua")
    if not lua:
        pytest.skip("Lua 5.4 is unavailable")
    subprocess.run([lua, str(Path(__file__).with_name(fixture)), str(SCRIPTS / script)],
                   check=True, timeout=10)
