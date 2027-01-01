"""handtop-stick-lights: what it sends to the lights around the sticks, and when."""
import fcntl
import importlib.machinery
import importlib.util
import os
import pty
import re
import subprocess
import sys
import termios
import tty
from pathlib import Path
from types import SimpleNamespace

import pytest

TOP = Path(__file__).resolve().parents[1]
TOOL = TOP / "overlay/usr/local/sbin/handtop-stick-lights"
SUDOERS = TOP / "overlay/etc/sudoers.d/rg35xxh-sticklights"
LEFT, RIGHT, RED = bytes.fromhex("ff5000"), bytes.fromhex("0000ff"), bytes.fromhex("ff0000")


def reference(percent, left, right, mode=1):
    """ROCKNIX's message (mode 1; Knulli's for 2 to 4): mode, brightness, eight times the right stick, eight times the left, the sum."""
    values = [mode, round(percent * 2.55)] + list(right) * 8 + list(left) * 8
    return bytes(values + [sum(values) % 256])


@pytest.fixture
def lights(tmp_path, monkeypatch):
    for name in ("SYS", "DEV", "RUN"):
        (tmp_path / name).mkdir()
        monkeypatch.setenv("HANDTOP_LIGHTS_" + name, str(tmp_path / name))
    monkeypatch.setenv("HANDTOP_LIGHTS_SAVED", str(tmp_path / "state/stick-lights"))
    sys_dir, master_slave = tmp_path / "SYS", pty.openpty()
    (sys_dir / "class/leds/rgb:kbd_backlight").mkdir(parents=True)
    led = sys_dir / "class/leds/rgb:kbd_backlight/brightness"
    led.write_text("0\n")
    (sys_dir / "class/tty").mkdir()
    for number, address in ((0, "5000000"), (1, "5000400"), (2, "5001400")):    # the third is the lights'
        place = sys_dir / f"devices/{address}.serial/{address}.serial:0/{address}.serial:0.0/tty/ttyS{number}"
        place.mkdir(parents=True)
        (sys_dir / f"class/tty/ttyS{number}").symlink_to(place)
    (tmp_path / "DEV/ttyS2").symlink_to(os.ttyname(master_slave[1]))
    os.set_blocking(master_slave[0], False)
    loader = importlib.machinery.SourceFileLoader("stick_lights", str(TOOL))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    loader.exec_module(mod)
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)

    class Lights:
        tool, run, saved, slave = mod, tmp_path / "RUN", tmp_path / "state/stick-lights", master_slave[1]

        def __call__(self, *argv):
            """Run the command; return (power, the messages sent)."""
            assert mod.main(list(argv)) == 0
            try:
                data = os.read(master_slave[0], 4096)
            except BlockingIOError:
                data = b""
            messages = []
            while data:
                size = 6 if data[0] in (5, 6) else 51
                messages.append(data[:size])
                data = data[size:]
            return led.read_text().strip(), messages
    yield Lights()
    for fd in master_slave:
        os.close(fd)


def test_a_choice_is_saved_and_shown(lights):
    message = reference(60, LEFT, RIGHT)
    assert lights("set", "on", "steady", "5", "60", "ff5000", "0000ff", "red") == ("1", [message] * 2)     # just got its power
    assert lights.saved.read_text() == "on steady 5 60 ff5000 0000ff red\n"
    attr = termios.tcgetattr(lights.slave)
    assert attr[4] == attr[5] == termios.B115200 and not attr[1] & termios.OPOST and not attr[tty.LFLAG]
    assert lights("set", "on", "steady", "5", "100", "ff5000", "0000ff", "red") == ("1", [reference(100, LEFT, RIGHT)])
    assert lights("set", "off", "steady", "5", "100", "ff5000", "0000ff", "red") == ("0", [])


def test_each_effect(lights):
    """The numbers and forms Knulli's script uses on the same chip."""
    def show(effect, speed="5"):
        return lights("set", "on", effect, speed, "60", "ff5000", "0000ff", "red")[1][-1]
    for mode, effect in enumerate(("steady", "breathe-fast", "breathe-medium", "breathe-slow"), 1):
        assert show(effect) == reference(60, LEFT, RIGHT, mode)
    assert show("cycle") == bytes([5, 153, 1, 1, 13, 173])
    assert show("rainbow", "100") == bytes([6, 153, 1, 1, 255, (6 + 153 + 2 + 255) % 256])


def test_a_start_and_a_wake_up_send_it_again(lights):
    assert lights("apply") == ("0", [])                                # nothing chosen yet: dark
    lights("set", "on", "steady", "5", "60", "ff5000", "0000ff", "red")
    assert lights("apply") == ("1", [reference(60, LEFT, RIGHT)] * 2)  # the LED says on, the controller forgot


