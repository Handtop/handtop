"""handtop-bluetooth-wake: headphones connected before a sleep are connected again after it."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import types

import pytest

TOP = Path(__file__).resolve().parents[1]
CHIP, DONGLE = "68:8F:C9:0A:1B:BF", "8C:88:4B:05:F6:B2"
BUDS, KEYS, PHONE = "C4:14:11:6A:58:63", "11:11:11:11:11:11", "40:C7:11:74:00:D9"


def bluez(adapters, *devices):
    """adapters: {"hci0": (address, powered)}; devices: (hci, address, icon, connected)"""
    out = {f"/org/bluez/{h}": {"org.bluez.Adapter1": {"Address": a, "Powered": on}} for h, (a, on) in adapters.items()}
    for h, address, icon, connected in devices:
        out[f"/org/bluez/{h}/dev_{address.replace(':', '_')}"] = {"org.bluez.Device1": {
            "Address": address, "Icon": icon, "Connected": connected, "Paired": True, "Adapter": f"/org/bluez/{h}"}}
    return out


@pytest.fixture
def mod(tmp_path, monkeypatch):
    loader = importlib.machinery.SourceFileLoader("bt_wake", str(TOP / "overlay/usr/local/sbin/handtop-bluetooth-wake"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("bt_wake", loader))
    loader.exec_module(mod)
    mod.SAVED, mod.CONTROLLER = str(tmp_path / "saved"), str(tmp_path / "controller")
    sockets = tmp_path / "unix"
    sockets.write_text("0000: 00000002 00000000 00010000 0005 01 323 " + mod.CONTROLLER + "\n")
    mod.UNIX_SOCKETS = str(sockets)
    clock = [0.0]
    monkeypatch.setattr(mod, "time", types.SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s)))
    mod.clock, mod.calls, mod.answers = clock, [], []

    def run(cmd, **_):
        mod.calls.append(cmd[4])
        return types.SimpleNamespace(returncode=mod.answers.pop(0) if mod.answers else 0, stderr="Page Timeout")
    monkeypatch.setattr(mod.subprocess, "run", run)
    return mod


def state(mod, monkeypatch, *steps):
    """What BlueZ says at (seconds, objects)."""
    monkeypatch.setattr(mod.handtop_bluetooth, "objects",
                        lambda: [o for at, o in steps if at <= mod.clock[0]][-1])


BEFORE = bluez({"hci0": (DONGLE, True), "hci1": (CHIP, True)}, ("hci1", BUDS, "audio-headphones", True),
               ("hci0", BUDS, "audio-headphones", False), ("hci1", KEYS, "input-keyboard", True), ("hci0", PHONE, "phone", True))


def test_only_headphones_and_with_their_adapter(mod, monkeypatch):
    state(mod, monkeypatch, (0, BEFORE))
    mod.save()
    assert json.loads(Path(mod.SAVED).read_text()) == [[CHIP, BUDS]]


def test_waits_for_the_adapter_whatever_its_new_number(mod, monkeypatch):
    state(mod, monkeypatch, (0, BEFORE))
    mod.save()
    off = ("hci0", BUDS, "audio-headphones", False), ("hci1", BUDS, "audio-headphones", False)
    state(mod, monkeypatch, (0, {}), (1, bluez({"hci1": (DONGLE, True)}, off[1])),
          (2, bluez({"hci1": (DONGLE, True), "hci0": (CHIP, False)}, *off)),
          (3, bluez({"hci1": (DONGLE, True), "hci0": (CHIP, True)}, *off)))
    mod.wake()
    assert mod.calls == ["/org/bluez/hci0/dev_C4_14_11_6A_58_63"] and mod.clock[0] >= 3
    mod.wake()                                             # noted once, used once
    assert len(mod.calls) == 1


def test_two_tries_then_it_gives_up(mod, monkeypatch):
    state(mod, monkeypatch, (0, BEFORE))
    mod.save()
    state(mod, monkeypatch, (0, bluez({"hci1": (CHIP, True)}, ("hci1", BUDS, "audio-headphones", False))))
    mod.answers[:] = [1, 1, 1]
    mod.wake()
    assert len(mod.calls) == 2


@pytest.mark.parametrize("after", [
    bluez({"hci0": (DONGLE, True), "hci1": (CHIP, True)}, ("hci0", BUDS, "audio-headphones", True), ("hci1", BUDS, "audio-headphones", False)),
    bluez({"hci0": (DONGLE, True)}, ("hci0", BUDS, "audio-headphones", False)),         # their adapter is gone
    {},
])
def test_nothing_to_do(mod, monkeypatch, after):
    state(mod, monkeypatch, (0, BEFORE))
    mod.save()
    state(mod, monkeypatch, (0, after))
    mod.wake()
    assert mod.calls == [] and mod.clock[0] < 25


def test_not_during_a_controller_mode(mod, monkeypatch):
    state(mod, monkeypatch, (0, BEFORE))
    mod.save()
    Path(mod.CONTROLLER).touch()
    mod.wake()
    assert mod.calls == []


@pytest.mark.parametrize("change", [{"Paired": False}, {"Blocked": True}, {"Icon": "phone"}])
def test_rechecks_before_retry(mod, monkeypatch, change):
    state(mod, monkeypatch, (0, BEFORE))
    mod.save()
    ready = bluez({"hci1": (CHIP, True)}, ("hci1", BUDS, "audio-headphones", False))
    changed = json.loads(json.dumps(ready))
    list(changed.values())[-1][mod.DEVICE].update(change)
    state(mod, monkeypatch, (0, ready), (2, changed))
    mod.answers[:] = [1]
    mod.wake()
    assert len(mod.calls) == 1


@pytest.mark.parametrize("stop", ["controller", "sleep", "cancel"])
def test_superseded_wake(mod, monkeypatch, stop):
    state(mod, monkeypatch, (0, BEFORE))
    mod.save()
    ready = bluez({"hci1": (CHIP, True)}, ("hci1", BUDS, "audio-headphones", False))

    def objects():
        if stop == "controller":
            Path(mod.CONTROLLER).touch()
        return ready

    def connect(cmd, **_):
        mod.calls.append(cmd)
        if stop == "sleep":
            state(mod, monkeypatch, (0, BEFORE))
            mod.save()
            state(mod, monkeypatch, (0, ready))
        return types.SimpleNamespace(returncode=1, stderr="Operation canceled" if stop == "cancel" else "Timeout")

    monkeypatch.setattr(mod.handtop_bluetooth, "objects", objects)
    monkeypatch.setattr(mod.subprocess, "run", connect)
    mod.wake()
    assert len(mod.calls) == (0 if stop == "controller" else 1)
    if stop == "sleep":
        assert json.loads(Path(mod.SAVED).read_text()) == [[CHIP, BUDS]]


def test_stale_socket_after_a_crash(mod, monkeypatch, tmp_path):
    state(mod, monkeypatch, (0, BEFORE))
    mod.save()
    state(mod, monkeypatch, (0, bluez({"hci1": (CHIP, True)}, ("hci1", BUDS, "audio-headphones", False))))
    Path(mod.CONTROLLER).touch()
    sockets = tmp_path / "unix"
    sockets.write_text("Num RefCount Protocol Flags Type St Inode Path\n")
    monkeypatch.setattr(mod, "UNIX_SOCKETS", str(sockets), raising=False)
    mod.wake()
    assert len(mod.calls) == 1
