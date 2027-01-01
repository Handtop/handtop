"""The built-in Bluetooth adapter and a USB one side by side: the helper External Controller and its
services share, and rg35xxh-bluetooth, with a pretend /sys and a stand-in for BlueZ's busctl."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

TOP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOP / "overlay/usr/local/lib/handtop-bluetooth"))
import handtop_bluetooth as hb  # noqa: E402

SCRIPT = TOP / "overlay/usr/local/bin/rg35xxh-bluetooth"
CHIP, DONGLE = "68:8F:C9:0A:1B:BF", "90:91:64:00:3F:82"
WHERE = {"serial": "soc/5000400.serial/serial0/serial0-0", "usb": "soc/5200000.usb/usb3/3-1/3-1:1.0"}


def sysfs(tmp_path, **adapters):
    """sysfs(tmp, hci0="usb", hci1="serial") -> the pretend /sys/class/bluetooth"""
    folder = tmp_path / "bluetooth"
    folder.mkdir(exist_ok=True)
    for name, kind in adapters.items():
        device = tmp_path / "devices" / WHERE[kind]
        (device / "bluetooth" / name).mkdir(parents=True, exist_ok=True)
        (device / "bluetooth" / name / "device").symlink_to(device)
        (folder / name).symlink_to(device / "bluetooth" / name)
    return folder


@pytest.mark.parametrize("there, want", [
    ({"hci0": "serial"}, [("hci0", "built-in")]),
    ({"hci0": "usb", "hci1": "serial"}, [("hci1", "built-in"), ("hci0", "usb")]),
    ({"hci0": "usb", "hci1": "serial", "hci2": "usb", "hci10": "usb"},
     [("hci1", "built-in"), ("hci0", "usb"), ("hci2", "usb"), ("hci10", "usb")]),
    ({"hci0": "usb"}, [("hci0", "usb")]),
    ({}, []),
])
def test_tells_them_apart_whatever_the_number(tmp_path, monkeypatch, there, want):
    monkeypatch.setattr(hb, "SYSFS", str(sysfs(tmp_path, **there)))
    assert list(hb.adapters().items()) == want


SECOND = "8C:88:4B:05:F6:B2"
THREE = {"hci1": "built-in", "hci0": "usb", "hci2": "usb"}


def bluez(**adapters):
    return lambda: {f"/org/bluez/{h}": {"org.bluez.Adapter1": {"Address": a, "Alias": n, "Name": "rg35xxh"}}
                    for h, (a, n) in adapters.items()}


def test_picks_the_wanted_one_else_the_built_in_one(monkeypatch):
    monkeypatch.setattr(hb, "objects", bluez(hci0=(DONGLE, "x"), hci1=(CHIP, "x"), hci2=(SECOND, "x")))
    assert hb.pick(SECOND, THREE) == ("usb", "hci2") and hb.pick(DONGLE, THREE) == ("usb", "hci0")
    assert hb.pick("usb", THREE) == ("usb", "hci0") and hb.pick("built-in", THREE) == ("built-in", "hci1")
    assert hb.pick("nonsense", THREE) == hb.pick(None, THREE) == ("built-in", "hci1")
    assert hb.pick("11:22:33:44:55:66", THREE) == ("built-in", "hci1")       # not plugged in
    assert hb.pick(SECOND, {"hci0": "usb"}) == ("usb", "hci0")
    assert hb.pick("usb", {}) == (None, None)
    monkeypatch.setattr(hb, "objects", dict)                                  # BlueZ doesn't answer
    assert hb.pick(SECOND, THREE) == ("built-in", "hci1")


def test_the_list_has_the_numbers_of_the_bluetooth_names(monkeypatch):
    monkeypatch.setattr(hb, "objects", bluez(hci0=(DONGLE, "RG35XX H (USB 2)"), hci1=(CHIP, "Mine"), hci2=(SECOND, "RG35XX H (USB)")))
    assert hb.describe(THREE) == [("built-in", "hci1", "Built-in"), (DONGLE, "hci0", "USB dongle 2"), (SECOND, "hci2", "USB dongle")]
    monkeypatch.setattr(hb, "objects", bluez(hci0=(DONGLE, "Couch"), hci2=(SECOND, "rg35xxh")))
    assert [x[2] for x in hb.describe(THREE)] == ["Built-in", "Couch", "USB dongle"]
    monkeypatch.setattr(hb, "objects", dict)
    assert hb.describe({"hci0": "usb"}) == []
    monkeypatch.setattr(hb, "objects", bluez(hci0=(SECOND, "Desk"), hci2=("", "Couch")))
    assert hb.describe(THREE) == [("built-in", "hci1", "Built-in"), (SECOND, "hci0", "Desk")]


def test_the_choice_reaches_the_service(tmp_path, monkeypatch):
    monkeypatch.setattr(hb, "RUN_USER", str(tmp_path))
    assert hb.saved_choice() == "built-in"
    for uid in ("1000", "1001"):
        (tmp_path / uid).mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "1000"))
    for choice in (DONGLE, "usb"):
        hb.save_choice(choice)
        assert hb.saved_choice() == choice
    (tmp_path / "1000" / hb.CHOICE).write_text("--power off\n")
    assert hb.saved_choice() == "built-in"
    hb.save_choice(DONGLE)
    (tmp_path / "1001" / hb.CHOICE).write_text("built-in\n")
    os.utime(tmp_path / "1000" / hb.CHOICE, (1, 1))
    assert hb.saved_choice() == "built-in"                  # the newest one counts


def test_a_planted_link_or_pipe_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setattr(hb, "RUN_USER", str(tmp_path))
    for uid in ("1000", "1001"):
        (tmp_path / uid).mkdir()
    (tmp_path / "usb").write_text("usb\n")
    (tmp_path / "1000" / hb.CHOICE).symlink_to(tmp_path / "usb")
    os.mkfifo(tmp_path / "1001" / hb.CHOICE)
    assert hb.saved_choice() == "built-in"


# --------------------------------------------------------------------- rg35xxh-bluetooth
BUSCTL = r'''#!/usr/bin/python3
"""busctl with the adapters in $STATE (json): {"hci0": {"Address": ..., "Alias": ..., "Powered": true}}"""
import json, os, sys
path, args = os.environ["STATE"], [a for a in sys.argv[1:] if not a.startswith("--")]
state = json.load(open(path))
devices = {f"/org/bluez/{h}/{d}": v for h, a in state.items() for d, v in a.get("Devices", {}).items()}
if args[0] == "tree":
    print("\n".join(["/", "/org/bluez", *("/org/bluez/" + h for h in state), *devices, *(d + "/sep1" for d in devices)]))
    sys.exit()
if len(args) > 2 and args[2] in devices:
    if args[0] == "get-property":
        if args[4] == "Adapter":
            print('o "%s"' % args[2].rsplit("/", 1)[0])
            sys.exit()
        v = devices[args[2]].get(args[4], False)
        print("b " + str(v).lower() if isinstance(v, bool) else 's "%s"' % v)
    else:
        devices[args[2]][args[4]] = args[6] == "true"
        json.dump(state, open(path, "w"))
    sys.exit()
if args[0] == "call":
    print(json.dumps({"data": [state]}, separators=(",", ":")) if "raw" in state else json.dumps(
        {"data": [{"/org/bluez/" + h: {"org.bluez.Adapter1": {
            "Powered": {"type": "b", "data": a["Powered"]}}, "org.bluez.Device1": {
            "Connected": {"type": "b", "data": a.get("Connected", False)}}} for h, a in state.items()}]},
        separators=(",", ":")))
    sys.exit()
hci = args[2].split("/")[3]
if hci not in state:
    sys.exit(1)
if args[0] == "get-property":
    v = state[hci].get(args[4])
    print("b " + str(v).lower() if isinstance(v, bool) else 's "%s"' % v)
else:
    if args[4] == "Powered" and state[hci].get("Busy"):
        sys.exit(1)
    state[hci][args[4]] = args[6] == "true" if args[5] == "b" else args[6]
    json.dump(state, open(path, "w"))
'''


class Desktop:
    def __init__(self, tmp_path, state, **there):
        self.tmp, self.tools = tmp_path, tmp_path / "bin"
        self.tools.mkdir()
        self.state, self.events = tmp_path / "state.json", tmp_path / "events"
        self.saved = tmp_path / ".local/state/rg35xxh-bluetooth-power"
        self.saved.parent.mkdir(parents=True)
        self.state.write_text(json.dumps(state))
        self.events.write_text("")
        (tmp_path / "age").write_text("100")
        for name, body in {"busctl": BUSCTL, "hostname": "#!/bin/sh\necho rg35xxh\n",
                           "handtop-profile": "#!/bin/sh\necho 'Anbernic RG40XX V'\n",
                           "gdbus": f"#!/bin/sh\nexec tail -n +1 -f {self.events}\n",
                           "systemctl": f"#!/bin/sh\necho \"$*\" >> {tmp_path}/systemctl\n",
                           "ps": f"#!/bin/sh\ncat {tmp_path}/age\n",          # seconds bluetoothd has been up
                           "pidof": "#!/bin/sh\nexit 1\n", "pgrep": "#!/bin/sh\nexit 1\n"}.items():
            (self.tools / name).write_text(body)
            (self.tools / name).chmod(0o755)
        self.env = os.environ | {"PATH": f"{self.tools}:/usr/bin:/bin", "HOME": str(tmp_path),
                                 "XDG_STATE_HOME": str(tmp_path / "s"), "XDG_RUNTIME_DIR": str(tmp_path),
                                 "HANDTOP_BLUETOOTH_SYSFS": str(sysfs(tmp_path, **there)), "STATE": str(self.state),
                                 "HANDTOP_BLUETOOTH_MODE": str(tmp_path / "controller"),
                                 "HANDTOP_BLUETOOTH_ALIASES": str(tmp_path / "aliases")}

    def icon(self):
        out = subprocess.run(["sh", str(SCRIPT)], env=self.env, capture_output=True, text=True).stdout
        return Path(out.strip()).stem

    def __enter__(self):
        self.watch = subprocess.Popen(["sh", str(SCRIPT), "--watch"], env=self.env, start_new_session=True)
        return self

    def __exit__(self, *_):
        os.killpg(self.watch.pid, signal.SIGKILL)
        self.watch.wait()

    def event(self, line):
        with open(self.events, "a") as f:
            f.write(line + "\n")

    def now(self):
        for _ in range(20):                 # may be half-written
            try:
                return json.loads(self.state.read_text())
            except ValueError:
                time.sleep(0.02)

    def until(self, check, seconds=6):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not check(self):
            time.sleep(0.05)
        assert check(self), (self.now(), self.saved.exists() and self.saved.read_text())


def adapter(address, alias="rg35xxh", powered=True, **more):
    return {"Address": address, "Alias": alias, "Powered": powered, **more}


ADDED = ("/: org.freedesktop.DBus.ObjectManager.InterfacesAdded (objectpath '/org/bluez/%s', "
         "{'org.bluez.Adapter1': {'Powered': <false>}})")
POWERED = "/org/bluez/%s: org.freedesktop.DBus.Properties.PropertiesChanged ('org.bluez.Adapter1', {'Powered': <%s>}, @as [])"


@pytest.mark.parametrize("chip, dongle, icon", [
    ((True, False), (True, True), "blueman-active"),          # connected through the USB adapter
    ((True, False), (False, False), "blueman-tray"),
    ((False, False), (True, False), "blueman-tray"),
    ((False, False), (False, False), "blueman-disabled"),
])
def test_the_icon_covers_both(tmp_path, chip, dongle, icon):
    d = Desktop(tmp_path, {"hci0": adapter(DONGLE, powered=dongle[0], Connected=dongle[1]),
                           "hci1": adapter(CHIP, powered=chip[0], Connected=chip[1])}, hci0="usb", hci1="serial")
    assert d.icon() == icon


def test_names_them_after_the_handheld_but_keeps_yours(tmp_path):
    with Desktop(tmp_path, {"hci0": adapter(DONGLE), "hci1": adapter(CHIP, "rg35xxh #2")},
                 hci0="usb", hci1="serial") as d:
        d.until(lambda d: [a["Alias"] for a in d.now().values()] == ["RG40XX V (USB)", "RG40XX V"])
    (tmp_path / "b").mkdir()
    with Desktop(tmp_path / "b", {"hci0": adapter(CHIP, "Couch"), "hci1": adapter(DONGLE, "rg35xxh #2")},
                 hci0="serial", hci1="usb") as d:
        d.until(lambda d: [a["Alias"] for a in d.now().values()] == ["Couch", "RG40XX V (USB)"])


@pytest.mark.parametrize("left", ["Pro Controller", "Handtop (Xbox)"])
def test_a_controllers_name_left_behind_goes(tmp_path, left):
    """The dongle was pulled out during a controller mode, which then couldn't give the name back."""
    with Desktop(tmp_path, {"hci0": adapter(DONGLE, left), "hci1": adapter(CHIP, left)}, hci0="usb", hci1="serial") as d:
        d.until(lambda d: [a["Alias"] for a in d.now().values()] == ["RG40XX V (USB)", "RG40XX V"])


