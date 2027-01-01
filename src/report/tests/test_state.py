"""state.py: what the handheld is doing now, read from a pretend one. No name ever gets in."""
import json
import os
import types

import pytest

from handtop_report import collect, redact, state

BUDS, PC = "준수’s AirPods Pro", "JASONS-PC"
SETTINGS = """- Name: bluetooth.autoswitch-to-headset-profile
  Desc: x
  Type: Boolean
  Default: true
  Value: true

- Name: handtop.mono
  Desc: Play left and right mixed on both sides
  Type: Boolean
  Default: false
  Value: true\t[Saved: true]

- Name: handtop.one-speaker
  Desc: x
  Type: Boolean
  Default: false
  Value: false
"""
OUTPUTS = [
    {"name": "DSI-1", "enabled": True, "make": None, "model": None, "modes": [
        {"width": 640, "height": 480, "refresh": 60.0, "current": True}]},
    {"name": "HDMI-A-1", "enabled": True, "make": "Samsung Electric Company", "model": "Anna's TV", "serial": "H4ZR", "modes": [
        {"width": 1920, "height": 1080, "refresh": 59.94, "current": True}]}]


@pytest.fixture
def handheld(tmp_path, monkeypatch):
    def put(path, text):
        path = tmp_path / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    put("proc/uptime", "11100.5 30000.1\n")
    put("proc/meminfo", "MemTotal:         973828 kB\nMemFree: 1 kB\nMemAvailable:     512000 kB\n")
    put("proc/modules", "btusb 1 0 - Live 0x0\nrfcomm 1 0 - Live\nsunxi_cedrus 1 0 - Live\nsnd_soc_sunxi_ahub 1 0\n")
    put("sys/power/suspend_stats/success", "2\n"); put("sys/power/suspend_stats/fail", "1\n")
    put("sys/class/power_supply/battery/capacity", "64\n"); put("sys/class/power_supply/battery/status", "Discharging\n")
    put("sys/class/power_supply/axp20x-usb/online", "0\n")
    put("run/handtop-sound-now", "bluetooth 0 2\n")
    put("config/rg35xxh/display-mode", "extend\n"); put("config/rg35xxh/theme", "annas-theme\n")
    put("config/rg35xxh/external-controller", "# x\nadapter = 8C:88:4B:05:F6:B2\nxbox-bt = classic\n")
    put("config/rg35xxh/controls/Anna plays Doom.conf", ""); put("config/rg35xxh/controls/active", "Anna plays Doom\n")
    for port, vendor, product, name in (("5-1", "0bda", "a729", "Realtek"), ("3-1", "046d", "c52b", "Anna's mouse"), ("usb5", "1d6b", "0001", "hub")):
        put(f"sys/bus/usb/devices/{port}/idVendor", vendor + "\n"); put(f"sys/bus/usb/devices/{port}/idProduct", product + "\n")
        put(f"sys/bus/usb/devices/{port}/product", name + "\n")
    (tmp_path / "sys/bus/usb/drivers/btusb").mkdir(parents=True)
    (tmp_path / "sys/bus/usb/devices/5-1/5-1:1.0").mkdir()
    (tmp_path / "sys/bus/usb/devices/5-1/5-1:1.0/driver").symlink_to(tmp_path / "sys/bus/usb/drivers/btusb")
    (tmp_path / "bt/hci0").mkdir(parents=True); (tmp_path / "bt/hci1").mkdir()
    (tmp_path / "bt/hci0/device").symlink_to(tmp_path / "sys/bus/usb/devices/5-1/5-1:1.0")
    bt = types.SimpleNamespace(
        BUILT_IN="built-in", SYSFS=str(tmp_path / "bt"), adapters=lambda: {"hci1": "built-in", "hci0": "usb"},
        objects=lambda: {
            "/org/bluez/hci0": {"org.bluez.Adapter1": {"Powered": True, "Alias": "Anna's console", "Address": "8C:88:4B:05:F6:B2"}},
            "/org/bluez/hci1": {"org.bluez.Adapter1": {"Powered": False}},
            "/org/bluez/hci0/a": {"org.bluez.Device1": {"Alias": BUDS, "Icon": "audio-headphones", "Connected": True, "Paired": True}},
            "/org/bluez/hci0/b": {"org.bluez.Device1": {"Alias": PC, "Icon": "computer", "Connected": False, "Paired": True}}})
    monkeypatch.setattr(state.importlib, "import_module", lambda _name: bt)
    monkeypatch.setattr(state, "_SYS", tmp_path / "sys"); monkeypatch.setattr(state, "_PROC", tmp_path / "proc")
    monkeypatch.setattr(state.os, "uname", lambda: types.SimpleNamespace(release="7.2.0"))
    monkeypatch.setattr(state, "_profile_tools", lambda: None)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run")); monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return tmp_path


