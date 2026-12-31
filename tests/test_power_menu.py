"""The power menu's options per screen layout, with wlogout and the battery saver faked."""
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ONE = '[\n {\n  "name": "DSI-1"\n }\n]'
TWO = '[\n {\n  "name": "HDMI-A-1"\n },\n {\n  "name": "DSI-1"\n }\n]'


@pytest.mark.parametrize(("mode", "layout", "alone"), [
    ("mirror", TWO, True), ("mirror", ONE, False), ("mirror", None, False),
    ("extend", TWO, False), ("monitor", ONE, False), (None, None, False),
])
def test_only_mirror_opens_it_without_dimming_the_other_screen(tmp_path, mode, layout, alone):
    commands = {"wlogout": 'echo "$*"', "rg35xxh-battery-saver": "echo off", "pgrep": "exit 1"}
    (tmp_path / "bin").mkdir()
    for name, body in commands.items():
        (tmp_path / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
        (tmp_path / "bin" / name).chmod(0o755)
    (tmp_path / "rg35xxh").mkdir()
    if mode:
        (tmp_path / "rg35xxh/display-mode").write_text(mode + "\n")
    if layout:
        (tmp_path / "rg35xxh-pointer-layout").write_text(layout)
    env = {"PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path),
           "XDG_RUNTIME_DIR": str(tmp_path), "XDG_STATE_HOME": str(tmp_path)}
    out = subprocess.run(["sh", ROOT / "overlay/usr/local/bin/rg35xxh-power-menu"], env=env, text=True,
                         capture_output=True, check=True).stdout
    assert out.rstrip().endswith("-p layer-shell -n -P 1" if alone else "-p layer-shell")
