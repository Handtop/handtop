"""Unit tests for handtop_controls.store (profiles, trials) against the input daemon's layers."""
import os
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "inputd"))

import pytest  # noqa: E402

from handtop_controls import store  # noqa: E402
from rg35xxh_inputd import config  # noqa: E402


@pytest.fixture(autouse=True)
def dirs(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    (tmp_path / "run").mkdir()
    sysconf = tmp_path / "input.conf"
    sysconf.write_text(open(os.path.join(HERE, "..", "..", "..", "overlay", "etc", "rg35xxh", "input.conf")).read())
    monkeypatch.setattr(config, "SYSTEM", str(sysconf))
    monkeypatch.setattr(config, "BOOT", str(tmp_path / "boot.conf"))
    return tmp_path


def test_profile_holds_only_what_differs_and_the_daemon_reads_it():
    v = store.system_values()
    v.settings["scroll_speed"] = 12.0
    v.bindings["y"] = "copy"
    store.write_profile("default", v)
    text = open(config.profile_path("default")).read()
    assert "scroll_speed = 12" in text and "y = copy" in text and "pointer_max_speed" not in text
    eff, cfg = store.effective()
    assert eff.settings["scroll_speed"] == 12 and eff.bindings["y"] == "copy" and not cfg.locked


def test_lid_choice_round_trips_with_the_normal_layers(monkeypatch):
    # Use the daemon's lid setting contract when running against an older input daemon.
    monkeypatch.setitem(config.CHOICE_SETTINGS, "lid_action", ("sleep", "screen_off"))
    monkeypatch.setitem(config.DEFAULT_SETTINGS, "lid_action", "sleep")
    values, _ = store.effective()
    assert values.get("settings", "lid_action") == "sleep"
    values.set("settings", "lid_action", "screen_off")
    store.write_profile("default", values)
    assert Path(config.profile_path("default")).read_text().splitlines()[1:3] == [
        "[settings]", "lid_action = screen_off",
    ]
    Path(config.BOOT).write_bytes(b"\xef\xbb\xbf[settings]\r\nlid_action = Sleep\r\n")
    effective, layered = store.effective()
    assert effective.get("settings", "lid_action") == "sleep"
    assert "settings.lid_action" in layered.locked
    store.write_profile("default", effective)
    assert store.profile_values("default").get("settings", "lid_action") == "screen_off"


def test_trial_writes_every_key_so_a_value_set_back_wins_over_the_profile():
    v = store.system_values()
    v.bindings["a"] = "none"
    v.bindings["y"] = "click_left"
    store.write_profile("default", v)
    back = store.system_values()                            # a back to click_left
    store.start_trial(back, now=1000, seconds=15)
    cfg = config.load_layers(now=1001)
    assert cfg.bindings["a"] == "click_left" and cfg.trial_until == 1015


def test_keep_saves_into_the_profile_and_ends_the_trial():
    v = store.system_values()
    v.bindings["x"] = "none"
    store.start_trial(v)
    store.keep(v)
    assert not store.trial_running()
    assert store.read_profile("default")[1] == {"x": "none"}


def test_cancel_leaves_the_profile_alone():
    v = store.system_values()
    v.bindings["x"] = "none"
    store.start_trial(v)
    store.cancel()
    assert not store.trial_running() and store.read_profile("default") == ({}, {}, {})


def test_profiles_new_rename_delete_and_active():
    assert store.profiles() == ["default"]
    v = store.system_values()
    v.settings["natural_scroll"] = True
    store.write_profile("default", v)
    assert store.new_profile("Games", copy_from="default")
    assert not store.new_profile("Games")                       # exists
    assert not store.new_profile("../x")                        # not a name
    store.set_active("Games")
    assert store.rename_profile("Games", "Play")
    assert store.active() == "Play" and store.profiles() == ["default", "Play"]
    assert store.read_profile("Play")[0] == {"natural_scroll": True}
    assert not store.delete_profile("default")
    assert store.delete_profile("Play")
    assert store.active() == "default" and store.profiles() == ["default"]


def test_locked_keys_come_from_the_boot_file(dirs):
    (dirs / "boot.conf").write_text("[desktop]\na = click_left\n")
    _, cfg = store.effective()
    assert cfg.locked == {"desktop.a"}


def test_needs_trial_and_problems():
    assert store.needs_trial("desktop", "a") and store.needs_trial("settings", "deadzone")
    assert not store.needs_trial("settings", "haptic_strength")
    v = store.system_values()
    v.bindings["a"] = "none"
    assert store.problems(v) == ["No button would give a left click."]


def test_describe_actions():
    from handtop_controls import actions as A
    assert A.describe("click_left") == "Left click"
    assert A.describe("key:KEY_ESC") == "Key: Esc"
    assert A.describe("combo:KEY_LEFTCTRL+KEY_LEFTSHIFT+KEY_T") == "Ctrl + Shift + T"
    assert A.describe("launch:chromium", {"chromium": "Web Browser"}) == "Open Web Browser"
    assert A.describe("key:KEY_KPENTER") == "Key: Kpenter"


def test_export_import_and_free_name(tmp_path):
    v = store.system_values()
    v.bindings["y"] = "copy"
    store.write_profile("default", v)
    out = tmp_path / "x.conf"
    store.export_profile("default", str(out))
    assert "y = copy" in out.read_text()
    name = store.free_name("default")
    assert name == "default 2"
    assert store.import_profile(str(out), name) == 1
    assert store.read_profile(name)[1] == {"y": "copy"}
    assert store.free_name("../evil!") == "evil"


# ---- Controls audit 2026-11-17 (controls-audit-2026-11-17/REPORT.md)
def test_removed_combination_is_gone_during_the_trial():   # H01
    before = store.system_values()
    before.bindings["select+a"] = "click_right"
    store.write_profile("default", before)
    after = before.copy()
    del after.bindings["select+a"]
    store.start_trial(after, now=1000)
    assert "select+a" not in config.load_layers(now=1001).bindings
    assert config.load_layers(now=1016).bindings["select+a"] == "click_right"   # undone


def test_switching_to_a_profile_without_a_combination_previews_it_right():   # H01
    old = store.system_values()
    old.bindings["a+b"] = "copy"
    store.write_profile("default", old)
    store.write_profile("Clean", store.system_values())
    store.start_trial(store.profile_values("Clean"), now=1000, name="Clean")
    assert "a+b" not in config.load_layers(now=1001).bindings


def test_saving_keeps_the_profiles_own_value_under_a_boot_lock():   # M03
    own = store.system_values()
    own.bindings["y"] = "copy"
    store.write_profile("default", own)
    open(config.BOOT, "w").write("[desktop]\ny = paste\n")
    shown, cfg = store.effective()
    assert shown.bindings["y"] == "paste" and "desktop.y" in cfg.locked
    shown.settings["scroll_speed"] = 12
    store.write_profile(store.active(), shown)
    store.start_trial(shown, now=1000)
    assert "y = copy" in open(config.trial_path()).read()
    os.unlink(config.BOOT)
    after, _ = store.effective()
    assert after.bindings["y"] == "copy" and after.settings["scroll_speed"] == 12


def test_macro_users_and_rename_cover_every_profile_and_the_boot_file():   # M05
    from rg35xxh_inputd import macros
    macros.save("Shared", [("key", "KEY_A")])
    v = store.system_values()
    v.bindings["y"] = "macro:Shared"
    v.bindings["select+a"] = "macro:Shared"
    store.write_profile("default", v)
    store.write_profile("Other", v)
    assert sorted(store.macro_users("Shared")) == [("Other", "select+a"), ("Other", "y"),
                                                   ("default", "select+a"), ("default", "y")]
    store.rename_macro_refs("Shared", "Renamed")
    assert store.macro_users("Shared") == []
    assert store.read_profile("Other")[1]["select+a"] == "macro:Renamed"
    open(config.BOOT, "w").write("[desktop]\nx = macro:Renamed\n")
    assert ("boot file", "x") in store.macro_users("Renamed")


def test_failed_trial_write_frees_the_app(monkeypatch):   # M04
    import ast
    from types import SimpleNamespace
    src = os.path.join(HERE, "..", "handtop_controls", "app.py")
    tree = ast.parse(open(src).read())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "App")
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "trial")
    ns = {"store": store}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), src, "exec"), ns)
    errors, cancelled = [], []

    def full(*_):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(store, "cancel", lambda: cancelled.append(1))
    app = SimpleNamespace(busy=False, _trial_run=full, _error=lambda *a: errors.append(a),
                          refresh=lambda: None, _warn=lambda p: True)
    ns["trial"](app, store.system_values())
    assert app.busy is False and errors and cancelled


