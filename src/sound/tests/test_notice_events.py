import json
from types import SimpleNamespace

import pytest

from handtop_sound import notify, state


@pytest.fixture
def delivery(tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "STATE", str(tmp_path / "last.json"))
    seen = []
    def show(*args):
        seen.append(args)
        return len(seen)
    monkeypatch.setattr(notify, "_show", show)
    monkeypatch.setattr(notify, "_still_muted", lambda: True)
    def event(**data):
        monkeypatch.setenv("HANDTOP_SOUND_EVENT", json.dumps(data))
        notify.changed()
    return SimpleNamespace(event=event, seen=seen)


def test_delivers_published_route_even_after_the_graph_changes(delivery, monkeypatch):
    monkeypatch.setattr(state, "dump", lambda: [])
    delivery.event(kind="headphones", key="codec", name="Headphones", muted=False)
    delivery.event(kind="speaker", key="codec", name="Speaker", muted=True)
    assert [entry[0] for entry in delivery.seen] == [
        "Sound plays on headphones", "Sound plays on the handheld speaker"]
    assert "muted" in delivery.seen[-1][1]


def test_recording_uses_event_names_and_keeps_state_on_empty_dump(delivery, monkeypatch):
    monkeypatch.setattr(state, "dump", lambda: [])
    delivery.event(recorders=["Browser & Voice"])
    monkeypatch.delenv("HANDTOP_SOUND_EVENT")
    notify.changed()
    delivery.event(recorders=["Browser & Voice"])
    assert len(delivery.seen) == 1
    assert "Browser &amp; Voice" in delivery.seen[0][1]
    delivery.event(recorders=[])
    delivery.event(recorders=["Audacity"])
    assert len(delivery.seen) == 2


def test_retry_on_failed_send_without_advancing_state(delivery, monkeypatch):
    calls = []
    def show(*args):
        calls.append(args)
        return None if len(calls) <= 2 else 7
    monkeypatch.setattr(notify, "_show", show)
    event = dict(kind="usb", key="usb1", name="My headset", muted=False)
    delivery.event(**event)
    assert len(calls) == 2 and "output" not in notify._last()
    delivery.event(**event)
    assert notify._last()["id"] == 7
    delivery.event(**event)
    assert len(calls) == 3


def test_overlapping_recorders_and_a_new_recording_in_one_burst(delivery):
    delivery.event(recorders=["Browser"], streams=["10"])
    delivery.event(recorders=["Browser", "Editor"], streams=["10", "12"])
    delivery.event(recorders=["Editor"], streams=["12"])
    delivery.event(recorders=["Voice"], streams=["15"])
    assert len(delivery.seen) == 2
    assert "Voice is using" in delivery.seen[-1][1]


def test_quiet_uses_the_time_of_the_event(delivery, monkeypatch):
    monkeypatch.setenv("HANDTOP_SOUND_QUIET_UNTIL", "30")
    delivery.event(kind="usb", key="first", name="Old headset", time=29)
    delivery.event(kind="usb", key="second", name="New headset", time=30)
    assert [event[0] for event in delivery.seen] == ["Sound plays on New headset"]


def test_delayed_display_event_does_not_borrow_a_later_monitor_name(delivery, monkeypatch):
    monkeypatch.setattr(notify.time, "time", lambda: 90)
    monkeypatch.setattr(notify.displays, "connected", lambda: ("second", "Other monitor", True))
    delivery.event(kind="display", key="hdmi", name="HDMI", time=45)
    assert delivery.seen[0][0] == "Sound plays on the display"
