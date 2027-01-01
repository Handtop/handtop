"""The window's own rules. Needs a display (tools/ci-checks.sh runs it under Xvfb)."""
from dataclasses import replace
from threading import Event
import time
from unittest.mock import Mock

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

if not Gtk.init_check()[0]:
    pytest.skip("no display", allow_module_level=True)

from handtop_sound import app, state  # noqa: E402
from test_state import device, graph, handheld, node  # noqa: E402

SPEAKER = state.outputs(graph(handheld(), sink="alsa_output.codec"))[0]
TV = state.Item("display", "SAMSUNG", "display")
USB = state.Item("u", "USB Headset", "usb", 7, 0.8, active=True)
QCY = state.Item("q", "QCY C1", "bluetooth", 3, 1.0, active=True)


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(app.App, "_follow", lambda self: False)
    monkeypatch.setattr(app.displays, "connected", lambda: None)
    listening = []
    monkeypatch.setattr(app.App, "_listen", lambda self: listening.append(1))
    w = app.App()
    yield w
    w.window.destroy()


def show(w, outputs=(SPEAKER,), microphones=(), apps=(), autoswitch=True, mono=False):
    w._fill(list(outputs), list(microphones), list(apps), autoswitch, mono)


def test_the_button_names_what_it_does(window):
    show(window)
    assert window.volume.mute.get_label() == "Mute" and window.volume.percent.get_text() == "60 %"
    show(window, [replace(SPEAKER, muted=True)])
    assert window.volume.mute.get_label() == "Unmute" and window.volume.percent.get_text() == "Muted"


@pytest.mark.parametrize("change", [{"muted": True}, {"volume": 0.0}])
def test_no_test_that_nobody_could_hear(window, change):
    show(window, [replace(SPEAKER, **change)], [USB])
    assert not window.test.get_sensitive() and "above first" in window.test_note.get_text()
    assert not window.record.get_sensitive() and "in Output first" in window.microphone_note.get_text()
    show(window, microphones=[replace(USB, **change)])
    assert window.test.get_sensitive() and not window.record.get_sensitive()
    show(window, microphones=[USB])
    assert window.record.get_sensitive() and "Nothing is kept" in window.microphone_note.get_text()


def test_headset_switch_only_with_a_bluetooth_microphone(window):
    show(window, microphones=[USB])
    assert not window.headset_card.get_visible()
    show(window, microphones=[QCY], autoswitch=False)
    assert window.headset_card.get_visible() and not window.switch.get_active()
    assert not window.record.get_sensitive() and "below first" in window.microphone_note.get_text()


def test_notice_only_in_call_mode(window):
    show(window, [replace(QCY, call=True)])
    assert window.notice.get_visible()
    show(window, [QCY])
    assert not window.notice.get_visible()


def test_a_failed_switch_says_so_until_the_next_try(window):
    show(window, [SPEAKER, TV])
    window.choosing = TV.key
    show(window, [SPEAKER, TV])
    assert window.rows[window.outputs][1].state.get_text() == "Switching…"
    window._switched(TV)
    show(window, [SPEAKER, TV])
    assert "Couldn't switch to SAMSUNG" in window.output_note.get_text() and window.output_note.get_visible()
    show(window, [replace(SPEAKER, active=False), replace(TV, active=True, node=5)])       # it came late
    assert not window.output_note.get_visible()


def test_empty_states(window):
    show(window, [])
    assert "No sound output" in window.output_note.get_text() and not window.volume_card.get_visible()
    assert window.no_microphone.get_visible() and window.no_apps.get_visible() and not window.apps_card.get_visible()


def test_an_app_that_stops_playing_leaves_the_list(window):
    music, web = state.Item("app-1", "Music", "app", 1, 0.8), state.Item("app-2", "Chromium", "app", 2)
    show(window, apps=[music, web])
    show(window, apps=[web])
    assert list(window.app_rows) == ["app-2"]


def settle(until, seconds=3):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        app.GLib.MainContext.default().iteration(False)
        time.sleep(0.005)
    assert until()


def test_mono_switch_follows_the_setting_and_changes_it(window, monkeypatch):
    jobs = []
    monkeypatch.setattr(window, "_job", lambda _key, function, *args: jobs.append((function, *args)))
    show(window, mono=True)
    assert window.mono.get_active() and jobs == []         # showing it isn't changing it
    window.mono.set_active(False)
    assert jobs == [(state.set_setting, state.MONO, False)]