def test_atomic_write_leaves_no_temp_file_on_failure(monkeypatch, tmp_path):
    p = str(tmp_path / "x.conf")
    monkeypatch.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError(28, "full")))
    with pytest.raises(OSError):
        store._write_atomic(p, "x")
    assert not os.path.exists(p + ".tmp")


# ---------------------------------------------------------------- auto-switch per app
def test_link_moves_an_app_and_the_daemon_reads_it():
    store.new_profile("games")
    store.link_app("retroarch", "games")
    store.link_app("Thunar", "default")
    store.link_app("RetroArch", "default")         # same app in another letter case: moved, not doubled
    assert store.links() == {"Thunar": "default", "RetroArch": "default"}
    assert store.apps_of("default") == ["RetroArch", "Thunar"] and store.linked_to("thunar") == "default"
    assert config.linked_profile(config.read_links(), "retroarch") == "default"
    store.unlink_app("Thunar")
    assert store.links() == {"RetroArch": "default"}
    with pytest.raises(ValueError):
        store.link_app("rg35xxh-controls", "games")    # Controls edits the hand-picked profile
    with pytest.raises(ValueError):
        store.link_app("foot", "../x")


def test_rename_and_delete_carry_the_links():
    store.new_profile("games")
    store.link_app("retroarch", "games")
    store.link_app("foot", "default")
    assert store.rename_profile("games", "retro")
    assert store.links() == {"retroarch": "retro", "foot": "default"}
    assert store.delete_profile("retro")
    assert store.links() == {"foot": "default"}