def command(argv):
    return {"wlr-randr": json.dumps(OUTPUTS), "wpctl": SETTINGS}.get(argv[0])


def test_every_line(handheld):
    lines = state.lines(command, collect._probe)
    room = lines.pop(1)
    assert room.startswith("memory 500 of 951 MB free, card ")
    assert lines == [
        "up 3 h 5 min, slept 2 times (1 failed), kernel 7.2.0",
        "battery 64 %, discharging, charger out",
        "screens: DSI-1 640x480 60 Hz, HDMI-A-1 1920x1080 60 Hz; layout extend",
        "sound: bluetooth, volume step 2 of 3, mono",
        "Bluetooth: built-in off (hci1), USB 0bda:a729 on (hci0); 2 paired, connected: audio-headphones",
        "USB devices: 046d:c52b (no driver), 0bda:a729 (btusb)",
        "External Controller: off; better compatibility on, battery saver off, adapter USB",
        "theme own; Controls: 1 changed profile, another profile in use",
        "modules: btusb, rfcomm, sunxi_cedrus, snd_soc_sunxi_ahub; not loaded: rocknix_singleadc_joypad"]


def test_stick_lights_only_where_there_are_some(handheld, monkeypatch):
    monkeypatch.setattr(state, "_STICK_LIGHTS", handheld / "stick-lights")
    assert not any("stick lights" in line for line in state.lines(command, collect._probe))
    led = handheld / "sys/class/leds/rgb:kbd_backlight"
    led.mkdir(parents=True)
    (led / "brightness").write_text("0\n")
    assert state._stick_lights(command) == "stick lights: never set; power off"
    (led / "brightness").write_text("1\n")
    (handheld / "stick-lights").write_text("on breathe-slow 5 60 ff5000 0000ff red\n")
    line = "stick lights: on, breathe-slow, speed 5, 60 %, ff5000 0000ff, red on low battery on; power on"
    assert line in state.lines(command, collect._probe) and redact.redact_line(line, strict=False) == line


def test_no_name_or_address(handheld):
    text = "\n".join(state.lines(command, collect._probe))
    for private in ("Anna", "준수", "JASON", "8C:88", "Samsung", "H4ZR", "Realtek", str(handheld)):
        assert private not in text


def test_the_redaction_leaves_the_lines_alone(handheld, monkeypatch):
    lines = state.lines(command, collect._probe)
    assert [redact.redact_line(line, strict=False) for line in lines] == lines
    monkeypatch.setattr(collect, "_command", command)
    events = collect.state_events()
    assert [e["line"] for e in events] == lines and {e["group"] for e in events} == {"now"}


def test_an_unidentified_display(handheld):
    outputs = json.loads(json.dumps(OUTPUTS)); outputs[1].update(make=None, model=None)
    assert "HDMI-A-1 1920x1080 60 Hz (display not identified)" in state._screens(lambda _argv: json.dumps(outputs))


def test_a_part_that_fails_takes_nothing_else_with_it(handheld):
    os.remove(handheld / "sys/class/power_supply/battery/capacity")
    (handheld / "run/handtop-sound-now").write_text("half a li")
    lines = state.lines(lambda _argv: None, collect._probe)
    assert not any(line.startswith(("battery", "screens", "sound")) for line in lines) and len(lines) == 7
