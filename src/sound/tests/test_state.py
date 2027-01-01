import json

import pytest

from handtop_sound import state

CODEC, HDMI, BT, USB = 48, 53, 72, 80


def node(i, name, media="Audio/Sink", device=None, volume=0.216, mute=False, **props):
    return {"id": i, "type": "PipeWire:Interface:Node", "info": {
        "props": {"media.class": media, "node.name": name, "device.id": device, **props},
        "params": {"Props": [{"volume": 1.0, "mute": mute, "channelVolumes": [volume, volume]}, {"params": []}]}}}


def device(i, name, route=None, **props):
    params = {"Route": [{"name": route}]} if route else {}
    return {"id": i, "type": "PipeWire:Interface:Device", "info": {
        "props": {"media.class": "Audio/Device", "device.name": name, **props}, "params": params}}


def default(sink=None, source=None, autoswitch=True):
    return [{"id": 50, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"}, "metadata": [
        {"key": "default.audio.sink", "value": {"name": sink}}, {"key": "default.audio.source", "value": {"name": source}}]},
        {"id": 49, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "sm-settings"}, "metadata": [
            {"key": state.AUTOSWITCH, "value": autoswitch}]}]


def handheld(route="analog-output-speaker"):
    return [device(CODEC, "alsa_card.platform-5096000.codec", route, **{
        "device.form-factor": "internal", "device.description": "Built-in Audio"}),
        node(55, "alsa_output.codec", device=CODEC, **{"object.serial": 255})]


HDMI_CARD = device(HDMI, state.HDMI_CARD, **{"device.form-factor": "internal", "device.description": "Display"})
HEADSET = device(BT, "bluez_card.AA", **{"device.description": "QCY C1", "device.api": "bluez5"})


def graph(*parts, **defaults):
    return state.Graph([o for p in parts for o in (p if isinstance(p, list) else [p])] + default(**defaults))


def names(items):
    return [(i.name, i.kind, i.active) for i in items]


def test_speaker_and_headphones_are_one_output_with_the_right_name():
    g = graph(handheld(), sink="alsa_output.codec")
    assert names(state.outputs(g)) == [("Handheld speaker", "speaker", True)]
    assert state.outputs(g)[0].volume == pytest.approx(0.6)          # 0.216 is 60 % on wpctl's scale
    g = graph(handheld("analog-output-headphones"), sink="alsa_output.codec")
    assert names(state.outputs(g)) == [("Headphones", "headphones", True)]


def test_display_is_offered_only_while_one_that_takes_sound_is_connected():
    g = graph(handheld(), HDMI_CARD, sink="alsa_output.codec")
    assert len(state.outputs(g, None)) == 1
    shown = state.outputs(g, "SAMSUNG")
    assert names(shown)[1] == ("SAMSUNG", "display", False) and shown[1].node is None
    # Without the HDMI modules (an older card) there is nothing to offer.
    assert len(state.outputs(graph(handheld(), sink="alsa_output.codec"), "SAMSUNG")) == 1


def test_display_in_use_keeps_its_key_and_a_leftover_one_is_hidden():
    g = graph(handheld(), HDMI_CARD, node(57, "alsa_output.hdmi", device=HDMI), sink="alsa_output.hdmi")
    on = state.outputs(g, "SAMSUNG")[1]
    assert (on.key, on.node, on.active) == ("display", 57, True)
    assert names(state.outputs(g, None)) == [("Handheld speaker", "speaker", False)]


def test_bluetooth_usb_and_call_mode():
    g = graph(handheld(), HEADSET,
              node(66, "bluez_output.AA.1", device=BT, **{"device.api": "bluez5", "api.bluez5.profile": state.CALL}),
              device(USB, "alsa_card.usb", **{"device.bus": "usb", "device.description": "USB Audio Device"}),
              node(67, "alsa_output.usb", device=USB, mute=True), sink="bluez_output.AA.1")
    out = state.outputs(g)
    assert names(out) == [("Handheld speaker", "speaker", False), ("QCY C1", "bluetooth", True),
                          ("USB Audio Device", "usb", False)]
    assert out[1].call and out[2].muted


def test_the_only_microphone_is_the_one_used():
    g = graph(handheld(), HEADSET, node(58, "bluez_input.AA", "Audio/Source", BT), source="alsa_output.codec")
    assert names(state.microphones(g)) == [("QCY C1", "bluetooth", True)]
    assert state.microphones(graph(handheld())) == []


def test_apps_have_plain_names_and_plumbing_is_hidden():
    g = graph(node(1, "x", "Stream/Output/Audio", **{"application.process.binary": "chromium", "application.name": "Chromium input"}),
              node(2, "y", "Stream/Output/Audio", **{"application.name": "Some Game"}),
              node(3, "z", "Stream/Output/Audio", **{"node.link-group": "loopback-1"}),
              node(4, "handtop-sound-test", "Stream/Output/Audio"))
    assert [a.name for a in state.apps(g)] == ["Chromium", "Some Game"]


def test_autoswitch_defaults_to_on():
    assert state.autoswitch(state.Graph()) and state.autoswitch(graph()) and not state.autoswitch(graph(autoswitch=False))