def test_open_windows_from_the_daemon(dirs):
    assert store.open_windows() == (False, [])
    (dirs / "run" / store.WINDOWS_FILE).write_text(
        '{"windows": [["foot", "foot"], ["Thunar", "Home"], ["foot", "second"], ["rg35xxh-controls", "Controls"],'
        ' [3, "bad"], "bad"], "focused": "foot", "auto": null, "connected": true}')
    assert store.open_windows() == (True, [("foot", "foot"), ("Thunar", "Home")])
    (dirs / "run" / store.WINDOWS_FILE).write_text("not json")
    assert store.open_windows() == (False, [])


def test_window_ids_prefer_startup_wm_class(monkeypatch, tmp_path):
    from handtop_controls import actions as A
    apps = tmp_path / "apps"
    apps.mkdir()
    (apps / "thunar.desktop").write_text("[Desktop Entry]\nType=Application\nName=File Manager\n")
    (apps / "game.desktop").write_text("[Desktop Entry]\nType=Application\nName=Game\nStartupWMClass=GameWin\n")
    (apps / "hidden.desktop").write_text("[Desktop Entry]\nType=Application\nName=H\nNoDisplay=true\n")
    monkeypatch.setattr(A, "APP_DIRS", [str(apps)])
    assert A.window_ids() == [("thunar", "File Manager"), ("GameWin", "Game")]
    assert A.apps() == [("thunar", "File Manager"), ("game", "Game")]


# ------------------------------------------------------------------ profiles written by v0.6.5
OLD = "# Handtop controls profile (Controls app)\n[settings]\n"


def _roles(v):
    return v.settings["stick_left"], v.settings["stick_right"]


def _profile(text, name="default"):
    Path(config.profile_path(name)).parent.mkdir(parents=True, exist_ok=True)
    Path(config.profile_path(name)).write_text(text)


