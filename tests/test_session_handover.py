"""Run the handover in dash with simulated groups. No real signals or desktop clients."""
from pathlib import Path
import subprocess
import time

AUTOSTART = Path(__file__).resolve().parents[1] / "overlay/etc/xdg/labwc/autostart"
PGID = "rg35xxh-autostart.pgid"

STUBS = """
HOME=. XDG_RUNTIME_DIR=. LABWC_PID=$1
ps() {
  case "$2" in
    pgid=,args=)
      group=$(cat rg35xxh-autostart.pgid)
      if [ "$group" != 111 ] || [ ! -e released ]; then echo "$group sh /etc/xdg/labwc/autostart"; fi ;;
    pgid=) if [ "$1" = -o ]; then echo "$LABWC_PID"; elif [ ! -e released ]; then echo 111; fi ;;
  esac
}
kill() {
  case "$1" in
    -0) [ ! -e "dead-$2" ] ;;
    *) echo "$1 $2" >> signals; touch "stopping-$LABWC_PID" ;;
  esac
}
flock() { touch "locking-$LABWC_PID"; [ ! -e timeout ] && command flock "$@"; }
labwc() { echo "$*" >> labwc-calls; }
"""


def start(folder, pid):
    # Stop just before log rotation. The helpers must not inherit the lock.
    head, marker, _ = AUTOSTART.read_text().partition("# Rotate the logs")
    assert marker and "rg35xxh-inputd >>" not in head
    script = STUBS + head + """
    (exec 8>>rg35xxh-autostart.lock; command flock -n 8) || exit 2
    echo "$LABWC_PID" >> launches
    """
    return subprocess.Popen(["dash", "-c", script, "autostart", str(pid)], cwd=folder)


def until(folder, *names):
    end = time.monotonic() + 5
    while not any((folder / name).exists() for name in names):
        assert time.monotonic() < end, names
        time.sleep(0.01)


def test_crash_while_draining_old_group(tmp_path):
    (tmp_path / PGID).write_bytes(b"111\n")
    first = start(tmp_path, 222)
    try:
        until(tmp_path, "stopping-222")
        (tmp_path / "dead-222").touch()
        second = start(tmp_path, 333)
        try:
            until(tmp_path, "locking-333", "stopping-333")
        finally:
            (tmp_path / "released").touch()
            assert second.wait(timeout=12) == 0
    finally:
        (tmp_path / "released").touch()
        assert first.wait(timeout=7) == 0
    assert (tmp_path / "launches").read_text().splitlines() == ["333"]
    assert (tmp_path / PGID).read_text().strip() == "333"
    assert (tmp_path / "signals").read_text().splitlines() == ["-TERM -111"]


def test_late_autostart_cannot_stop_the_new_session(tmp_path):
    (tmp_path / PGID).write_bytes(b"333\n")
    (tmp_path / "dead-222").touch()
    (tmp_path / "released").touch()
    assert start(tmp_path, 222).wait(timeout=5) == 0
    assert not (tmp_path / "signals").exists()
    assert not (tmp_path / "launches").exists()
    assert (tmp_path / PGID).read_text().strip() == "333"
    assert not (tmp_path / "rg35xxh-session-starts").exists()


def test_existing_group_is_replaced_on_normal_login(tmp_path):
    (tmp_path / PGID).write_bytes(b"222\n")
    (tmp_path / "released").touch()
    assert start(tmp_path, 333).wait(timeout=5) == 0
    assert (tmp_path / "signals").read_text().splitlines() == ["-TERM -222"]
    assert (tmp_path / "launches").read_text().splitlines() == ["333"]
    assert (tmp_path / "rg35xxh-session-starts").read_text().strip() == "0"


def test_lock_timeout_keeps_failed_start_limit(tmp_path):
    (tmp_path / "timeout").touch()
    (tmp_path / "rg35xxh-session-starts").write_bytes(b"2\n")
    assert start(tmp_path, 333).wait(timeout=5) != 0
    assert (tmp_path / "labwc-calls").read_text().splitlines() == ["--exit"]
    assert (tmp_path / "rg35xxh-session-starts").read_text().strip() == "2"
    assert not (tmp_path / "launches").exists()


def test_login_keeps_a_button_wake_until_the_panel_is_back(tmp_path):
    # Only the recovery block, with the old session gone. /run survives a fresh runtime directory.
    _, marker, tail = AUTOSTART.read_text().partition("# Screen off left on")
    recovery, end, _ = tail.partition("rg35xxh-battery-saver --apply")
    assert marker and end
    script = """
R=. L=.
flock() { [ ! -e busy ]; }
timeout() { shift 3; "$@"; }
sudo() { touch called; return "$status"; }
"""
    script += marker + recovery.replace("/run/rg35xxh-lowpower", "./lowpower")
    flag = tmp_path / "rg35xxh-screen-off"
    (tmp_path / "lowpower").mkdir()

    def login(status):
        subprocess.run(["sh", "-c", f"status={status}\n" + script], cwd=tmp_path, timeout=5, check=True)

    flag.write_bytes(b"music\n")
    busy = tmp_path / "busy"
    busy.touch()
    login(0)
    assert not (tmp_path / "called").exists() and flag.read_bytes() == b"music\n"
    busy.unlink()
    for failure in (1, 124):
        flag.unlink()
        login(failure)
        assert flag.exists()
    login(3)  # only a core or governor failed
    assert not flag.exists()
    flag.touch()
    login(0)
    assert not flag.exists()