def test_changes_and_removals_are_followed():
    g = graph(handheld(), sink="alsa_output.codec")
    g.apply([node(55, "alsa_output.codec", device=CODEC, volume=1.0, mute=True)])
    assert (state.outputs(g)[0].volume, state.outputs(g)[0].muted) == (1.0, True)
    g.apply([{"id": 55, "info": None}, {"id": 999, "info": None}, "nonsense", {}])
    assert state.outputs(g) == []


@pytest.mark.parametrize("step", [1, 7, 100000])
def test_monitor_output_is_split_into_arrays_however_it_arrives(step):
    arrays = [[{"id": 1, "info": {"props": {"node.description": "a ] b\n[ é"}}}], [{"id": 1, "info": None}], []]
    text = "\n".join(json.dumps(a, indent=2, ensure_ascii=False) for a in arrays) + "\n"
    decoder, got = state.Decoder(), []
    for i in range(0, len(text), step):
        got += decoder.feed(text[i:i + step])
    assert got[:2] == arrays[:2]


@pytest.mark.parametrize("params", [{}, {"Props": []}, {"Props": [{"channelVolumes": []}]}, {"Props": [{"channelVolumes": ["x"]}]}])
def test_missing_volume_counts_as_full(params):
    assert state._level(params) == (1.0, False)


def test_pw_dump_failing_is_an_empty_state(monkeypatch):
    def gone(*_a, **_k):
        raise FileNotFoundError("pw-dump")
    monkeypatch.setattr(state.subprocess, "run", gone)
    assert state.dump() == [] and state.wpctl("status") is False


def test_settings_are_changed_then_saved(monkeypatch):
    """In one command WirePlumber 0.5.8 goes back to the value from before."""
    calls = []
    monkeypatch.setattr(state, "wpctl", lambda *a: (calls.append(a), True)[1])
    assert state.set_setting(state.MONO, True)
    assert calls == [("settings", "handtop.mono", "true"), ("settings", "--save", "handtop.mono")]


def test_mono_is_off_until_switched_on():
    on = [{"id": 49, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "sm-settings"},
           "metadata": [{"key": state.MONO, "value": True}]}]
    assert not state.mono(state.Graph()) and state.mono(state.Graph(on))


def test_a_changed_setting_leaves_the_others_alone():
    """pw-dump --monitor prints only the entries that changed, and none for one that was removed."""
    g = state.Graph([
        {"id": 40, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"}, "metadata": [
            {"subject": 0, "key": "default.audio.sink", "value": {"name": "speaker"}},
            {"subject": 0, "key": "default.audio.source", "value": {"name": "old"}}]},
        {"id": 38, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "sm-settings"}, "metadata": [
            {"subject": 0, "key": state.AUTOSWITCH, "value": False}]}])

    def change(node, name, *entries):
        g.apply([{"id": node, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": name},
                  "metadata": [{"subject": 0, "key": k, "value": v} for k, v in entries]}])
    change(40, "default", ("default.audio.source", {"name": "new"}))
    change(38, "sm-settings", (state.MONO, True))
    change(38, "sm-settings")
    assert g.default("sink") == "speaker" and g.default("source") == "new"
    assert state.mono(g) and not state.autoswitch(g)
    change(38, "sm-settings", (state.MONO, False))
    assert not state.mono(g)


def test_numeric_device_descriptions_and_distinct_node_serials():
    g = graph(device(BT, "bluez_card.AA", **{"device.description": 1234}),
              node(11, "bluez_output.AA", device=BT, **{"object.serial": 100}),
              node(12, "bluez_input.AA", "Audio/Source", BT, **{"object.serial": 101}))
    assert [(i.name, i.node, i.serial) for i in state.outputs(g) + state.microphones(g)] == [
        ("1234", 11, 100), ("1234", 12, 101)]


def test_only_an_active_link_from_this_microphone_counts_for_its_meter():
    def link(source, app, status="active"):
        return {"id": 100 + app, "type": "PipeWire:Interface:Link", "info": {
            "output-node-id": source, "input-node-id": app, "state": status}}

    g = graph(node(7, "bluez_input.AA", "Audio/Source"), node(8, "usb", "Audio/Source"))
    for i, name in enumerate(("idle", "usb", "monitor", state.OURS, "browser"), 1):
        obj = node(i, name, "Stream/Input/Audio", **{"stream.monitor": i == 3})
        obj["info"]["state"] = "running"
        g.apply([obj])
    g.apply([link(7, 1, "paused"), link(8, 2), link(7, 3), link(7, 4)])
    assert not state.recording(g, 7)
    g.apply([link(7, 5)])
    assert state.recording(g, 7) == ["browser"]
    g.objects[5]["info"]["state"] = "idle"
    assert not state.recording(g, 7)


@pytest.mark.parametrize("route,expected", [
    ({"direction": "Output", "device": 2, "props": {"mute": True, "channelVolumes": [0.125, 0.125]}}, (0.5, True)),
    ({"direction": "Output", "device": 3, "props": {"mute": True, "channelVolumes": [0.125]}}, (1.0, False)),
    ({"direction": "Input", "device": 2, "props": {"mute": True, "channelVolumes": [0.125]}}, (1.0, False)),
    ({"direction": "Output", "device": 2}, (1.0, False))])
def test_an_idle_output_takes_volume_and_mute_from_its_route(route, expected):
    node = {"Props": [{"mute": False, "channelVolumes": [1.0, 1.0]}]}
    assert state._level(node, {"card.profile.device": 2}, {"Route": [route]}) == expected
