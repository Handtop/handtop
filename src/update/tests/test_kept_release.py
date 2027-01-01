"""The kept release must be usable even when a previous worker made it."""
from contextlib import nullcontext
import hashlib
from importlib import machinery, util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


def load(name, root, monkeypatch):
    path = Path(__file__).resolve().parents[3] / "overlay/usr/local/sbin" / name
    loader = machinery.SourceFileLoader(name, str(path))
    tool = util.module_from_spec(util.spec_from_loader(loader.name, loader))
    if sys.platform == "win32":
        monkeypatch.setitem(sys.modules, "fcntl", SimpleNamespace())
    loader.exec_module(tool)
    for key, value in vars(tool).items():
        if isinstance(value, str) and value.startswith("/var/lib/handtop-update"):
            setattr(tool, key, str(root) + value[len("/var/lib/handtop-update"):])
    tool.os = SimpleNamespace(**dict(vars(os), chown=Mock()))
    tool.fsync_dir = Mock()
    tool.write_json = lambda path, data: Path(path).write_text(json.dumps(data))
    tool.MARKER, tool.MARKER_ETC = str(root / "marker"), str(root / "other")
    return tool


@pytest.fixture
def w(tmp_path, monkeypatch):
    tool = load("handtop-update", tmp_path, monkeypatch)
    tool.lock = tool.shown_steps = nullcontext
    tool.stage_for_apt = Mock()
    tool.free_space = lambda _: (5000, 50000)
    tool.installed = lambda: {"handtop": "1", "handtop-keyring": "1"}
    tool.installed_any = lambda: {"handtop": "2"}
    tool.joypad_override_active = lambda: False
    tool.configured_channel = lambda: "stable"
    tool.out = Mock()
    return tool


FILE = "handtop_1_all.deb"
GOOD = b"complete payload"


@pytest.mark.parametrize("failure", ["exit", "short", "same size", "no hash", "wrong arch", "timeout", None])
def test_frozen_backup(w, failure):
    opts = ["-o", "Dir::State::Lists=frozen"]
    digest = hashlib.sha256(GOOD).hexdigest()

    def run(cmd, **kw):
        if cmd[:2] == ["dpkg-deb", "-f"]:
            return SimpleNamespace(stdout="1\n")
        assert "Dir::State::Lists=frozen" in cmd
        if cmd[:2] == ["apt-cache", "show"]:
            arch = "arm64" if failure == "wrong arch" else "all"
            record = f"Package: handtop\nArchitecture: {arch}\nVersion: 1\nSize: {len(GOOD)}\n"
            return SimpleNamespace(stdout=record if failure == "no hash" else record + f"SHA256: {digest}\n")
        assert cmd[:2] == ["apt-get", "download"] and cmd[-1] == "handtop=1"
        if "--print-uris" in cmd:
            return SimpleNamespace(returncode=0, stdout=f"'file:/pkg' {FILE} {len(GOOD)} MD5Sum:ignored\n")
        data = {"short": GOOD[:-1], "same size": GOOD.upper()}.get(failure, GOOD)
        (Path(kw["cwd"]) / FILE).write_bytes(data)
        if failure == "timeout":
            raise subprocess.TimeoutExpired(cmd, 1)
        return SimpleNamespace(returncode=100 if failure == "exit" else 0, stdout="")

    w.run = run
    if failure:
        with pytest.raises((w.Fail, subprocess.TimeoutExpired)):
            w.stage_previous("new", opts)
        assert not Path(w.NEXT).exists()
    else:
        m = w.stage_previous("new", opts)
        assert m["complete"] and [p["hash"] for p in m["packages"]] == [digest]
        w.check_kept_release(dict(id="new", kind="update", rollback={"needed": True}))
    assert not Path(w.NEXT + ".tmp").exists()


def inherited(w, contents):
    path = Path(w.PREVIOUS)
    path.mkdir()
    (path / FILE).write_bytes(contents)
    p = dict(file=FILE, name="handtop", version="1", algo="sha256", hash=hashlib.sha256(contents).hexdigest())
    w.write_json(path / "manifest.json", dict(packages=[p], complete=True, release="1", for_plan="first"))
    return p


def test_self_hashed_partial_is_never_offered_or_installed(w, tmp_path, monkeypatch):
    p = inherited(w, b"header with readable control")
    r = load("handtop-recovery", tmp_path, monkeypatch)
    r.installed = lambda: {"handtop": ("2", True)}
    r.repair_previous = Mock()

    def run(cmd, **kw):
        if "dpkg-deb" in cmd:
            assert "--fsys-tarfile" in cmd and kw["stdout"] == subprocess.DEVNULL and kw["timeout"] > 0
            return SimpleNamespace(returncode=2)
        assert cmd[:2] == ["dpkg", "--print-foreign-architectures"]
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(subprocess, "run", run)
    w.write_json(w.RESULT, dict(plan="first", ok=True, rollback_available=True))
    assert w.cmd_status() == 0
    result = w.out.call_args.args[0]
    assert result["previous_release"] is None and not result["last_result"]["rollback_available"]
    assert not r.handtop_previous(Mock()) and not Path(r.PLAN).exists()
    with pytest.raises(w.Fail):
        w.check_kept_release(dict(id="first", kind="update", rollback={"needed": True}))
    w.dpkg_state_check = Mock()
    w.mark_changed = Mock()
    w.trial_rollback = lambda *a, **kw: None
    w.installed_healthy = w.installed_any
    w.run = Mock(side_effect=AssertionError("started package changes"))
    with pytest.raises(w.Fail):
        w.install_recovery(dict(id="back", packages=[p]), Mock(), lambda seconds: seconds)
    w.mark_changed.assert_not_called()


