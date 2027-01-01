import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from types import SimpleNamespace

import pytest

from handtop_sound import displays, state

real_ask = displays.ask


def edid(name=b"TFG24F24P", audio=True, serial=1, extension=True):
    data = bytearray(128)
    data[:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    data[8:10] = (8 << 10 | 19 << 5 | 3).to_bytes(2, "big")               # HSC
    data[10:16] = b"\x34\x12" + serial.to_bytes(4, "little")
    data[72:90] = b"\0\0\0\xfc\0" + (name + b"\n").ljust(13)[:13]
    if extension:
        cta = bytearray(128)
        cta[:4] = bytes([2, 3, 4, 0x40 if audio else 0])
        data += cta
    return bytes(data)


def test_edid():
    assert displays.parse_edid(edid()) == ("HSC-1234-00000001", "TFG24F24P", True)
    assert displays.parse_edid(edid(audio=False))[2] is False
    assert displays.parse_edid(edid(extension=False))[2] is False
    assert displays.parse_edid(b"") is None and displays.parse_edid(bytes(256)) is None


def test_connected_reads_the_connector(monkeypatch, tmp_path):
    port = tmp_path / "card1-HDMI-A-1"
    port.mkdir()
    monkeypatch.setattr(displays, "CONNECTORS", str(tmp_path / "card*-HDMI*"))
    assert displays.connected() is None                                  # no status file
    (port / "status").write_text("disconnected\n")
    (port / "edid").write_bytes(b"")
    assert displays.connected() is None
    (port / "status").write_text("connected\n")
    assert displays.connected() is None                                  # not identified yet
    (port / "edid").write_bytes(edid(name=b""))
    assert displays.connected() == ("HSC-1234-00000001", "Display", True)


@pytest.fixture
def box(monkeypatch, tmp_path):
    b = SimpleNamespace(display=("K", "TV", True), done=[], asked=[], answer=False)
    monkeypatch.setattr(displays, "CONFIG", str(tmp_path / "conf"))
    monkeypatch.setattr(displays, "CHOICES", str(tmp_path / "conf/sound.json"))
    monkeypatch.setattr(displays, "PICKER", str(tmp_path / "picker"))
    monkeypatch.setattr(displays, "connected", lambda: b.display)
    b.card_on = False
    monkeypatch.setattr(displays, "turn_on", lambda **kw: (kw.get("if_off") and b.card_on) or b.done.append("on"))
    monkeypatch.setattr(displays, "turn_off", lambda key=None: b.done.append("off"))
    monkeypatch.setattr(displays, "ask", lambda name: (b.asked.append(name), b.answer)[1])
    b.connect = lambda: displays.on_connected(sleep=lambda s: None)
    return b


@pytest.mark.parametrize("answer,result", [(True, "on"), (False, "off")])
def test_a_display_is_asked_about_once(box, answer, result):
    box.answer = answer
    box.connect()
    box.connect()
    assert box.asked == ["TV"] and box.done == [result, result]


def test_each_display_has_its_own_answer(box):
    displays.remember("K", True)
    box.display = ("OTHER", "Monitor", True)
    box.connect()
    assert box.asked == ["Monitor"] and displays.choices() == {"K": True, "OTHER": False}


def test_display_without_sound_is_never_asked_about(box):
    box.display = ("K", "Projector", False)
    box.connect()
    box.display = None
    box.connect()
    assert box.asked == [] and box.done == ["off", "off"]


def test_no_question_if_the_display_left_meanwhile(box):
    def leaves(_s):
        box.display = None
    displays.on_connected(sleep=leaves)
    assert box.asked == [] and box.done == []


def test_a_choice_made_in_the_app_beats_the_question(box, monkeypatch):
    monkeypatch.setattr(displays, "ask", lambda name: displays.remember("K", True))     # not clicked: None
    box.connect()
    assert box.done == [] and displays.choices() == {"K": True}


def test_the_question_waits_for_the_picker(box, tmp_path):
    (tmp_path / "picker").touch()
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 5:
            (tmp_path / "picker").unlink()
    displays.on_connected(sleep=sleep)
    assert waits == [3] + [0.5] * 4 + [3] and box.asked == ["TV"]


def test_a_picker_left_open_ends_the_wait(box, tmp_path):
    (tmp_path / "picker").touch()
    box.connect()
    assert box.asked == [] and box.done == []


def test_gone_switches_off_only_without_a_display(box):
    displays.on_gone()
    box.display = None
    displays.on_gone()
    assert box.done == ["off"]


@pytest.mark.parametrize("text", ["", "[]", "null", '{"displays": []}', '{"displays": {"K": "yes"}}', "{"])
def test_broken_choices_are_no_choices_and_get_replaced(box, tmp_path, text):
    (tmp_path / "conf").mkdir()
    (tmp_path / "conf/sound.json").write_text(text)
    assert displays.choices() == {}
    displays.remember("K", True)
    assert json.loads((tmp_path / "conf/sound.json").read_text()) == {"displays": {"K": True}}
    assert [p.name for p in (tmp_path / "conf").iterdir()] == ["sound.json"]


def card(profile, sink=False):
    objects = [{"id": 53, "type": "PipeWire:Interface:Device", "info": {
        "props": {"device.name": state.HDMI_CARD},
        "params": {"EnumProfile": [{"index": 0, "name": "off"}, {"index": 1, "name": "output:stereo-fallback"},
                                   {"index": 2, "name": "pro-audio"}], "Profile": [{"index": profile, "name": ["off", "output:stereo-fallback"][profile]}]}}}]
    if sink:
        objects.append({"id": 57, "type": "PipeWire:Interface:Node", "info": {
            "props": {"media.class": "Audio/Sink", "node.name": "hdmi", "device.id": 53}, "params": {}}})
    return objects


@pytest.fixture
def commands(monkeypatch, tmp_path):
    c = SimpleNamespace(calls=[], dumps=[], display=("K", "TV", True))

    def run(deadline, command, *args):
        if command == "wpctl":
            c.calls.append(args)
            return ""
        assert command == "pw-dump"
        return json.dumps(c.dumps.pop(0) if len(c.dumps) > 1 else c.dumps[0])

    monkeypatch.setattr(displays, "PICKER", str(tmp_path / "picker"))
    monkeypatch.setattr(displays, "connected", lambda: c.display)
    monkeypatch.setattr(displays, "_run", run)
    return c


@pytest.mark.parametrize("answer", [None, False])
@pytest.mark.parametrize("busy", [False, True])
def test_replacement_needs_its_own_yes(commands, monkeypatch, tmp_path, answer, busy):
    # A quick change of TV can leave the same HDMI card enabled. Even a failed
    # notification or a picker left open must not let that output keep playing.
    saved = {"old": True}
    if answer is False:
        saved["K"] = False
    monkeypatch.setattr(displays, "choices", lambda: saved)
    monkeypatch.setattr(displays, "ask", lambda name: None)
    commands.dumps = [card(1, sink=True), card(0)]
    if answer is False:
        (tmp_path / "picker").touch()

    launcher = Path(__file__).resolve().parents[3] / "overlay/usr/local/bin/handtop-sound"
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", [str(launcher), "display-connected"])
    main = runpy.run_path(str(launcher))["main"]
    if busy:  # the question about the previous display is still open
        monkeypatch.setitem(main.__globals__, "lock", lambda name: None)
    connect = displays.on_connected
    monkeypatch.setattr(displays, "on_connected", lambda: connect(sleep=lambda s: None))
    main()
    assert commands.calls == [("set-profile", 53, 0)]


def test_turn_on_waits_for_the_output(commands):
    commands.dumps = [card(0), card(1), card(1, sink=True)]
    assert displays.turn_on(sleep=lambda s: None)
    assert commands.calls == [("set-profile", 53, 1), ("set-default", 57)]


def test_turn_on_gives_up(commands):
    commands.dumps = [card(0), card(1)]
    assert displays.turn_on(sleep=lambda s: None) is False
    commands.dumps, commands.calls = [[]], []
    assert displays.turn_on(sleep=lambda s: None) is False and commands.calls == []     # no HDMI modules


def test_turn_off_only_when_on(commands):
    commands.display = None
    commands.dumps = [card(0)]
    displays.turn_off()
    commands.dumps = [card(1, sink=True)]
    displays.turn_off()
    assert commands.calls == [("set-profile", 53, 0)]


def test_a_display_back_from_a_short_drop_takes_nothing_over(box):
    """Its card stayed on. A headset connected meanwhile keeps the sound."""
    displays.remember("K", True)
    box.card_on = True
    box.connect()
    assert box.done == [] and box.asked == []
    box.card_on = False                                   # a real replug: the card was switched off
    box.connect()
    assert box.done == ["on"]


def test_card_left_on_for_a_display_that_said_no(box):
    displays.remember("K", False)
    box.card_on = True
    box.connect()
    assert box.done == ["off"]


@pytest.mark.parametrize("when", ["sync", "reply", "no audio"])
def test_stale_answer_does_not_save_or_switch(box, monkeypatch, when):
    def sleep(seconds):
        if when == "sync" and waits:
            box.display = None
            displays.on_gone()
        waits.append(seconds)

    def ask(name):
        box.asked.append(name)
        box.display = ("K", name, False) if when == "no audio" else ("OTHER", "Monitor", True)
        return True

    waits = []
    monkeypatch.setattr(displays, "ask", ask)
    displays.on_connected(sleep=sleep)
    assert box.asked == ([] if when == "sync" else ["TV"])
    assert box.done == (["off"] if when == "sync" else [])
    assert displays.choices() == {}


def test_busy_connection_drains_the_newest_display(box, monkeypatch, tmp_path):
    launcher = Path(__file__).resolve().parents[3] / "overlay/usr/local/bin/handtop-sound"
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", [str(launcher), "display-connected"])
    main = runpy.run_path(str(launcher))["main"]
    held = []

    def lock(name):
        if held:
            return None
        held.append(True)
        return 42

    monkeypatch.setitem(main.__globals__, "lock", lock)
    monkeypatch.setitem(main.__globals__, "os", SimpleNamespace(**(vars(os) | {"close": lambda fd: held.pop()})))
    displays.remember("B", True)
    connect = displays.on_connected

    def ask(name):
        box.asked.append(name)
        box.display = ("B", "New", True)
        main()
        main()
        return True

    monkeypatch.setattr(displays, "ask", ask)
    monkeypatch.setattr(displays, "on_connected", lambda: connect(sleep=lambda s: None))
    main()
    assert box.asked == ["TV"] and displays.choices() == {"B": True}
    assert box.done == ["off", "on"]  # check for leftover audio on the first TV only


def test_edid_name_strips_controls():
    assert displays.parse_edid(edid(name=b"TV\x00\x00\r"))[1] == "TV"
    assert displays.parse_edid(edid(name=b"\x01\x7f"))[1] == ""


@pytest.mark.parametrize("error", [1, OSError(), subprocess.TimeoutExpired("notify-send", 12)])
def test_failed_question_leaves_the_choice_open(box, monkeypatch, error):
    attempts = []

    def run(*args, **kwargs):
        attempts.append(args)
        if len(attempts) == 1:
            if isinstance(error, Exception):
                raise error
            return SimpleNamespace(returncode=error, stdout="")
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(displays, "ask", real_ask)
    monkeypatch.setattr(subprocess, "run", run)
    box.connect()
    assert displays.choices() == {} and "on" not in box.done
    box.connect()
    assert len(attempts) == 2 and displays.choices() == {"K": False}


def test_one_timeout_for_profile_sink_and_default(monkeypatch, tmp_path):
    now = [0.0]
    calls = []

    def run(args, timeout, **kwargs):
        calls.append((args[0], timeout))
        now[0] += min(timeout, 2)
        if timeout < 2:
            raise subprocess.TimeoutExpired(args, timeout)
        return SimpleNamespace(returncode=0, stdout=json.dumps(card(0)), stderr="")

    monkeypatch.setattr(displays, "PICKER", str(tmp_path / "picker"))
    monkeypatch.setattr(displays, "connected", lambda: ("K", "TV", True))
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(displays.time, "monotonic", lambda: now[0])
    assert not displays.turn_on(sleep=lambda s: now.__setitem__(0, now[0] + s))
    assert now[0] <= 5 and calls == [("pw-dump", 5), ("wpctl", 3), ("pw-dump", 1)]


def test_display_replaced_during_sink_wait(commands, monkeypatch):
    commands.dumps = [card(0), card(1), card(1, sink=True)]
    monkeypatch.setattr(displays, "connected", lambda: ("K", "TV", True))

    def sleep(delay):
        monkeypatch.setattr(displays, "connected", lambda: ("B", "TV", True))

    assert not displays.turn_on(sleep=sleep)
    assert ("set-default", 57) not in commands.calls
    assert commands.calls[-1] == ("set-profile", 53, 0)


def test_wireplumber_return_only_recovers_the_display_that_was_playing(commands, monkeypatch):
    monkeypatch.setattr(displays, "choices", lambda: {"K": True})
    commands.dumps = [card(1, sink=True)]
    assert not displays.turn_on(key="K", recover=True)
    assert not commands.calls
    commands.dumps = [[], card(0), card(1, sink=True)]
    assert displays.turn_on(key="K", recover=True, sleep=lambda s: None)
    assert commands.calls == [("set-profile", 53, 1), ("set-default", 57)]


def test_new_yes_still_selects_an_already_enabled_card(box):
    box.card_on = True
    box.answer = True
    box.connect()
    assert box.done == ["on"]


def test_waiting_to_turn_off_does_not_overrule_a_new_yes(commands, monkeypatch):
    commands.dumps = [card(1, sink=True)]
    monkeypatch.setattr(displays, "choices", lambda: {"K": True})
    displays.turn_off("K")
    assert commands.calls == []


def test_disconnect_during_switch_cannot_be_undone(commands):
    commands.display = ("new", "TV", True)
    commands.dumps = [card(1, sink=True)]
    displays.turn_off("old")
    assert commands.calls == []


def test_saved_display_does_not_displace_a_newer_headset_on_restart(commands, monkeypatch):
    monkeypatch.setattr(displays, "choices", lambda: {"K": True})
    commands.dumps = [card(0) + [
        {"id": 10, "type": "PipeWire:Interface:Node", "info": {
            "props": {"media.class": "Audio/Sink", "node.name": "headset"}}},
        {"id": 11, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
         "metadata": [{"key": "default.configured.audio.sink", "value": {"name": "headset"}}]}]]
    assert not displays.turn_on(key="K", recover=True)
    assert not commands.calls


def test_sound_watcher_recovers_the_same_playing_tv_on_restart(box, tmp_path, monkeypatch):
    launcher = Path(__file__).resolve().parents[3] / "overlay/usr/local/bin/handtop-sound"
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", [str(launcher), "changed"])
    main = runpy.run_path(str(launcher))["main"]
    from handtop_sound import notify
    monkeypatch.setattr(notify, "changed", lambda **kw: None)  # notification delivery may fail
    displays.remember("K", True)
    displays.remember("B", True)

    def output(pid, kind):
        (tmp_path / "handtop-sound-follow").write_text(f"{pid} 77\n")
        (tmp_path / "handtop-sound-now").write_text(f"{kind} 0 3\n")
        main()

    output(50, "display")
    output(50, "headphones")
    output(51, "speaker")
    assert not box.done
    output(51, "display")
    box.display = ("B", "TV", True)       # same name, different serial
    output(52, "speaker")
    assert not box.done
    output(52, "display")
    output(53, "speaker")
    output(53, "speaker")
    assert box.done == ["on"] and not box.asked