@pytest.mark.parametrize("system", ["now", "v0.6.5"])     # an edited system file stays the old one
def test_a_swapped_profile_stays_swapped(dirs, system):
    if system == "v0.6.5":
        Path(config.SYSTEM).write_text((Path(HERE) / "fixtures" / "input-v0.6.5.conf").read_text())
    _profile(OLD + "deadzone = 0.2\nswap_sticks = yes\n")
    before = Path(config.profile_path("default")).read_text()
    v, cfg = store.effective()
    assert _roles(v) == ("scroll", "pointer")
    assert v.settings["deadzone"] == v.settings["deadzone_right"] == 0.2
    assert Path(config.profile_path("default")).read_text() == before      # reading changes nothing
    v.settings["scroll_speed"] = 12.0                                      # any change saves it anew
    store.write_profile("default", v)
    text = Path(config.profile_path("default")).read_text()
    assert "swap_sticks = yes" in text and "deadzone = 0.2" in text and "deadzone_right" not in text
    assert _roles(store.effective()[0]) == ("scroll", "pointer")
    v.settings.update(stick_left="pointer", stick_right="scroll")
    store.write_profile("default", v)
    assert "stick" not in Path(config.profile_path("default")).read_text()
    assert _roles(store.effective()[0]) == ("pointer", "scroll")


@pytest.mark.parametrize("left,right,dz_left,dz_right", [
    ("pointer", "scroll", 0.12, 0.12), ("scroll", "pointer", 0.12, 0.3), ("wasd", "pointer", 0.3, 0.12),
    ("off", "scroll", 0.3, 0.3), ("pointer", "pointer", 0.25, 0.2), ("actions", "arrows", 0.12, 0.12),
])
@pytest.mark.parametrize("system", ["", "[settings]\nswap_sticks = yes\ndeadzone = 0.3\n",
                                    "[settings]\nstick_left = off\ndeadzone_right = 0.25\n"])
def test_roles_and_dead_zones_read_back_as_saved(left, right, dz_left, dz_right, system):
    if system:
        Path(config.SYSTEM).write_text(system)
    v = store.system_values()
    v.settings.update(stick_left=left, stick_right=right, deadzone=dz_left, deadzone_right=dz_right)
    v.bindings["ls_up"] = "copy"
    store.write_profile("default", v)
    assert dict(store.profile_values("default").settings) == dict(v.settings)
    assert store.profile_values("default").bindings["ls_up"] == "copy"
    store.start_trial(v)
    assert config.load_layers().settings["stick_left"] == left
    assert config.load_layers().settings["deadzone_right"] == dz_right


def test_boot_file_swap_locks_both_roles_and_stays_out_of_the_profile():
    _profile(OLD + "stick_left = wasd\n")
    Path(config.BOOT).write_text("[settings]\nswap_sticks = yes\n")
    v, cfg = store.effective()
    assert _roles(v) == ("scroll", "pointer")
    assert {"settings.stick_left", "settings.stick_right"} <= cfg.locked
    assert cfg.lock_lines["settings.stick_right"] == "swap_sticks"
    v.settings["scroll_speed"] = 5.0
    store.write_profile("default", v)
    text = Path(config.profile_path("default")).read_text()
    assert "stick_left = wasd" in text and "swap_sticks" not in text


def test_an_old_export_imports_swapped(tmp_path):
    f = tmp_path / "old.conf"
    f.write_text("[settings]\nswap_sticks = yes\n[desktop]\ny = copy\n")
    store.import_profile(str(f), "Old")
    assert _roles(store.profile_values("Old")) == ("scroll", "pointer")


def test_swap_button_trades_jobs_and_own_actions_but_not_dead_zones():
    from handtop_controls import actions
    v = store.system_values()
    v.settings.update(stick_right="actions", deadzone_right=0.3)
    v.bindings["rs_up"] = "copy"
    s = actions.swap_sticks(v)
    assert _roles(s) == ("actions", "pointer") and s.bindings["ls_up"] == "copy" and s.bindings["rs_up"] == "none"
    assert s.settings["deadzone_right"] == 0.3
    assert list(actions.swap_sticks(s).items()) == list(v.items())
    assert store.needs_trial("settings", "stick_left") and store.needs_trial("settings", "deadzone_right")


def test_scroll_hint_follows_the_roles():
    from handtop_controls import actions
    v = store.system_values()
    hint = actions.scroll_hint
    assert "right stick" in hint(v, 2)
    assert "left stick" in hint(actions.swap_sticks(v), 2)
    v.settings["stick_right"] = "pointer"
    assert "no stick" in hint(v, 2)
    v.bindings["y"] = "scroll_modifier"
    assert hint(v, 1).startswith("hold Y and use the stick") and "D-pad" in hint(v, 0)