@pytest.mark.skipif(not shutil.which("dpkg-deb"), reason="needs dpkg-deb")
@pytest.mark.parametrize("truncated", [True, False])
def test_real_archive_with_readable_control(w, tmp_path, truncated):
    control = tmp_path / "pkg/DEBIAN"
    control.mkdir(parents=True)
    (control / "control").write_text("Package: handtop\nVersion: 1\nArchitecture: all\n"
                                     "Maintainer: Test <test@example.org>\nDescription: test\n")
    (control.parent / "data").write_bytes(os.urandom(65536))
    archive = tmp_path / FILE
    subprocess.run(["dpkg-deb", "--build", str(control.parent), str(archive)], check=True, timeout=30)
    if truncated:
        archive.write_bytes(archive.read_bytes()[:-4096])
    assert subprocess.check_output(["dpkg-deb", "-f", str(archive), "Version"], timeout=10).strip() == b"1"
    inherited(w, archive.read_bytes())
    w.cmd_status()
    assert w.out.call_args.args[0]["previous_release"] == (None if truncated else "1")


def test_retry_after_cut_and_cancel_clear_staging(w):
    w.write_json(w.CHECKED, dict(time=w.time.time(), ok=True))
    w.require_clean_dpkg = Mock()
    w.freeze_lists = Mock()
    def plan_transaction(frozen):
        assert frozen and not Path(w.NEXT).exists() and not Path(w.NEXT + ".tmp").exists()
        return [], False, []

    w.plan_transaction = plan_transaction
    for directory in (w.NEXT, w.NEXT + ".tmp", w.FROZEN_CACHE, w.PREVIOUS):
        Path(directory).mkdir()
    assert w.cmd_download() == 0
    assert not any(Path(d).exists() for d in (w.NEXT, w.NEXT + ".tmp", w.FROZEN_CACHE))
    Path(w.NEXT + ".tmp").mkdir()
    w.remove_marker = Mock()
    assert w.cmd_cancel() == 0
    assert not Path(w.NEXT + ".tmp").exists() and Path(w.PREVIOUS).exists()


def test_download_cannot_invalidate_an_unscheduled_plan(w):
    w.write_json(w.CHECKED, dict(time=w.time.time(), ok=True))
    w.write_json(w.PLAN, dict(id="a", kind="update"))
    Path(w.NEXT).mkdir()
    w.require_clean_dpkg = Mock()
    w.freeze_lists = Mock(side_effect=AssertionError("replaced lists"))
    with pytest.raises(w.Fail, match="cancel"):
        w.cmd_download()
    assert w.read_json(w.PLAN)["id"] == "a" and Path(w.NEXT).exists()


@pytest.mark.parametrize("valid", [True, False])
def test_boot_checks_inherited_payload_once(w, valid):
    inherited(w, GOOD)
    w.lock = lambda **kw: nullcontext()
    w.policy_rc = w.self_test_ok = Mock(return_value=False)
    w.payload_ok = Mock(return_value=valid)
    for _ in range(2):
        assert w.cmd_boot_check() == 0
    w.payload_ok.assert_called_once()
    assert w.cmd_status() == 0
    assert w.out.call_args.args[0]["previous_release"] == ("1" if valid else None)
    if valid:
        w.payload_ok.assert_called_once()
        Path(w.PREVIOUS, FILE).write_bytes(GOOD[:-1])
        w.cmd_status()
        assert w.out.call_args.args[0]["previous_release"] is None


def test_status_rejects_a_bad_staged_legacy_set(w):
    inherited(w, GOOD)
    os.rename(w.PREVIOUS, w.NEXT)
    w.write_json(w.PLAN, dict(id="first", kind="update", packages=[], rollback=dict(needed=True, possible=True)))
    w.payload_ok = Mock(return_value=False)
    w.cmd_status()
    assert not w.out.call_args.args[0]["rollback"]["possible"]
    assert w.read_json(w.PLAN)["rollback"]["possible"]


def test_download_fails_closed_on_unreadable_plan(w):
    w.os.lstat = Mock(side_effect=PermissionError("plan"))
    Path(w.NEXT).mkdir()
    with pytest.raises(PermissionError):
        w.cmd_download()
    assert Path(w.NEXT).is_dir()