def test_several_dongles_get_numbers(tmp_path):
    state = {"hci0": adapter(DONGLE), "hci1": adapter(CHIP), "hci2": adapter(SECOND, "RG40XX V (USB)"), "hci3": adapter("11:22:33:44:55:66")}
    with Desktop(tmp_path, state, hci0="usb", hci1="serial", hci2="usb", hci3="usb") as d:
        d.until(lambda d: [a["Alias"] for a in d.now().values()]
                == ["RG40XX V (USB 2)", "RG40XX V", "RG40XX V (USB)", "RG40XX V (USB 3)"])
    # two that both were the only one until now
    (tmp_path / "b").mkdir()
    state = {"hci0": adapter(DONGLE, "RG40XX V (USB)"), "hci1": adapter(CHIP, "Couch"), "hci2": adapter(SECOND, "RG40XX V (USB)")}
    with Desktop(tmp_path / "b", state, hci0="usb", hci1="serial", hci2="usb") as d:
        d.until(lambda d: sorted(a["Alias"] for a in d.now().values()) == ["Couch", "RG40XX V (USB 2)", "RG40XX V (USB)"])


def test_turning_one_off_is_remembered_for_that_one(tmp_path):
    with Desktop(tmp_path, {"hci0": adapter(CHIP), "hci1": adapter(DONGLE)}, hci0="serial", hci1="usb") as d:
        d.until(lambda d: d.now()["hci1"]["Alias"] == "RG40XX V (USB)")
        d.state.write_text(json.dumps(d.now() | {"hci0": adapter(CHIP, "RG40XX V", False)}))
        d.event(POWERED % ("hci0", "false"))
        d.until(lambda d: d.saved.exists() and d.saved.read_text() == CHIP + "\n")
    # next log-in: bluetoothd has switched both on, and numbered them the other way round
    d.state.write_text(json.dumps({"hci0": adapter(DONGLE), "hci1": adapter(CHIP)}))
    with d:
        d.until(lambda d: [a["Powered"] for a in d.now().values()] == [True, False])


