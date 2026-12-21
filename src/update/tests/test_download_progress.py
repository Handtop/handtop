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

    # The scratch directory is owned by the test runner. Keep the real mode and file type.
    def root_owned(path):
        info = os.lstat(path)
        return SimpleNamespace(st_mode=info.st_mode, st_uid=0)

    module.os = SimpleNamespace(**dict(vars(os), lstat=root_owned))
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
    path.parent.mkdir(mode=0o755)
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
    path.parent.mkdir(mode=0o755)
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


@pytest.mark.skipif(not hasattr(os, "memfd_create"), reason="Linux progress directory")
@pytest.mark.parametrize("kind", ["symlink", "file", "wrong-owner", "writable"])
def test_worker_skips_unsafe_progress_directory(worker, tmp_path, monkeypatch, kind):
    directory = Path(worker.DOWNLOAD_PROGRESS).parent
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    sentinel = target / "download.json"
    sentinel.write_text("keep")
    if kind == "symlink":
        directory.symlink_to(target, target_is_directory=True)
    elif kind == "file":
        directory.write_text("keep")
    else:
        directory.mkdir(mode=0o755)
        if kind == "wrong-owner":
            mode = directory.stat().st_mode
            monkeypatch.setattr(worker.os, "lstat", Mock(return_value=SimpleNamespace(st_mode=mode, st_uid=1000)))
        else:
            directory.chmod(0o777)
    worker.run = Mock(return_value="downloaded")
    assert worker.download_archives(["apt-get"]) == "downloaded"
    worker.run.assert_called_once_with(["apt-get"], timeout=3600)
    assert sentinel.read_text() == "keep" and stat.S_IMODE(target.stat().st_mode) == 0o700
    if kind == "file":
        assert directory.read_text() == "keep"


@pytest.mark.skipif(not hasattr(os, "memfd_create"), reason="Linux progress file")
@pytest.mark.parametrize("kind", ["symlink", "fifo", "hardlink"])
def test_worker_clears_stale_staging_file_without_opening_it(worker, tmp_path, monkeypatch, kind):
    final = Path(worker.DOWNLOAD_PROGRESS)
    temp = final.with_suffix(".json.new")
    sentinel = tmp_path / "sentinel"
    sentinel.write_text("keep")
    final.parent.mkdir(mode=0o755)
    if kind == "symlink":
        temp.symlink_to(sentinel)
    elif kind == "fifo":
        os.mkfifo(temp)
    else:
        os.link(sentinel, temp)

    def open_staging(path, *args, **kwargs):
        if Path(path) == temp:
            assert not os.path.lexists(path), "refuse to open the stale staging entry"
        return os.open(path, *args, **kwargs)

    def download(_cmd, *, timeout, progress):
        os.write(progress.fd, b"dlstatus:1:28.1:downloading\n")
        progress.show()
        assert json.loads(final.read_text())["percent"] == 28.1
        return "downloaded"

    monkeypatch.setattr(worker.os, "open", open_staging)
    worker.run = download
    assert worker.download_archives(["apt-get"]) == "downloaded"
    assert sentinel.read_text() == "keep"
    assert not list(final.parent.iterdir())


@pytest.fixture
def app_progress(worker, monkeypatch):
    from handtop_update import worker as app_worker

    monkeypatch.setattr(app_worker, "FAKE", None)
    path = Path(worker.DOWNLOAD_PROGRESS)
    path.parent.mkdir()
    monkeypatch.setattr(app_worker, "DOWNLOAD_PROGRESS", str(path))

    def root_owned(fd):
        return SimpleNamespace(st_mode=os.fstat(fd).st_mode, st_uid=0)

    monkeypatch.setattr(app_worker, "os", SimpleNamespace(**dict(vars(os), fstat=root_owned)))
    return app_worker, path


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="Linux progress file")
def test_app_progress_requires_fresh_bounded_record(app_progress):
    app_worker, path = app_progress
    now = time.monotonic()
    valid = json.dumps({"time": now, "percent": 32.5})
    path.write_text(valid)
    assert app_worker.download_percent(now - 1) == 32.5
    assert app_worker.download_percent(now + 1) is None
    for bad in ({"time": now - 4, "percent": 25}, {"time": now, "percent": "60"},
                {"time": now, "percent": float("nan")}, {"time": now, "percent": 101},
                {"time": now + 100, "percent": 25}, None):
        path.write_text(json.dumps(bad))
        assert app_worker.download_percent(now - 15) is None
    path.write_text(valid.ljust(257))
    assert app_worker.download_percent(now - 15) is None
    path.unlink()
    assert app_worker.download_percent(now - 15) is None


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="Linux progress file")
def test_app_rejects_a_link_or_non_root_file_before_reading(app_progress, monkeypatch):
    app_worker, path = app_progress
    now = time.monotonic()
    target = path.with_name("target.json")
    target.write_text(json.dumps({"time": now, "percent": 32.5}))
    read = Mock(side_effect=AssertionError("untrusted file reached read"))
    monkeypatch.setattr(app_worker.os, "read", read)
    path.symlink_to(target)
    assert app_worker.download_percent(now - 1) is None
    path.unlink()
    target.rename(path)
    monkeypatch.setattr(app_worker.os, "fstat",
                        Mock(return_value=SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_uid=1000)))
    assert app_worker.download_percent(now - 1) is None
    read.assert_not_called()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="Linux FIFO")
def test_app_progress_fifo_does_not_block(app_progress):
    app_worker, path = app_progress
    os.mkfifo(path)
    # A subprocess deadline keeps a regression to blocking open from hanging the suite.
    script = """
import sys
sys.path.insert(0, sys.argv[1])
from handtop_update import worker
worker.FAKE = None
worker.DOWNLOAD_PROGRESS = sys.argv[2]
assert worker.download_percent(0) is None
"""
    subprocess.run([sys.executable, "-c", script, str(Path(app_worker.__file__).resolve().parents[1]), str(path)],
                   check=True, timeout=4)