def test_around_you_plays_until_it_ends_or_is_stopped(window, monkeypatch, tmp_path):
    player = tmp_path / "pw-play"
    player.write_text("#!/bin/sh\nexec sleep 10\n")
    player.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setattr(window, "_refresh", lambda: show(window))
    show(window)
    window.around.clicked()
    settle(lambda: window.player is not None)
    assert window.around.get_label() == "Stop" and window.around.get_sensitive()
    assert not window.test.get_sensitive() and "Mono" in window.test_note.get_text()
    assert window.mono.get_sensitive()
    window.around.clicked()
    settle(lambda: not window.testing)
    assert window.player.poll() is not None and window.around.get_label() == "Around you"
    assert window.test.get_sensitive()


def test_closing_the_window_stops_the_test_sound(window, monkeypatch):
    window.player = app.subprocess.Popen(["sleep", "10"])
    window._closed(None)
    assert window.player.wait(2) != 0


def test_each_voice_plays_on_its_own_side(window, monkeypatch):
    calls = []

    class Player:
        def __init__(self, command, **_kw):
            calls.append(command)

        def wait(self, _seconds):
            return 0

        def poll(self):
            return 0
    monkeypatch.setattr(app.subprocess, "Popen", Player)
    monkeypatch.setattr(window, "_refresh", lambda: show(window))
    show(window)
    window.test.clicked()
    settle(lambda: not window.testing)
    for command in calls:
        assert command[command.index("--target") + 1] == "255"
        assert command[command.index("-P") + 1] == state.OUR_STREAM
    assert [(c[c.index("--channel-map") + 1], c[-1].rsplit("_", 1)[1]) for c in calls] == [
        ("FL", "Left.wav"), ("FR", "Right.wav")]


def test_controls_stay_while_no_output_is_in_use(window):
    show(window, [replace(SPEAKER, active=False)])
    assert window.volume_card.get_visible() and not window.volume_card.get_sensitive()
    show(window)
    assert window.volume_card.get_sensitive()


def test_test_sounds_stay_out_of_the_saved_volumes():
    """WirePlumber shares one saved volume between everything that calls itself music."""
    assert "state.restore-props=false" in state.OUR_STREAM and state.OURS in state.OUR_STREAM
    for flag in ("state.restore-target=false", "node.dont-fallback=true", "node.dont-reconnect=true"):
        assert flag in state.OUR_STREAM


def test_one_speaker(window):
    """Both tests stay, with a warning; mono is on and fixed, but only for the speaker."""
    window.speakers = 1
    window.graph = graph()
    window.graph.objects[49]["metadata"] += [{"key": "handtop.one-speaker", "value": True},
                                             {"key": "handtop.speaker-mixed", "value": True}]
    show(window)
    assert window.one_speaker.get_visible() and not window.test_note.get_visible()
    assert window.test.get_sensitive() and window.around.get_sensitive()
    assert window.mono.get_active() and not window.mono.get_sensitive()
    assert window.mono_note.get_text() == "This handheld has one speaker"
    for other in (replace(SPEAKER, kind="headphones", name="Headphones"), QCY, USB, replace(TV, active=True, node=5)):
        show(window, [other])
        assert not window.one_speaker.get_visible() and window.test_note.get_visible(), other
        assert window.mono.get_sensitive() and not window.mono.get_active()     # your own setting
        show(window, [other], mono=True)
        assert window.mono.get_active()
    show(window, [replace(SPEAKER, muted=True)])
    assert not window.one_speaker.get_visible() and "above first" in window.test_note.get_text()


def test_two_speakers_change_nothing(window):
    window.speakers = 2
    show(window)
    assert not window.one_speaker.get_visible() and window.mono.get_sensitive() and not window.mono.get_active()


def test_showing_one_speaker_changes_no_setting(window, monkeypatch):
    jobs = []
    monkeypatch.setattr(window, "_job", lambda *a: jobs.append(a))
    window.speakers = 1
    show(window)
    show(window, [QCY])
    assert jobs == []


def test_mono_lock_tracks_the_live_one_speaker_setting(window):
    window.speakers = 1
    window.graph = graph(handheld(), sink="alsa_output.codec")
    window._refresh()
    assert window.mono.get_sensitive() and not window.mono.get_active()
    window.graph.objects[49]["metadata"].append({"key": "handtop.one-speaker", "value": True})
    window._refresh()
    assert window.mono.get_sensitive()                    # asked for, not there yet
    window.graph.objects[49]["metadata"].append({"key": "handtop.speaker-mixed", "value": True})
    window._refresh()
    assert not window.mono.get_sensitive() and window.mono.get_active()
    window.graph.apply([{"id": 49, "info": None}])
    window._refresh()
    assert window.mono.get_sensitive()


