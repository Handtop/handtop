"""Music keeps its queue when a remote stops playback."""
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
pytest.importorskip("gi")

from handtop_media import mpris, player  # noqa: E402


@pytest.mark.parametrize("paused", [False, True])
def test_stop_rewinds_and_play_keeps_the_same_track(monkeypatch, paused):
    monkeypatch.setattr(mpris.Gio, "bus_own_name", lambda *_: 1)
    monkeypatch.setattr(mpris.GLib, "idle_add", lambda *_: None)
    p = player.Player(lambda: None, mpv_module=Mock())
    p.state.update({"pause": paused, "idle-active": False, "path": "two.flac", "playlist-pos": 1, "playlist-count": 3})
    p.m.time_pos = 45
    remote = mpris.Mpris(p, None, None)
    remote.bus = Mock()

    def command(*args):
        if args[:2] == ("set", "pause"):
            p.state["pause"] = args[2] == "yes"
        elif args[0] == "seek":
            p.m.time_pos = float(args[1])
        else:
            pytest.fail(str(args))
    p.m.command.side_effect = command
    remote.do("Stop")
    remote.update()
    assert remote.told["PlaybackStatus"].unpack() == "Stopped"
    assert not p.playing and p.time_pos() == 0
    assert remote.told["CanPlay"].unpack()
    remote.do("Play")
    assert p.playing and p.time_pos() == 0 and p.state["playlist-pos"] == 1
    remote.do("Pause")
    assert remote.values()["PlaybackStatus"].unpack() == "Paused"


def test_stop_is_visible_even_before_mpv_reports_pause(monkeypatch):
    monkeypatch.setattr(mpris.Gio, "bus_own_name", lambda *_: 1)
    monkeypatch.setattr(mpris.GLib, "idle_add", lambda *_: None)
    p = player.Player(lambda: None, mpv_module=Mock())
    p.state.update({"pause": False, "idle-active": False, "path": "one.flac", "playlist-pos": 0})
    remote = mpris.Mpris(p, None, None)
    remote.do("Stop")
    assert remote.values()["PlaybackStatus"].unpack() == "Stopped"
    p.state["pause"] = True
    assert remote.values()["PlaybackStatus"].unpack() == "Stopped"