def test_a_connected_device_is_no_adapter(tmp_path, monkeypatch):
    d = Desktop(tmp_path, {"hci0": adapter(CHIP)}, hci0="serial")
    (tmp_path / "bluetooth" / "hci0:256").symlink_to(tmp_path / "devices")
    monkeypatch.setattr(hb, "SYSFS", str(tmp_path / "bluetooth"))
    assert hb.adapters() == {"hci0": "built-in"}
    with d:
        d.until(lambda d: d.now()["hci0"]["Alias"] == "RG40XX V", 3)      # it would wait 10 s


def test_off_from_before_usb_adapters_still_counts(tmp_path):
    d = Desktop(tmp_path, {"hci0": adapter(CHIP)}, hci0="serial")
    d.saved.write_text("off\n")
    with d:
        d.until(lambda d: not d.now()["hci0"]["Powered"])


def test_an_adapter_plugged_in_later(tmp_path):
    d = Desktop(tmp_path, {"hci0": adapter(CHIP, "RG40XX V", False)}, hci0="serial")
    d.saved.write_text(CHIP + "\n")
    d.saved.with_name("x").touch()
    d.state.write_text(json.dumps({"hci0": adapter(CHIP, "RG40XX V", True)}))
    with d:
        d.until(lambda d: not d.now()["hci0"]["Powered"])
        sysfs(tmp_path, hci1="usb")
        d.state.write_text(json.dumps(d.now() | {"hci1": adapter(DONGLE, "rg35xxh #2")}))
        d.event(ADDED % "hci1")
        d.event(POWERED % ("hci1", "true"))
        d.until(lambda d: d.now()["hci1"]["Alias"] == "RG40XX V (USB)")
        time.sleep(0.5)
        assert [a["Powered"] for a in d.now().values()] == [False, True]       # only the one you switched off
        assert d.saved.read_text() == CHIP + "\n"


