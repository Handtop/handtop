"""Retention of update diagnostics without booting a card."""
from importlib import machinery, util
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("fcntl")

SRC = Path(__file__).resolve().parents[1]
SCRIPTS = SRC.parents[1] / "overlay/usr/local/sbin"
CASES = [("handtop-update", "simulation", 5), ("handtop-update", "update", 10),
         ("handtop-recovery", "recovery", 10)]


def load_script(path):
    loader = machinery.SourceFileLoader(path.name, str(path))
    module = util.module_from_spec(util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


@pytest.fixture(params=CASES, ids=[kind for _, kind, _ in CASES])
def logs(request, tmp_path, monkeypatch):
    script, kind, limit = request.param
    tool = load_script(SCRIPTS / script)
    tool.LOGDIR = str(tmp_path / "logs")
    tool.RESULT = str(tmp_path / "last-result.json")
    directory = Path(tool.LOGDIR)
    directory.mkdir()
    return tool, kind, limit, directory


def make_logs(directory, kind, stamps):
    paths = []
    for i, stamp in enumerate(stamps):
        path = directory / f"{kind}-{stamp}.log"
        path.write_text(stamp)
        # Make the oldest name have the newest mtime.
        os.utime(path, (10000 - i, 10000 - i))
        paths.append(path)
    return paths


def open_log(tool, kind, stamp, monkeypatch):
    monkeypatch.setattr(tool, "time", SimpleNamespace(strftime=lambda _: stamp))
    return tool.Log() if kind == "recovery" else tool.Log(kind)


def test_prunes_oldest_first_across_midnight_and_new_year(logs, monkeypatch):
    tool, kind, limit, directory = logs
    others = [directory / f"{kind}-20260103-000000.log.bak", directory / "boot-0001.txt",
              directory / f"{kind}-2026-000000.log", directory / "unrecognised.log"]
    different_kind = "update" if kind == "simulation" else "simulation"
    others.append(directory / f"{different_kind}-20260101-000000.log")
    for path in others:
        path.touch()
    paths = make_logs(directory, kind, [
        "20261230-235959", "20261231-000000", "20261231-235958", "20261231-235959",
        "20270101-000000", *[f"20270101-0000{i:02d}" for i in range(1, limit)],
    ])
    subdir = directory / f"{kind}-20260101-000000.log"
    subdir.mkdir()
    link = directory / f"{kind}-20260101-000001.log"
    link.symlink_to(paths[-1])
    unlink = Mock(wraps=os.unlink)
    monkeypatch.setattr(tool.os, "unlink", unlink)
    current = open_log(tool, kind, "20270101-000100", monkeypatch)
    with current.f:
        deleted = [Path(call.args[0]) for call in unlink.call_args_list]
        assert deleted == paths[:len(paths) - limit + 1]
        assert set(directory.iterdir()) == {*paths[-(limit - 1):], Path(current.path), *others, subdir, link}


def test_keeps_old_current_and_saved_log(logs, monkeypatch):
    tool, kind, limit, directory = logs
    old, saved = make_logs(directory, kind, ["20240101-000000", "20240101-000001"])
    recent = make_logs(directory, kind, [f"20270101-0000{i:02d}" for i in range(limit)])
    Path(tool.RESULT).write_text(json.dumps({"log": str(saved)}), encoding="utf-8")
    current = open_log(tool, kind, "20230101-000000", monkeypatch)
    with current.f:
        current("still writing")
    assert "still writing" in Path(current.path).read_text()
    assert set(directory.iterdir()) == {Path(current.path), saved, *recent}
    assert not old.exists()


@pytest.mark.parametrize("failure", ["read-only", "missing", "invalid state"])
def test_pruning_errors_are_best_effort(logs, failure, monkeypatch):
    tool, kind, limit, directory = logs
    current = Mock(path=str(directory / f"{kind}-20270101-000100.log"))
    if failure == "missing":
        directory.rmdir()
    else:
        paths = make_logs(directory, kind, [f"20261231-0000{i:02d}" for i in range(limit + 2)])
        if failure == "read-only":
            monkeypatch.setattr(tool.os, "unlink", Mock(side_effect=PermissionError("read-only")))
        else:
            Path(tool.RESULT).write_text("{", encoding="utf-8")
    tool.prune_logs(kind, current)
    current.assert_called_once()
    assert "could not prune" in current.call_args.args[0]
    if failure != "missing":
        assert set(directory.iterdir()) == set(paths)


def test_keeps_the_simulation_log_while_update_displays_its_path(tmp_path, monkeypatch):
    tool = load_script(SCRIPTS / "handtop-update")
    tool.LOGDIR = str(tmp_path)
    tool.RESULT = str(tmp_path / "last-result.json")
    monkeypatch.syspath_prepend(str(SRC))
    from handtop_update import worker
    monkeypatch.setattr(worker, "LOGDIR", tool.LOGDIR)
    old, = make_logs(tmp_path, "simulation", ["20240101-000000"])
    message = f"Check failed\nLog: {old}"
    response = {"error": message}
    with worker.pin_diagnostic_log(response):
        assert response["error"] == message
        make_logs(tmp_path, "simulation", [f"20270101-0000{i:02d}" for i in range(5)])
        with open_log(tool, "simulation", "20270101-000100", monkeypatch).f:
            assert old.exists()
    with open_log(tool, "simulation", "20270101-000101", monkeypatch).f:
        assert not old.exists()
    assert worker.pin_diagnostic_log(response) is None
    assert response["error"] == "Check failed"


def test_recovery_does_not_prune_another_open_recovery_log(tmp_path, monkeypatch):
    tool = load_script(SCRIPTS / "handtop-recovery")
    tool.LOGDIR = str(tmp_path)
    tool.RESULT = str(tmp_path / "last-result.json")
    old = open_log(tool, "recovery", "20240101-000000", monkeypatch)
    with old.f:
        make_logs(tmp_path, "recovery", [f"20270101-0000{i:02d}" for i in range(10)])
        with open_log(tool, "recovery", "20270101-000100", monkeypatch).f:
            assert Path(old.path).exists()
    with open_log(tool, "recovery", "20270101-000101", monkeypatch).f:
        assert not Path(old.path).exists()


def test_pin_ignores_results_that_are_not_worker_responses(monkeypatch):
    monkeypatch.syspath_prepend(str(SRC))
    from handtop_update import worker
    # reboot() returns None on success and a string when systemd refuses.
    assert worker.pin_diagnostic_log(None) is None
    assert worker.pin_diagnostic_log("Access denied") is None


@pytest.mark.parametrize("kind", ["child", "(bad", "update["])
def test_unknown_kinds_are_not_pruned(tmp_path, monkeypatch, kind):
    tool = load_script(SCRIPTS / "handtop-update")
    tool.LOGDIR = str(tmp_path)
    tool.RESULT = str(tmp_path / "last-result.json")
    with open_log(tool, kind, "20270101-000100", monkeypatch).f:
        assert Path(tool.LOGDIR, f"{kind}-20270101-000100.log").exists()


def test_a_linked_log_directory_is_left_alone(logs, tmp_path, monkeypatch):
    tool, kind, limit, directory = logs
    target = tmp_path / "elsewhere"
    target.mkdir()
    paths = make_logs(target, kind, [f"20261231-0000{i:02d}" for i in range(limit + 3)])
    directory.rmdir()
    directory.symlink_to(target, target_is_directory=True)
    current = Mock(path=str(directory / f"{kind}-20270101-000100.log"))
    tool.prune_logs(kind, current)
    assert set(target.iterdir()) == set(paths)


@pytest.mark.parametrize("state", ["deep", "fifo"])
def test_an_unusual_saved_result_skips_pruning(logs, monkeypatch, state):
    tool, kind, limit, directory = logs
    paths = make_logs(directory, kind, [f"20261231-0000{i:02d}" for i in range(limit + 2)])
    if state == "deep":
        Path(tool.RESULT).write_text("[" * 100000 + "]" * 100000, encoding="utf-8")
    else:
        os.mkfifo(tool.RESULT)
    current = Mock(path=str(directory / f"{kind}-20270101-000100.log"))
    tool.prune_logs(kind, current)
    current.assert_called_once()
    assert "could not prune" in current.call_args.args[0]
    assert set(directory.iterdir()) == set(paths)


def test_recovery_never_waits_for_a_held_log(tmp_path, monkeypatch):
    import fcntl
    import time as real_time
    tool = load_script(SCRIPTS / "handtop-recovery")
    tool.LOGDIR = str(tmp_path)
    tool.RESULT = str(tmp_path / "last-result.json")
    path = tmp_path / "recovery-20270101-000100.log"
    with open(path, "a") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX)
        monkeypatch.setattr(tool, "time", SimpleNamespace(strftime=lambda _: "20270101-000100",
                                                          sleep=lambda _: None))
        start = real_time.monotonic()
        log = tool.Log()
        with log.f:
            assert real_time.monotonic() - start < 2
            log.f.flush()
        assert "not pruned this time" in path.read_text()
