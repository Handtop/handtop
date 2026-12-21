"""Download telemetry is optional and has no bearing on verifying the archives."""
from importlib import machinery, util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def worker(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[3] / "overlay/usr/local/sbin/handtop-update"
    loader = machinery.SourceFileLoader("download_worker", str(path))
    module = util.module_from_spec(util.spec_from_loader(loader.name, loader))
    if sys.platform == "win32":
        monkeypatch.setitem(sys.modules, "fcntl", SimpleNamespace())
    loader.exec_module(module)
    module.DOWNLOAD_PROGRESS = str(tmp_path / "run" / "download.json")
    return module


@pytest.mark.parametrize("record,expected", [
    (b"dlstatus:2:43.125:Retrieving file", 43.125), (b"dlstatus:0:0.000:", 0),
    (b"dlstatus:12:100:", 100), (b"dlstatus:2:100.01:", None),
    (b"dlstatus:2:-1.0:", None), (b"dlstatus:2:NaN:", None), (b"dlstatus:2:inf:", None),
    (b"dlstatus:2:4e1:", None), (b"dlstatus:1:12.", None),
    (b"pmstatus:sample:20.0:installing", None), (b"media-change:44.0:", None),
])
def test_parse_acquire_progress(worker, record, expected):
    assert worker.download_percent(record) == expected


@pytest.mark.skipif(not hasattr(os, "pread"), reason="Linux status fd")
def test_partial_throttled_atomic_and_readable(worker, tmp_path, monkeypatch):
    path = Path(worker.DOWNLOAD_PROGRESS)
    path.parent.mkdir()
    clock = Mock(side_effect=[20.0, 20.3, 20.5])
    worker.time = SimpleNamespace(monotonic=clock)
    rename = os.rename
    replaced = []

    def check_rename(src, dst):
        assert Path(dst) == path
        temp = Path(src)
        assert temp == path.with_suffix(".json.new")
        replaced.append(json.loads(temp.read_text()))
        if path.exists():
            assert json.loads(path.read_text()) == replaced[-2]
        rename(src, dst)

    # Observe the file at the atomic replacement boundary.
    monkeypatch.setattr(worker.os, "rename", check_rename)
    with (tmp_path / "records").open("w+b", buffering=0) as stream:
        progress = worker.DownloadProgress(stream.fileno())
        stream.write(b"pmstatus:pkg:6:test\ndlstatus:1:4")
        progress.show()
        assert not path.exists()
        stream.write(b"2.5:hello\n")
        pos = stream.tell()
        progress.show()
        assert stream.tell() == pos
        stream.write(b"dlstatus:1:44:hello\n")
        progress.show()
        assert json.loads(path.read_text()) == {"percent": 42.5, "time": 20.0}
        stream.write(b"dlstatus:1:45:hello\ndlstatus:1:48.2:hello\n")
        progress.show()
        assert replaced == [{"percent": 42.5, "time": 20.0}, {"percent": 48.2, "time": 20.5}]
        assert stat.S_IMODE(path.stat().st_mode) == 0o644


@pytest.mark.skipif(not hasattr(os, "memfd_create"), reason="Linux status fd")
@pytest.mark.parametrize("fails", [False, True])
def test_progress_cleanup(worker, fails):
    path = Path(worker.DOWNLOAD_PROGRESS)

    def download(_cmd, *, timeout, progress):
        assert timeout == 3600
        assert not path.exists()
        os.write(progress.fd, b"dlstatus:1:28.1:downloading\n")
        progress.show()
        assert json.loads(path.read_text())["percent"] == 28.1
        progress_file_from_failed_rename = path.with_suffix(".json.new")
        progress_file_from_failed_rename.write_text("incomplete")
        if fails:
            raise worker.Fail("download failed")
        return "downloaded"

    worker.run = download
    path.parent.mkdir()
    path.write_text("stale")
    if fails:
        with pytest.raises(worker.Fail):
            worker.download_archives(["apt-get"])
    else:
        assert worker.download_archives(["apt-get"]) == "downloaded"
    assert list(path.parent.iterdir()) == []


@pytest.mark.skipif(not hasattr(os, "memfd_create"), reason="Linux status fd")
def test_download_inherits_fd_and_updates_while_child_runs(worker, tmp_path):
    script = tmp_path / "child.py"
    script.write_text(
        "import os, pathlib, sys, time\n"
        "fd = int(sys.argv[2].split('=')[1])\n"
        "os.write(fd, b'dlstatus:1:28.1:downloading\\n')\n"
        "for _ in range(100):\n"
        "    if pathlib.Path(sys.argv[3]).exists():\n"
        "        print('saw progress')\n"
        "        break\n"
        "    time.sleep(0.02)\n")
    result = worker.download_archives([sys.executable, str(script), worker.DOWNLOAD_PROGRESS])
    assert result.stdout.strip() == "saw progress"
    assert not Path(worker.DOWNLOAD_PROGRESS).exists()


def test_app_progress_or_finished_files(worker, tmp_path, monkeypatch):
    from handtop_update import worker as app_worker

    monkeypatch.setattr(app_worker, "FAKE", None)
    path = Path(worker.DOWNLOAD_PROGRESS)
    path.parent.mkdir()
    monkeypatch.setattr(app_worker, "DOWNLOAD_PROGRESS", str(path))
    finished = Mock(return_value=7.0)
    monkeypatch.setattr(app_worker, "downloaded_mb", finished)
    now = time.monotonic()
    path.write_text(json.dumps({"time": now, "percent": 32.5}))
    assert app_worker.download_amount(100, now - 1) == 32.5
    finished.assert_not_called()
    assert app_worker.download_amount(100, now + 1) == 7.0
    for bad in ({"time": now - 4, "percent": 25}, {"time": now, "percent": "60"},
                {"time": now, "percent": float("nan")}, {"time": now, "percent": 101},
                {"time": now + 100, "percent": 25}, None):
        path.write_text(json.dumps(bad))
        assert app_worker.download_amount(100, now - 15) == 7.0
    path.unlink()
    assert app_worker.download_amount(100, now - 15) == 7.0