def test_hands_off_during_a_controller_mode(tmp_path):
    (tmp_path / "rg35xxh-bt-mode").touch()
    d = Desktop(tmp_path, {"hci0": adapter(CHIP)}, hci0="serial")
    d.saved.write_text(CHIP + "\n")
    with d:
        d.event(ADDED % "hci0")
        d.event(POWERED % ("hci0", "false"))
        time.sleep(1.5)
        assert d.now()["hci0"] == adapter(CHIP) and d.saved.read_text() == CHIP + "\n"


# Headphones that connect by themselves get no sound while they aren't trusted (nobody is asked).
BUDS, PC = "dev_C4_14_11_6A_58_63", "dev_AA_BB_CC_DD_EE_FF"
PAIRED = "/org/bluez/hci0/%s: org.freedesktop.DBus.Properties.PropertiesChanged ('org.bluez.Device1', {%s}, @as [])"


def trusted(d):
    return {name for name, v in d.now()["hci0"]["Devices"].items() if v["Trusted"]}


@pytest.mark.parametrize("change", ["'Paired': <true>", "'Connected': <true>, 'Paired': <true>", "'Paired': <true>, 'Bonded': <true>"])
def test_a_device_you_pair_is_trusted(tmp_path, change):
    devices = {BUDS: {"Paired": True, "Trusted": False, "Icon": "audio-headphones"}, PC: {"Paired": False, "Trusted": False}}
    d = Desktop(tmp_path, {"hci0": adapter(CHIP, "Mine", Devices=devices)}, hci0="serial")
    (d.tools / "pgrep").write_text("#!/bin/sh\nexit 0\n")
    d.saved.parent.mkdir(parents=True, exist_ok=True)
    d.saved.with_name("rg35xxh-bluetooth-trusted").touch()      # the earlier ones had their turn
    with d:
        time.sleep(0.5)
        assert trusted(d) == set()                      # only what is paired from now on
        d.event(PAIRED % (BUDS, change))
        d.until(lambda d: trusted(d) == {BUDS})