def test_breathing_red_while_the_battery_is_low(lights):
    lights("set", "on", "steady", "5", "60", "ff5000", "0000ff", "red")
    assert lights("low") == ("1", [reference(60, RED, RED, 4)])
    assert lights("low") == ("1", [])
    assert lights("normal") == ("1", [reference(60, LEFT, RIGHT)])
    lights("set", "on", "steady", "5", "60", "ff5000", "0000ff", "plain")
    assert lights("low") == ("1", [reference(60, LEFT, RIGHT)])
    lights("set", "off", "steady", "5", "60", "ff5000", "0000ff", "red")
    assert lights("normal") == lights("low") == ("0", [])              # off stays off


def test_dark_during_screen_off(lights):
    lights("set", "on", "steady", "5", "60", "ff5000", "0000ff", "red")
    (lights.run / "rg35xxh-lowpower").mkdir()
    assert lights("apply") == lights("low") == ("0", [])
    (lights.run / "rg35xxh-lowpower").rmdir()
    assert lights("apply") == ("1", [reference(60, RED, RED, 4)] * 2)


def test_screen_off_ending_while_it_works_isnt_missed(lights, monkeypatch):
    lights("set", "on", "steady", "5", "60", "ff5000", "0000ff", "red")
    (lights.run / "rg35xxh-lowpower").mkdir()
    power = lights.tool.power

    def ends(path, on):
        power(path, on)
        if (lights.run / "rg35xxh-lowpower").exists():
            (lights.run / "rg35xxh-lowpower").rmdir()
    monkeypatch.setattr(lights.tool, "power", ends)
    assert lights("apply")[0] == "1"


def test_a_model_without_lights_and_a_port_that_is_missing(lights, tmp_path, capsys):
    (tmp_path / "SYS/class/tty/ttyS2").unlink()
    assert lights.tool.main(["set", "on", "steady", "5", "60", "ff5000", "0000ff", "red"]) == 1
    assert "no serial port 5001400.serial" in capsys.readouterr().err
    led = tmp_path / "SYS/class/leds/rgb:kbd_backlight/brightness"
    assert led.read_text().strip() == "0"
    assert not lights.saved.exists()
    led.unlink()
    keyboard = tmp_path / "SYS/class/leds/usb:kbd_backlight/brightness"
    keyboard.parent.mkdir()
    keyboard.write_text("47")
    for argv in (["apply"], ["low"], ["set", "on", "steady", "5", "60", "ff5000", "0000ff", "red"]):
        assert lights.tool.main(argv) == 0
    assert not lights.saved.exists()
    assert keyboard.read_text() == "47"


def test_retry_after_serial_failure(lights, monkeypatch):
    lights("set", "on", "steady", "5", "60", "ff5000", "0000ff", "red")
    lights("low")
    def failed_send(*args):
        raise OSError("no port")

    with monkeypatch.context() as m:
        m.setattr(lights.tool, "send", failed_send)
        assert lights.tool.main(["normal"]) == 1
        assert Path(lights.tool.led()).read_text().strip() == "0"
    assert lights("normal") == ("1", [reference(60, LEFT, RIGHT)] * 2)
    assert lights("normal") == ("1", [])


def test_serial_setup_failure_keeps_the_previous_choice(lights, monkeypatch):
    lights("set", "off", "steady", "5", "60", "ff5000", "0000ff", "red")
    before = lights.saved.read_text()

    def broken(*args):
        raise termios.error(5, "Input/output error")

    monkeypatch.setattr(termios, "tcsetattr", broken)
    assert lights.tool.main(["set", "on", "steady", "5", "60", "ff5000", "0000ff", "red"]) == 1
    assert Path(lights.tool.led()).read_text().strip() == "0"
    assert lights.saved.read_text() == before


def test_first_send_can_already_trigger_a_fresh_apply(lights, monkeypatch):
    # Suspend may interrupt the very first edit, before there is a saved file.
    send = lights.tool.send

    def first(*args):
        assert not lights.saved.exists()
        assert lights.saved.with_suffix(".new").exists()
        send(*args)

    monkeypatch.setattr(lights.tool, "send", first)
    lights("set", "on", "steady", "5", "60", "ff5000", "0000ff", "red")
    assert lights.saved.exists() and not lights.saved.with_suffix(".new").exists()