def _sticks(monkeypatch, count):
    model = config.device_profile.current()._replace(has_sticks=bool(count), sticks=count)
    monkeypatch.setattr(config.device_profile, "current", lambda: model)


def test_stick_only_click_keeps_a_click_for_the_old_reader(tmp_path):
    from rg35xxh_inputd.core import Core
    v = store.system_values()
    v.settings["stick_right"] = "actions"
    v.bindings.update(a="key:KEY_Z", rs_up="click_left")
    store.start_trial(v)
    trial = config._read(config.trial_path())
    assert trial.get("desktop", "a") == "click_left"  # a running older daemon knows no stick directions
    store.keep(v)
    store.export_profile("default", tmp_path / "out.conf")
    store.import_profile(tmp_path / "out.conf", "Other")
    store.link_app("reader", "Other")
    for name in ("default", "Other"):
        cp = config._read(config.profile_path(name))
        assert cp.get("desktop", "a") == "click_left"
        cfg = config.load_layers(profile=name)
        c = Core(cfg.settings, cfg.bindings)
        assert c.button("a", True, 0) == [("key", "KEY_Z", True)]
        c.button("a", False, 0.1)
        c.axis("ry", -1, 0.2)
        assert ("mouse", "left", True) in c.tick(0.2)
        c.axis("ry", 0, 0.3)
        assert ("mouse", "left", False) in c.tick(0.3)


@pytest.mark.parametrize("sticks,button", [(2, "ls_up"), (1, "rs_up"), (1, "r3"), (0, "l3"),
                                           (0, "l3+a"), (1, "y+r3")])
def test_only_reachable_clicks_count(monkeypatch, sticks, button):
    _sticks(monkeypatch, sticks)
    v = store.system_values()
    v.settings["stick_right"] = "actions"
    v.bindings.update({"a": "none", button: "click_left"})
    assert any("left click" in p for p in store.problems(v))
    v.bindings["select+a"] = "click_left"
    assert not any("left click" in p for p in store.problems(v))


def test_boot_lines_apply_before_warning_and_linking():
    store.link_app("Reader", "default")
    _profile("[desktop]\na = none\nls_up = click_left\n[settings]\nstick_left = actions\n", "Other")
    v = store.profile_values("Other")
    Path(config.BOOT).write_text("[settings]\nstick_left = off\n[desktop]\nup = none\n")
    warnings = store.problems(v)
    assert any("pointer" in p for p in warnings) and any("left click" in p for p in warnings)
    with pytest.raises(ValueError, match="left click"):
        store.link_app("reader", "Other")
    assert store.links() == {"Reader": "default"}
    Path(config.BOOT).write_text("[desktop]\nb = click_left\n")
    assert store.problems(v) == []
    store.link_app("reader", "Other")
    assert store.linked_to("Reader") == "Other"


def test_single_stick_keep_matches_the_trial(monkeypatch):
    _sticks(monkeypatch, 1)
    _profile(OLD + "stick_left = wasd\nstick_right = pointer\n")
    v, _ = store.effective()
    v.settings["stick_left"] = "scroll"
    store.start_trial(v)
    assert config.load_layers().settings["stick_left"] == "scroll"
    store.keep(v)
    assert _roles(store.effective()[0]) == ("scroll", "pointer")
    assert "swap_sticks" not in Path(config.profile_path("default")).read_text()


@pytest.mark.parametrize("sticks", [0, 1])
@pytest.mark.parametrize("other", ["", "stick_left = scroll\nstick_right = pointer\n"])
def test_legacy_swap_survives_unrelated_edits(monkeypatch, tmp_path, sticks, other):
    _sticks(monkeypatch, sticks)
    _profile(OLD + "swap_sticks = yes\n" + other)
    v, _ = store.effective()
    assert _roles(v) == config.NOT_SWAPPED
    v.settings["scroll_speed"] = 12
    store.write_profile("default", v)
    store.new_profile("Copy", copy_from="default")
    store.export_profile("Copy", tmp_path / "out.conf")
    store.import_profile(tmp_path / "out.conf", "Imported")
    _sticks(monkeypatch, 2)
    for name in ("default", "Copy", "Imported"):
        assert _roles(store.profile_values(name)) == config.SWAPPED


