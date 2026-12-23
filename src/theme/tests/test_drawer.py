"""Drawer launcher and the stock 24-entry layout at 720 x 720."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from handtop_theme import builtin, render, theme

REPO = Path(__file__).resolve().parents[3]
DRAWER = REPO / "overlay/usr/local/bin/rg35xxh-drawer"
FOUR_COLUMNS = {"handtop-glass", "handtop-high-contrast", "handtop-pocket"}
# The stock English app names, including those provided by desktop packages.
CAPTIONS = (
    "Archive Manager", "Bluetooth Manager", "Code Editor", "Controls", "Date & time",
    "Display", "Doom", "Enable SSH", "External Controller", "File Manager",
    "Image Viewer", "Moonlight", "Music", "PDF Viewer", "Re-center sticks", "Reporter",
    "System Monitor", "Tailscale login", "Terminal", "Text Editor", "Theme", "Update",
    "Videos", "Web Browser",
)


@pytest.fixture
def launch(tmp_path):
    dash = shutil.which("dash")
    if not dash:
        pytest.skip("dash required")
    commands = tmp_path / "bin"
    commands.mkdir()
    (commands / "python3").symlink_to(sys.executable)
    for name, body in {"pgrep": "exit 1", "nwg-drawer": 'printf "%s\\n" "$@"'}.items():
        command = commands / name
        command.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        command.chmod(0o755)
    profile = tmp_path / "handtop_profile"
    profile.mkdir()
    (profile / "__init__.py").touch()
    rendered = tmp_path / "state/rg35xxh/theme"
    rendered.mkdir(parents=True)
    env = {
        **os.environ,
        "PATH": str(commands) + os.pathsep + os.environ["PATH"],
        "PYTHONPATH": str(tmp_path),
        "PYTHONDONTWRITEBYTECODE": "1",
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "DISPLAY": "",
        "WAYLAND_DISPLAY": "",
    }

    def run(css, width=720):
        (rendered / "nwg-drawer.css").write_text(css, encoding="utf-8")
        (profile / "display.py").write_text(f"def internal_size(): return ({width}, 720)\n", encoding="utf-8")
        result = subprocess.run([dash, str(DRAWER)], env=env, capture_output=True, text=True,
                             check=True, timeout=10)
        args = result.stdout.splitlines()
        assert (tmp_path / "config/nwg-drawer/handtop.css").read_text(encoding="utf-8") == css
        return int(args[args.index("-c") + 1]), result.stderr

    return run


@pytest.fixture(params=builtin.IDS, ids=str)
def drawer_theme(builtins, request):
    t = theme.load(os.path.join(builtins, request.param), builtins)
    assert not t.errors
    return t


def test_columns_without_a_display(drawer_theme, launch):
    expected = 4 if drawer_theme.id in FOUR_COLUMNS else 5
    assert launch(render.drawer_css(drawer_theme, 720)) == (expected, "")


@pytest.mark.parametrize("width,columns", [(480, 3), (640, 4), (800, 5), (1280, 8)])
def test_columns_for_other_widths(width, columns, launch):
    assert launch("/* stylesheet */\n/* Handtop drawer cell width: 140 px */\n", width) == (columns, "")


@pytest.mark.parametrize("header", ["", "many", "100"])
def test_missing_or_invalid_geometry_logs_fallback(launch, header):
    css = f"/* stylesheet */\n/* Handtop drawer cell width: {header} px */\n"
    columns, error = launch(css)
    assert columns == 4
    assert "no valid cell width" in error and "using 4 columns" in error
    assert launch(css, 640) == (4, "")


@pytest.fixture(scope="module")
def gtk(builtins):
    if not os.environ.get("DISPLAY"):
        pytest.skip("GTK 3 display required (run with xvfb-run)")
    gi = pytest.importorskip("gi")
    try:
        gi.require_versions({"Gdk": "3.0", "GdkPixbuf": "2.0", "Gtk": "3.0"})
    except ValueError as error:
        pytest.skip(str(error))
    from gi.repository import Gdk, GdkPixbuf, Gtk

    if not Gtk.init_check()[0]:
        pytest.skip("GTK 3 display required (run with xvfb-run)")
    # Register the bundled fonts with Fontconfig for this process, as applying a theme
    # would on a device. Avoid writing to the user's font directories or font cache.
    fontconfig = ctypes.CDLL("libfontconfig.so.1")
    add_font = fontconfig.FcConfigAppFontAddFile
    add_font.argtypes = (ctypes.c_void_p, ctypes.c_char_p)
    add_font.restype = ctypes.c_int
    for path in Path(builtins).glob("*/fonts/ui.*"):
        assert add_font(None, os.fsencode(path))
    return Gdk, GdkPixbuf, Gtk


def test_last_row_fits(drawer_theme, launch, gtk):
    # Mirror nwg-drawer v0.7.5's FlowBox, scrolled viewport and the surrounding
    # controls for Handtop's -nofs -nocats -closebtn right invocation.
    Gdk, GdkPixbuf, Gtk = gtk
    t = drawer_theme
    css = render.drawer_css(t, 720)
    columns, _ = launch(css)
    settings = Gtk.Settings.get_default()
    screen = Gdk.Screen.get_default()
    properties = {
        "gtk-theme-name": t.gtk["theme"],
        "gtk-application-prefer-dark-theme": t.gtk["color_scheme"] == "prefer-dark",
        "gtk-font-name": f"{t.fonts['ui']} 9",
        "gtk-xft-dpi": round(96 * 1024 * t.fonts["scale"]),
    }
    saved = {key: settings.get_property(key) for key in properties}
    for key, value in properties.items():
        settings.set_property(key, value)
    providers = []
    for stylesheet, priority in ((css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION),
                                 (render.gtk_css(t), Gtk.STYLE_PROVIDER_PRIORITY_USER)):
        provider = Gtk.CssProvider()
        provider.load_from_data(stylesheet.encode())
        Gtk.StyleContext.add_provider_for_screen(screen, provider, priority)
        providers.append(provider)

    window = Gtk.OffscreenWindow()
    try:
        window.set_size_request(720, 720)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        window.add(outer)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        close.set_name("close-button")
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.set_halign(Gtk.Align.END)
        outer.pack_start(close, False, False, 10)

        search = Gtk.SearchEntry()
        search.set_max_width_chars(30)
        search.set_halign(Gtk.Align.CENTER)
        outer.pack_start(search, False, False, 10)

        results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        scroll = Gtk.ScrolledWindow()
        scroll.add(results)
        outer.pack_start(scroll, True, True, 10)
        status = Gtk.Label(label=f"{len(CAPTIONS)} results")
        status.set_name("status-label")
        outer.pack_start(status, False, False, 10)
        grid = Gtk.FlowBox(homogeneous=True, min_children_per_line=columns,
                           max_children_per_line=columns, row_spacing=4, column_spacing=4,
                           selection_mode=Gtk.SelectionMode.NONE, halign=Gtk.Align.CENTER)
        results.pack_start(grid, False, False, 0)
        results.pack_start(Gtk.Box(height_request=20), True, True, 0)

        pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 56, 56)
        for caption in CAPTIONS:
            if len(caption.encode("utf-8")) > 20:
                caption = caption[:17] + "\u2026"
            icon = Gtk.Image.new_from_pixbuf(pixbuf)
            button = Gtk.Button(label=caption, image=icon, image_position=Gtk.PositionType.TOP,
                                always_show_image=True)
            grid.add(button)
            button.get_parent().set_can_focus(False)
        window.show_all()
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)

        assert window.get_size() == (720, 720)
        viewport = scroll.get_child()
        assert grid.get_preferred_width().minimum_width <= viewport.get_allocated_width()
        last = grid.get_child_at_index(len(CAPTIONS) - 1)
        _, y = last.translate_coordinates(viewport, 0, 0)
        assert y + last.get_allocated_height() <= viewport.get_allocated_height()
    finally:
        window.destroy()
        for provider in providers:
            Gtk.StyleContext.remove_provider_for_screen(screen, provider)
        for key, value in saved.items():
            settings.set_property(key, value)