def test_off_switch_stays_reachable_without_a_bluetooth_source(window):
    show(window, [QCY], autoswitch=False)
    assert window.headset_card.get_visible() and not window.switch.get_active()
    show(window, [], [USB])
    assert not window.record.get_sensitive()
    card = device(72, "bluez_card.AA", **{"device.api": "bluez5"})
    card["info"]["params"]["EnumProfile"] = [{"name": "a2dp-sink"}, {"name": "headset-head-unit"}]
    window.graph = graph(card)
    window._refresh()
    assert window.headset_card.get_visible() and window.switch.get_active()


def audio(window, muted=False):
    objects = handheld()
    objects[1]["info"]["params"]["Props"][0]["mute"] = muted
    window.graph = graph(objects, node(70, "mic", "Audio/Source", **{"object.serial": 270}),
                         sink="alsa_output.codec", source="mic")
    window._refresh()


@pytest.fixture
def queued(window, monkeypatch):
    jobs = {}
    monkeypatch.setattr(window.worker, "add", jobs.__setitem__)
    writes = Mock(return_value=True)
    monkeypatch.setattr(state, "wpctl", writes)

    def run():
        for job in list(jobs.values()):
            job()
        jobs.clear()
        return [c.args for c in writes.call_args_list]
    run.writes = writes
    return run


def test_failed_slider_write_keeps_mute_and_restores_level(window, queued):
    audio(window, muted=True)
    queued.writes.return_value = False
    window.volume.scale.set_value(10)
    assert queued() == [("set-volume", 55, "0.10")]
    settle(lambda: window.volume.scale.get_value() == 60 and window.volume.muted)


def test_coalesced_drag_sets_last_level_before_unmuting(window, queued):
    audio(window)
    window.volume.mute.clicked()
    window.volume.scale.set_value(10)
    window.volume.scale.set_value(15)
    assert queued() == [("set-volume", 55, "0.15"), ("set-mute", 55, 0)]


@pytest.mark.parametrize("change", ["jack", "serial", "restart"])
def test_queued_volume_cannot_follow_reused_node(window, queued, change):
    audio(window, muted=True)
    window.volume.scale.set_value(100)
    if change == "restart":
        audio(window)
    elif change == "serial":
        window.graph.objects[55]["info"]["props"]["object.serial"] = 355
    else:
        window.graph.apply([handheld("analog-output-headphones")[0]])
    window._refresh()
    assert queued() == []
    assert window.volume.scale.get_value() == 60


def test_jack_changes_between_volume_and_unmute(window, queued):
    audio(window, muted=True)
    window.volume.scale.set_value(10)

    def plug(*_):
        window.graph.apply([handheld("analog-output-headphones")[0]])
        return True
    queued.writes.side_effect = plug
    assert queued() == [("set-volume", 55, "0.10")]


def test_switch_deadline_starts_on_click_and_mute_has_its_own_worker(window, monkeypatch):
    audio(window)
    window.display = ("tv", "TV", True)
    busy, release, muted = Event(), Event(), Event()
    timers = []
    schedule = app.GLib.timeout_add
    monkeypatch.setattr(app.GLib, "timeout_add", lambda ms, *args: timers.append(ms) or schedule(ms, *args))
    monkeypatch.setattr(app.displays, "turn_on", lambda key: key == "tv" and busy.set() or release.wait(3))
    monkeypatch.setattr(state, "wpctl", lambda *_: muted.set() or True)
    try:
        window._pick_output(TV)
        assert busy.wait(1)
        window.volume.mute.clicked()
        assert 4000 in timers and muted.wait(1)
    finally:
        release.set()


def test_microphone_record_and_replay_use_selected_serials_and_no_file(window, monkeypatch):
    audio(window)
    monkeypatch.setattr(app, "RECORD_SECONDS", 0)
    recorder = Mock()
    recorder.sound.return_value = b"abcd"
    capture = Mock(return_value=recorder)
    monkeypatch.setattr(app.level, "Capture", capture)
    child = Mock()
    start = Mock(return_value=child)
    monkeypatch.setattr(app.subprocess, "Popen", start)
    window.record.clicked()
    settle(lambda: not window.testing)
    assert capture.call_args.args[0] == 270
    command = start.call_args.args[0]
    assert command[command.index("--target") + 1] == "255"
    assert "--raw" in command and command[-1] == "-" and start.call_args.kwargs["stdin"] == app.subprocess.PIPE
    assert child.communicate.call_args.kwargs["input"] == b"abcd"


