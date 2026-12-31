import json
from types import SimpleNamespace

import pytest

from handtop_sound import displays, state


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
    monkeypatch.setattr(displays, "turn_on", lambda: b.done.append("on"))
    monkeypatch.setattr(displays, "turn_off", lambda: b.done.append("off"))
    b.card_on = False
    monkeypatch.setattr(displays, "is_on", lambda: b.card_on)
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
def commands(monkeypatch):
    c = SimpleNamespace(calls=[], dumps=[])
    monkeypatch.setattr(state, "wpctl", lambda *a: (c.calls.append(a), True)[1])
    monkeypatch.setattr(state, "dump", lambda: c.dumps.pop(0) if len(c.dumps) > 1 else c.dumps[0])
    return c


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
