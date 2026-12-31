"""The window's own rules. Needs a display (tools/ci-checks.sh runs it under Xvfb)."""
from dataclasses import replace
import time

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

if not Gtk.init_check()[0]:
    pytest.skip("no display", allow_module_level=True)

from handtop_sound import app, state  # noqa: E402

SPEAKER = state.Item("s", "Handheld speaker", "speaker", 1, 0.6, active=True)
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
    for module in (app, app.level):
        with open(module.__file__, encoding="utf-8") as f:
            text = f.read()
        assert text.count('"-P"') == text.count('"-P", state.OUR_STREAM') == 1


def test_one_speaker(window):
    """Both tests stay, with a warning; mono is on and fixed, but only for the speaker."""
    window.speakers = 1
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