def test_cancel_before_next_voice_or_while_player_is_starting(window, monkeypatch):
    audio(window)
    started, release = Event(), Event()
    child = Mock()
    child.poll.return_value = None
    child.terminate.side_effect = lambda: setattr(child.poll, "return_value", -15)

    def launch(*args, **kwargs):
        started.set()
        release.wait(2)
        return child
    start = Mock(side_effect=launch)
    monkeypatch.setattr(app.subprocess, "Popen", start)
    window.test.clicked()
    assert started.wait(1)
    window._closed(None)
    release.set()
    settle(lambda: not window.testing)
    assert start.call_count == 1 and child.terminate.called and child.wait.called


def test_jack_change_stops_around_you(window, monkeypatch):
    audio(window)
    stopped = Event()
    child = Mock()
    child.wait.side_effect = lambda seconds: stopped.wait(seconds)
    child.poll.side_effect = lambda: -15 if stopped.is_set() else None
    child.terminate.side_effect = stopped.set
    start = Mock(return_value=child)
    monkeypatch.setattr(app.subprocess, "Popen", start)
    window.around.clicked()
    settle(lambda: window.player is not None)
    try:
        window.graph.apply([handheld("analog-output-headphones")[0]])
        window._refresh()
        assert stopped.wait(1)
        command = start.call_args.args[0]
        assert command[command.index("--target") + 1] == "255"
    finally:
        stopped.set()
        settle(lambda: not window.testing)


def test_latest_report_during_slider_hold_is_shown_after_release(window, queued):
    audio(window)
    window.volume.scale.set_value(25)
    assert queued() == [("set-volume", 55, "0.25")]
    window.graph.objects[55]["info"]["params"]["Props"][0]["channelVolumes"] = [0.125]
    window._refresh()
    assert window.volume.scale.get_value() == 25
    settle(lambda: window.volume.scale.get_value() == 50)


def test_close_during_recording_reaps_before_quitting(window, monkeypatch):
    audio(window)
    started, stopped = Event(), Event()
    recorder = Mock()
    recorder.stop.side_effect = stopped.set
    monkeypatch.setattr(app.level, "Capture", lambda *a, **kw: started.set() or recorder)
    launch = Mock()
    monkeypatch.setattr(app.subprocess, "Popen", launch)
    loop = Mock()
    window.loop = loop
    window.record.clicked()
    assert started.wait(1)
    window._closed(None)
    assert not loop.quit.called
    settle(lambda: loop.quit.called)
    assert stopped.is_set() and not launch.called


@pytest.mark.parametrize("same_headset", [False, True])
def test_replay_after_bluetooth_profile_change_only_on_the_same_card(window, monkeypatch, same_headset):
    def headset(card, serial):
        dev = device(72, "bluez_card.AA", **{"object.serial": card})
        window.graph.apply([dev, node(60, "bluez_output.AA", device=72, **{"object.serial": serial}),
                            node(61, "bluez_input.AA", "Audio/Source", 72, **{"object.serial": 201})])
        window._refresh()

    window.graph = graph(sink="bluez_output.AA", source="bluez_input.AA")
    headset(120, 200)
    ready, release = Event(), Event()

    def wait(seconds):
        if seconds == 3.5:
            ready.set()
            release.wait(2)
        return window.cancel.is_set()
    monkeypatch.setattr(window.cancel, "wait", wait)
    recorder = Mock()
    recorder.sound.return_value = b"abcd"
    monkeypatch.setattr(app.level, "Capture", Mock(return_value=recorder))
    start = Mock()
    monkeypatch.setattr(app.subprocess, "Popen", start)
    window.record.clicked()
    assert ready.wait(1)
    window.graph.apply([{"id": 60, "info": None}])
    window._refresh()
    headset(120 if same_headset else 121, 202)
    release.set()
    settle(lambda: not window.testing)
    if same_headset:
        command = start.call_args.args[0]
        assert command[command.index("--target") + 1] == "202"
    else:
        assert not start.called