def test_headphones_paired_earlier_are_trusted_once(tmp_path):
    """Updated cards: nobody trusted them when they were paired. Not a PC, nor one you blocked."""
    devices = {BUDS: {"Paired": True, "Trusted": False, "Icon": "audio-headphones"},
               PC: {"Paired": True, "Trusted": False, "Icon": "computer"},
               "dev_11_22_33_44_55_66": {"Paired": True, "Trusted": False, "Blocked": True, "Icon": "audio-headset"}}
    d = Desktop(tmp_path, {"hci0": adapter(CHIP, "Mine", Devices=devices)}, hci0="serial")
    with d:
        d.until(lambda d: trusted(d) == {BUDS} and d.saved.with_name("rg35xxh-bluetooth-trusted").exists())
    d.state.write_text(json.dumps({"hci0": adapter(CHIP, "Mine", Devices=devices)}))    # you took it back
    with d:
        time.sleep(1)
        assert trusted(d) == set()


def test_a_pc_that_pairs_in_a_controller_mode_is_not_trusted_here(tmp_path):
    (tmp_path / "rg35xxh-bt-mode").touch()
    devices = {PC: {"Paired": True, "Trusted": False}}
    with Desktop(tmp_path, {"hci0": adapter(CHIP, "Mine", Devices=devices)}, hci0="serial") as d:
        d.event(PAIRED % (PC, "'Paired': <true>"))
        time.sleep(1.2)
        assert trusted(d) == set() and not d.saved.with_name("rg35xxh-bluetooth-trusted").exists()