def test_lock_is_private_and_a_busy_owner_has_a_deadline(lights, monkeypatch):
    def busy(fd, flags):
        assert flags & fcntl.LOCK_NB
        raise BlockingIOError()
    monkeypatch.setattr(fcntl, "flock", busy)
    assert lights.tool.main(["low"]) == 1
    assert (lights.run / "handtop-stick-lights.lock").stat().st_mode & 0o077 == 0
    assert not (lights.run / "handtop-stick-lights-low").exists()


BAD = (["set"], ["set", "on", "disco", "5", "60", "ff5000", "0000ff", "red"],
       ["set", "on", "cycle", "0", "60", "ff5000", "0000ff", "red"], ["set", "on", "60", "ff5000", "0000ff", "red"],
       ["set", "on", "steady", "5", "0", "ff5000", "0000ff", "red"], ["set", "on", "steady", "5", "101", "ff5000", "0000ff", "red"],
       ["set", "on", "steady", "5", "60", "ff500", "0000ff", "red"], ["set", "on", "steady", "5", "60", "ff5000", "0000ff", "red", "x"],
       ["set", "on", "steady", "5", "60", "ff5000", "../../x", "red"], ["apply", "x"], ["low", "x"], [], ["x"])


@pytest.mark.parametrize("argv", BAD)
def test_anything_else_is_refused(lights, argv):
    assert lights.tool.main(argv) == 2
    assert not lights.saved.exists()


def test_a_damaged_file_means_off(lights):
    lights.saved.parent.mkdir()
    for content in (b"", b"on steady 5 60 red", b"\xff\xfe", b"on steady 5 900 ff5000 0000ff red", b"on disco 5 60 ff5000 0000ff red"):
        lights.saved.write_bytes(content)
        assert lights("apply") == ("0", [])


def test_what_the_desktop_user_may_run():
    rule = [part.strip() for part in SUDOERS.read_text().splitlines()[-1].split("NOPASSWD:")[1].split(", ")]
    path = "/usr/local/sbin/handtop-stick-lights "
    assert rule[:2] == [path + "low", path + "normal"]
    allowed = re.compile(rule[2].removeprefix(path))
    assert allowed.fullmatch("set on breathe-slow 5 60 ff5000 0000ff red")
    for args in ("set on breathe-slow 5 60 ff5000 0000ff red; id", "set on breathe-slow 5 60 ff5000 0000ff red x", "apply", "set"):
        assert not allowed.search(args)


def test_controls_speaks_the_same_language(lights, monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(TOP / "src/controls"))
    pytest.importorskip("gi")
    from handtop_controls import sticklights
    monkeypatch.setattr(sticklights, "SAVED", str(lights.saved))
    assert sticklights.load() == sticklights.DEFAULT == lights.tool.OFF
    choice = {"on": True, "effect": "rainbow", "speed": 40, "percent": 35, "left": "ff5000", "right": "0000ff", "red": False}
    lights("set", *sticklights.words(choice))
    assert sticklights.load() == choice == lights.tool.saved()
    lights.saved.write_text("on steady 5 60 zzzzzz 0000ff red")
    assert sticklights.load() == sticklights.DEFAULT
    assert {name for name, _title in sticklights.EFFECTS} == set(lights.tool.EFFECTS)
    assert {lights.tool.EFFECTS[name] for name in sticklights.OWN_COLOURS} == set(lights.tool.OWN_COLOURS)
    assert all(lights.tool.parse(["on", "steady", "5", "60", colour, colour, "red"]) for _name, colour in sticklights.COLOURS)


