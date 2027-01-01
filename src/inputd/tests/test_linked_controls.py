"""App focus changes with the input devices and GLib faked."""
from pathlib import Path

import pytest

from test_daemon import _auto_daemon


def test_unsafe_link_returns_to_the_picked_profile(monkeypatch, tmp_path):
    d, config = _auto_daemon(monkeypatch, tmp_path)
    model = config.device_profile.current()._replace(sticks=1, has_sticks=True)
    monkeypatch.setattr(config.device_profile, "current", lambda: model)
    Path(config.profile_path("games")).write_text(
        "[settings]\nstick_left = wasd\nstick_right = pointer\n[desktop]\na = none\nr3 = click_left\nup = none\n")
    d.focus_app = "Thunar"
    d._auto_check()
    assert d.auto_profile == "reading"
    d.focus_app = "retroarch"
    d._auto_check()
    assert d.auto_profile is None and d.core.bind["a"] == "click_left"
    assert d.core.s["stick_left"] == "pointer" and "Profile: games" not in d.notes
    monkeypatch.setattr(config, "_read", lambda path: pytest.fail("re-read an unchanged rejected profile"))
    d._auto_check()


def test_unsafe_live_edit_and_trial_expiry_restore_hand_picked(monkeypatch, tmp_path):
    d, config = _auto_daemon(monkeypatch, tmp_path)
    Path(config.profile_path("default")).write_text("[desktop]\nb = copy\n")
    d.focus_app = "retroarch"
    d._auto_check()
    assert d.auto_profile == "games"
    Path(config.BOOT).write_text("[settings]\nstick_right = off\n")
    Path(config.profile_path("games")).write_text(
        "[settings]\nstick_right = actions\n[desktop]\na = none\nrs_up = click_left\n")
    d._config_reload()
    assert d.core.bind["a"] == "click_left" and d.core.bind["b"] == "copy"
    d._auto_check()
    assert d.auto_profile is None
    Path(config.BOOT).unlink()
    d._config_reload()
    d._auto_check()
    assert d.auto_profile == "games" and d.core.bind["rs_up"] == "click_left"
    trial = Path(config.trial_path())
    trial.write_text(f"[trial]\nexpires = {config.trial_clock() + 15}\n[desktop]\nb = paste\n")
    Path(config.BOOT).write_text("[settings]\nstick_right = off\n")
    d._config_reload()
    assert d.core.bind["b"] == "paste"
    trial.write_text("[trial]\nexpires = 0\n")
    d._config_reload()
    assert d.core.bind["a"] == "click_left" and d.core.bind["b"] == "copy"


def test_unreadable_link_uses_the_picked_profile_until_repaired(monkeypatch, tmp_path):
    d, config = _auto_daemon(monkeypatch, tmp_path)
    Path(config.profile_path("default")).write_text("[desktop]\nb = copy\n")
    d.focus_app = "retroarch"
    d._auto_check()
    profile = Path(config.profile_path("games"))
    profile.write_bytes(b"\xff")
    d._config_reload()
    assert d.core.bind["b"] == "copy"
    d._auto_check()
    assert d.auto_profile is None
    profile.write_text("[desktop]\nb = paste\n")
    d._auto_check()
    assert d.auto_profile == "games" and d.core.bind["b"] == "paste"