def test_swap_lock_covers_directions_and_trial_uses_boot_binding():
    from handtop_controls import actions
    _profile(OLD + "stick_left = actions\nstick_right = pointer\n[desktop]\na = none\nls_up = click_left\n")
    Path(config.BOOT).write_text("[desktop]\nrs_up = key:KEY_Z\n")
    v, cfg = store.effective()
    assert actions.swap_lock(cfg.locked) == ("desktop", "rs_up")
    assert actions.swap_lock({"settings.stick_right"}) == ("settings", "stick_right")
    assert actions.swap_lock({"settings.deadzone", "desktop.y"}) is None
    assert any("left click" in p for p in store.problems(actions.swap_sticks(v)))
    assert store.profile_values("default").bindings["ls_up"] == "click_left"


@pytest.mark.parametrize("sticks", [0, 1, 2])
def test_scroll_warning_and_hint_require_a_holdable_button(monkeypatch, sticks):
    from handtop_controls import actions
    _sticks(monkeypatch, sticks)
    assert actions.button_actions("y", sticks).count(actions.SCROLL_MODIFIER) == 1
    v = store.system_values()
    v.settings["stick_right"] = "wasd"
    v.bindings.update({"y": "scroll_modifier", "y+a": "copy", "rs_up": "scroll_modifier"})
    assert any("scroll" in p for p in store.problems(v))
    assert "hold Y" not in actions.scroll_hint(v, sticks)
    v.bindings["select+b"] = "scroll_modifier"
    assert store.problems(v) == []
    assert "Select + B" in actions.scroll_hint(v, sticks)
    v.bindings["x"] = "scroll_modifier"
    assert "hold X" in actions.scroll_hint(v, sticks)


def test_scroll_hint_requires_a_stick_or_usable_dpad(monkeypatch):
    from handtop_controls import actions
    _sticks(monkeypatch, 1)
    v = store.system_values()
    v.settings["stick_left"] = "arrows"
    v.bindings.update(up="none", down="none", left="none", right="none")
    assert "hold Y" not in actions.scroll_hint(v, 1)
    assert any("scroll" in p for p in store.problems(v))
    v.settings["stick_left"] = "pointer"
    assert "hold Y and use the stick" in actions.scroll_hint(v, 1)
    assert store.problems(v) == []


def test_legacy_click_avoids_a_boot_locked_button():
    Path(config.BOOT).write_text("[desktop]\na = none\n")
    v, _ = store.effective()
    v.settings["stick_right"] = "actions"
    v.bindings["rs_up"] = "click_left"
    store.write_profile("default", v)
    cp = config._read(config.profile_path("default"))
    assert cp.get("desktop", "b", fallback=None) == "click_left"
    assert store.effective()[0].bindings["b"] == "click_right"


@pytest.mark.parametrize("sticks,button", [(2, "r3"), (1, "f")])
def test_legacy_click_uses_a_present_button_when_the_boot_file_binds_the_others(monkeypatch, sticks, button):
    _sticks(monkeypatch, sticks)
    locked = "a b x y l1 r1 l2 r2 select start l3".split()
    Path(config.BOOT).write_text("[desktop]\n" + "".join(f"{k} = none\n" for k in locked))
    v, _ = store.effective()
    v.settings["stick_left"] = "actions"
    v.bindings["ls_up"] = "click_left"
    store.write_profile("default", v)
    cp = config._read(config.profile_path("default"))
    assert cp.get("desktop", button, fallback=None) == "click_left"
    assert store.effective()[0].bindings[button] == v.bindings[button]


def test_trial_drops_a_system_combo_that_prevents_holding_y(monkeypatch):
    _sticks(monkeypatch, 1)
    Path(config.SYSTEM).write_text("[desktop]\ny+a = copy\n")
    v = store.system_values()
    del v.bindings["y+a"]
    assert store.problems(v) == []
    store.start_trial(v)
    assert "y+a" not in config.load_layers().bindings
    store.keep(v)
    assert "y+a" not in config.load_layers().bindings