def run_watcher(tmp_path, sudo, steps):
    """Its own levels, and nothing when the level doesn't change."""
    supply, log = tmp_path / "supply", tmp_path / "log"
    for path, text in (("battery/capacity", "9"), ("battery/status", "Discharging"), ("axp20x-usb/online", "0")):
        (supply / path).parent.mkdir(parents=True, exist_ok=True)
        (supply / path).write_text(text + "\n")
    (tmp_path / "bin").mkdir()
    for name, body in (("sudo", sudo), ("notify-send", "exit 0"), ("sync", 'echo sync >> "$XDG_RUNTIME_DIR/log"')):
        (tmp_path / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
        (tmp_path / "bin" / name).chmod(0o755)
    script = (TOP / "overlay/usr/local/bin/rg35xxh-lowbattery").read_text()
    script = script.replace("/sys/class/power_supply", str(supply))
    head, tail = script.rsplit('case "${1:-}" in', 1)
    assert "--watch" in tail
    # In use the next check is 30 s later. Let each fake sender exit between polls.
    steps = """
poll() {
    check
    while [ -n "${LIGHTS_PID:-}" ] && kill -0 "$LIGHTS_PID" 2>/dev/null; do sleep 0.02; done
}
""" + steps.replace("SUPPLY", str(supply))
    subprocess.run(["dash", "-c", head + steps], check=True, timeout=15, stdout=subprocess.DEVNULL,
                   env={"PATH": f"{tmp_path}/bin:/usr/bin:/bin", "XDG_RUNTIME_DIR": str(tmp_path),
                        "RG35XXH_LOWBATTERY_DRYRUN": "1", "RG35XXH_LOWBATTERY_DELAY": "0",
                        "RG35XXH_POWER_CONF": "/nonexistent"})
    return log.read_text().split()


def test_the_low_battery_watcher_says_it_once(tmp_path):
    steps = """poll; poll; echo 1 > SUPPLY/axp20x-usb/online; poll; poll
echo 0 > SUPPLY/axp20x-usb/online; poll; echo 50 > SUPPLY/battery/capacity; poll"""
    assert run_watcher(tmp_path, 'echo "$3" >> "$XDG_RUNTIME_DIR/log"', steps) == ["low", "normal", "low", "normal"]


def test_stuck_lights_cannot_hold_up_shutdown(tmp_path):
    sender = 'sleep 1; echo done >> "$XDG_RUNTIME_DIR/log"'
    assert run_watcher(tmp_path, sender, "echo 5 > SUPPLY/battery/capacity; poll") == ["sync", "done"]


def test_failed_battery_request_is_retried(tmp_path):
    sender = """echo "$3" >> "$XDG_RUNTIME_DIR/log"
[ -e "$XDG_RUNTIME_DIR/tried" ] || { touch "$XDG_RUNTIME_DIR/tried"; exit 1; }"""
    assert run_watcher(tmp_path, sender, "poll; poll; poll") == ["low", "low"]


@pytest.mark.parametrize("timer_fired", [False, True])
def test_close_preserves_the_last_edit(monkeypatch, timer_fired):
    """The GLib loop stops on destroy. No completion callback can launch the final change."""
    import threading

    timers, sent = {}, []
    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def record(args, **kw):
        sent.append(args[args.index("set") + 1])
        if len(sent) == 1:
            started.set()
            release.wait(3)
        else:
            finished.set()
        return subprocess.CompletedProcess(args, 0, stderr="")

    def timer(ms, callback):
        timers[1] = callback
        return 1

    glib = SimpleNamespace(timeout_add=timer, source_remove=timers.pop, idle_add=lambda *args: None)
    gio = SimpleNamespace(SubprocessFlags=SimpleNamespace(STDERR_PIPE=1),
                          Subprocess=SimpleNamespace(new=lambda args, flags: SimpleNamespace(
                              communicate_utf8_async=lambda *a: threading.Thread(target=record, args=(args,)).start())))
    monkeypatch.setitem(sys.modules, "gi", SimpleNamespace(require_version=lambda *args: None))
    monkeypatch.setitem(sys.modules, "gi.repository", SimpleNamespace(GLib=glib, Gio=gio, Gtk=None, Gdk=None))
    spec = importlib.util.spec_from_file_location("lights_ui", TOP / "src/controls/handtop_controls/sticklights.py")
    ui = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ui)
    monkeypatch.setattr(ui, "subprocess", SimpleNamespace(run=record, Popen=record, PIPE=-1, DEVNULL=-3))
    page = ui.StickLightsMixin()
    page.lights = dict(ui.DEFAULT)
    page._filling_lights = page.lights_busy = page.lights_again = False
    page.lights_sides, page.lights_wait = ["left"], None
    page._lights_show = lambda *args: None
    page._lights_set(on=True)
    timers.pop(1)()
    try:
        assert started.wait(2)
        page._lights_set(on=False)
        if timer_fired:
            timers.pop(1)()
        page.lights_stop()
        assert not timers and not finished.wait(0.1)
    finally:
        release.set()
    assert finished.wait(2)
    assert sent == ["on", "off"]


def test_late_requests_run_again_even_if_apply_is_finishing():
    # systemd may merge a second start into the running oneshot. A restart includes a new start.
    for name in ("usr/local/sbin/rg35xxh-lowpower", "usr/lib/systemd/system-sleep/handtop-resumed"):
        script = (TOP / "overlay" / name).read_text()
        assert "systemctl --no-block restart handtop-stick-lights.service" in script
    service = (TOP / "overlay/etc/systemd/system/handtop-stick-lights.service").read_text()
    assert "ConditionPathExists=/sys/class/leds/rgb:kbd_backlight/brightness" in service
    assert "ConditionPathExists=|/var/lib/handtop/stick-lights.new" in service
    assert "ConditionPathExists=|/var/lib/handtop/stick-lights" in service
