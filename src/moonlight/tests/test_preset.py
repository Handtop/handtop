"""Exercise the installed launcher with a real profile and a stub Moonlight."""

import os
import runpy
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[3]
BIN = ROOT / "overlay/usr/local/bin"


@pytest.fixture
def launcher(tmp_path):
    tools = tmp_path / "bin"
    tools.mkdir()
    moonlight = tools / "moonlight-qt"
    moonlight.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$SDL_GAMECONTROLLER_IGNORE_DEVICES" "$@" >"$HOME/launched"\n'
    )
    moonlight.chmod(0o755)
    config_home = tmp_path / "custom config"
    config = config_home / "Moonlight Game Streaming Project" / "Moonlight.conf"
    model = tmp_path / "model"
    model.write_text("model=rg35xx-h\n")
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "XDG_CONFIG_HOME": str(config_home),
        "HANDTOP_MODEL_FILE": str(model),
        "PATH": f"{tools}:{BIN}:{os.environ['PATH']}",
        "SDL_GAMECONTROLLER_IGNORE_DEVICES": "0x1234/0xabcd",
    }

    def launch(*args, profile_root=ROOT / "ports/profiles"):
        subprocess.run(
            ["dash", str(BIN / "handtop-moonlight"), *args],
            cwd=tmp_path,
            env={**env, "HANDTOP_PROFILE_ROOT": str(profile_root)},
            check=True,
            timeout=8,
        )
        args_received = (tmp_path / "launched").read_text().splitlines()
        assert args_received[0].split(",")[0] == "0x1234/0xabcd"
        assert args_received[1:] == list(args)

    return config, model, launch


@pytest.mark.parametrize(
    ("model_id", "width", "height"),
    [("rg35xx-h", 640, 480), ("rg35xx-sp", 640, 480), ("rg40xx-v", 640, 480),
     ("rgcubexx", 720, 720)],
)
def test_first_start_lets_moonlight_compute_bitrate_and_auto_modes(launcher, model_id, width, height):
    config, model, launch = launcher
    model.write_text(f"model={model_id}\n")
    launch("stream", "PC name")
    # QSettings invokes its own bitrate rule and supplies Auto when these keys are absent.
    assert config.read_bytes() == f"[General]\nwidth={width}\nheight={height}\nfps=60\n".encode()
    before = config.stat()
    launch()
    assert config.stat().st_ino == before.st_ino
    assert config.stat().st_mtime_ns == before.st_mtime_ns


def test_add_preset_without_reserializing_existing_settings(launcher):
    config, _, launch = launcher
    config.parent.mkdir(parents=True)
    header = b"\xef\xbb\xbf; keep my comment\r\n[General]\r\n"
    other = b'language=2\r\n[%General]\r\nfps=30\r\n[hosts]\r\n1\\name="PC; name"\r\n1\\cert=@ByteArray(\\x10)\r\n'
    config.write_bytes(header + other)
    config.chmod(0o640)
    launch()
    assert config.read_bytes() == header + b"width=640\r\nheight=480\r\nfps=60\r\n" + other
    assert config.stat().st_mode & 0o777 == 0o640


def test_config_without_general_section(launcher):
    config, _, launch = launcher
    config.parent.mkdir(parents=True)
    other = b"[hosts]\n1\\name=PC"
    config.write_bytes(other)
    launch()
    assert config.read_bytes() == b"[General]\nwidth=640\nheight=480\nfps=60\n" + other


@pytest.mark.parametrize("saved", [
    b"[General]\nwidth=1920\nheight=1080\nfps=30\nbitrate=25000\n",
    b"[General]\nwidth=1280\n", b"[General]\nheight=720\n",
    b"; top-level QSettings key\nfps=30\n", b"[GENERAL]\nbitr%61te=21000\n",
    b"[General]\nvideocfg=2\n", b"[General]\nvideodec=1\n",
])
def test_leave_saved_preset_alone(launcher, saved):
    config, _, launch = launcher
    config.parent.mkdir(parents=True)
    config.write_bytes(saved)
    mtime = config.stat().st_mtime_ns
    launch()
    assert config.read_bytes() == saved
    assert config.stat().st_mtime_ns == mtime


@pytest.mark.parametrize("malformed", [b"[General\naudio=1\n", b'[General]\ninvalid\n', b'name="unclosed\n'])
def test_malformed_still_launches(launcher, tmp_path, malformed):
    config, _, launch = launcher
    config.parent.mkdir(parents=True)
    config.write_bytes(malformed)
    launch("PC name")
    assert config.read_bytes() == malformed
    log = (tmp_path / ".local/state/session/moonlight.log").read_text().splitlines()
    assert len(log) == 1 and "malformed" in log[0]


def test_missing_profile_still_launches(launcher):
    config, model, launch = launcher
    model.unlink()
    launch()
    assert not config.exists()


def test_unreadable_model_profile_still_launches(launcher, tmp_path):
    config, _, launch = launcher
    profile_root = tmp_path / "profiles"
    # A directory in place of the selected TOML makes the read fail even as root.
    (profile_root / "models/rg35xx-h.toml").mkdir(parents=True)
    launch("PC name", profile_root=profile_root)
    assert not config.exists()
    log = (tmp_path / ".local/state/session/moonlight.log").read_text().splitlines()
    assert log == ["Moonlight preset skipped: could not read profile display dimensions"]


def test_locked_config_still_launches(launcher, tmp_path):
    config, _, launch = launcher
    config.parent.mkdir(parents=True)
    config.write_bytes(b"[General]\naudio=1\n")
    lock = config.with_name(config.name + ".lock")
    lock.write_text("another writer\n")
    launch()
    assert config.read_bytes() == b"[General]\naudio=1\n"
    assert lock.read_text() == "another writer\n"
    log = (tmp_path / ".local/state/session/moonlight.log").read_text().splitlines()
    assert len(log) == 1 and "locked" in log[0]


def test_rename_failure_keeps_original(launcher, monkeypatch):
    config, _, _ = launcher
    config.parent.mkdir(parents=True)
    original = b"[General]\naudio=1\n"
    config.write_bytes(original)
    preset = runpy.run_path(str(BIN / "handtop-moonlight-preset"))

    def failed_replace(*_args):
        raise OSError("rename failed")

    monkeypatch.setattr(os, "replace", failed_replace)
    monkeypatch.setitem(preset["seed"].__globals__, "panel_size", lambda: (640, 480))
    with pytest.raises(OSError, match="rename failed"):
        preset["seed"](config)
    assert config.read_bytes() == original
    assert list(config.parent.iterdir()) == [config]