def test_headphone_buttons_on_every_adapter(tmp_path):
    """Those there at log-in (udev's own start missed them), one plugged in later, one in a controller mode."""
    asked = lambda: (tmp_path / "systemctl").read_text().split() if (tmp_path / "systemctl").exists() else []
    d = Desktop(tmp_path, {"hci0": adapter(DONGLE, "Mine"), "hci1": adapter(CHIP, "Mine")}, hci0="usb", hci1="serial")
    with d:
        d.until(lambda d: {f"handtop-mpris-proxy@{h}.service" for h in ("hci0", "hci1")} <= set(asked()))
        (tmp_path / "rg35xxh-bt-mode").touch()
        sysfs(tmp_path, hci2="usb")
        d.event(ADDED % "hci2")
        d.until(lambda d: "handtop-mpris-proxy@hci2.service" in asked())


def test_closing_bluetooth_manager(tmp_path):
    """Only blueman's window and applet, by their exact command lines, and it waits until they are gone."""
    d = Desktop(tmp_path, {})
    (tmp_path / "bin/pkill").write_text(f"#!/bin/sh\necho \"$*\" >> {tmp_path}/killed\n")
    (tmp_path / "bin/pkill").chmod(0o755)
    (tmp_path / "bin/pgrep").write_text(f"#!/bin/sh\necho x >> {tmp_path}/looks; [ $(wc -l < {tmp_path}/looks) -lt 4 ]\n")
    assert subprocess.run(["sh", str(SCRIPT), "--close"], env=d.env).returncode == 0
    assert (tmp_path / "killed").read_text() == ("-x -f /usr/bin/python3 /usr/bin/blueman-manager\n"
                                                 "-x -f /usr/bin/python3 /usr/bin/blueman-applet\n")
    assert (tmp_path / "looks").read_text() == "x\n" * 4


def test_a_bluetooth_restart_is_not_your_choice(tmp_path):
    """A controller mode ends: bluetoothd goes, comes back, and its adapter is off for a moment. That was
    noted as switched off by you, and then it was switched off."""
    d = Desktop(tmp_path, {"hci0": adapter(CHIP, "Mine"), "hci1": adapter(DONGLE, "Mine")}, hci0="serial", hci1="usb")
    with d:
        time.sleep(0.7)
        (tmp_path / "age").write_text("0")
        d.state.write_text(json.dumps({"hci0": adapter(CHIP, "Mine", False)}))
        d.event(POWERED % ("hci0", "false"))
        d.event(ADDED % "hci0")
        time.sleep(1.5)
        d.state.write_text(json.dumps({"hci0": adapter(CHIP, "Mine", True)}))
        d.event(POWERED % ("hci0", "true"))
        time.sleep(6)
        assert d.now()["hci0"]["Powered"] and not (d.saved.exists() and d.saved.read_text())


def test_one_coming_up_does_not_mark_the_other(tmp_path):
    """After a sleep: the dongle is on, the built-in one isn't yet."""
    d = Desktop(tmp_path, {"hci0": adapter(CHIP, "Mine", False), "hci1": adapter(DONGLE, "Mine")}, hci0="serial", hci1="usb")
    with d:
        d.event(POWERED % ("hci1", "true"))
        time.sleep(1)
        assert not (d.saved.exists() and d.saved.read_text())


def test_only_a_real_pairing_of_approved_audio_grants_trust(tmp_path):
    devices = {BUDS: {"Paired": True, "Trusted": False, "Icon": "audio-headphones"},
               PC: {"Paired": True, "Trusted": False, "Icon": "computer"}}
    d = Desktop(tmp_path, {"hci0": adapter(CHIP, "Mine", Devices=devices)}, hci0="serial")
    d.saved.with_name("rg35xxh-bluetooth-trusted").touch()
    with d:
        d.event(PAIRED % (BUDS, "'Paired': <true>"))       # no manager
        time.sleep(1.3)
        (d.tools / "pgrep").write_text("#!/bin/sh\nexit 0\n")
        d.event(PAIRED % (BUDS, """'Alias': <"test 'Paired': <true>">"""))
        d.event(PAIRED % (PC, "'Paired': <true>"))
        time.sleep(1.5)
        assert trusted(d) == set()
        devices[BUDS]["Paired"] = False
        d.state.write_text(json.dumps({"hci0": adapter(CHIP, "Mine", Devices=devices)}))
        d.event(PAIRED % (BUDS, "'Paired': <true>"))
        time.sleep(1.5)
        assert trusted(d) == set()


@pytest.mark.parametrize("busy", [True, False])
def test_queued_power_on_does_not_forget_off(tmp_path, busy):
    d = Desktop(tmp_path, {"hci0": adapter(CHIP, "Mine", Busy=busy)}, hci0="serial")
    d.saved.write_text(CHIP + "\n")
    (tmp_path / "age").write_text("6")
    with d:
        if not busy:
            d.until(lambda d: not d.now()["hci0"]["Powered"])
        d.event(POWERED % ("hci0", "true"))
        if not busy:
            d.event(POWERED % ("hci0", "false"))
        time.sleep(1.5)
        assert d.saved.read_text() == CHIP + "\n"


@pytest.mark.parametrize("handover", ["replace", "mode"])
def test_owner_changes_while_waiting_for_power(tmp_path, handover):
    d = Desktop(tmp_path, {"hci0": adapter(DONGLE, "Mine", False)}, hci0="usb")
    d.saved.write_text(DONGLE + "\n")
    with d:
        time.sleep(0.6)
        if handover == "mode":
            (tmp_path / "controller").touch()
        address = DONGLE if handover == "mode" else SECOND
        d.state.write_text(json.dumps({"hci0": adapter(address, "Mine")}))
        time.sleep(1.5)
        assert d.now()["hci0"]["Powered"]


def test_after_mode_restores_name_and_off(tmp_path):
    d = Desktop(tmp_path, {"hci0": adapter(DONGLE, "Pro Controller")}, hci0="usb")
    d.saved.write_text(DONGLE + "\n")
    (tmp_path / "aliases").mkdir()
    (tmp_path / "aliases" / DONGLE.replace(":", "")).write_text("Pro Controller\nCouch")
    (tmp_path / "controller").touch()
    with d:
        time.sleep(1)
        assert d.now()["hci0"] == adapter(DONGLE, "Pro Controller")
        (tmp_path / "controller").unlink()
        d.until(lambda d: d.now()["hci0"] == adapter(DONGLE, "Couch", False))


def test_turning_one_back_on_keeps_the_other_legacy_off_choice(tmp_path):
    d = Desktop(tmp_path, {"hci0": adapter(CHIP, "Mine"), "hci1": adapter(DONGLE, "Desk")},
                hci0="serial", hci1="usb")
    d.saved.write_text("off\n")
    with d:
        d.until(lambda d: not any(a["Powered"] for a in d.now().values()))
        d.state.write_text(json.dumps(d.now() | {"hci0": adapter(CHIP, "Mine")}))
        d.event(POWERED % ("hci0", "true"))
        d.until(lambda d: d.saved.read_text() == DONGLE + "\n")


def test_only_fall_back_when_the_wanted_dongle_is_absent(monkeypatch):
    monkeypatch.setattr(hb, "adapters", lambda: THREE)
    monkeypatch.setattr(hb, "instance", lambda _: 42)
    monkeypatch.setattr(hb, "saved_choice", lambda: SECOND)
    monkeypatch.setattr(hb, "objects", bluez(hci0=(DONGLE, "A"), hci1=(CHIP, "B")))
    assert hb.controller_adapter()[1] is None           # hci2 has no address yet
    monkeypatch.setattr(hb, "objects", bluez(hci0=(DONGLE, "A"), hci1=(CHIP, "B"), hci2=(SECOND, "C")))
    assert hb.controller_adapter()[1:3] == ("hci2", SECOND)
    monkeypatch.setattr(hb, "adapters", lambda: {"hci1": "built-in"})
    assert hb.controller_adapter()[1:3] == ("hci1", CHIP)
