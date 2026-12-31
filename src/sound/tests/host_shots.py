"""Screenshots of Sound with made-up states, in every built-in theme, under Xvfb without root:

  PYTHONPATH=src/sound:src/theme GDK_BACKEND=x11 GSETTINGS_BACKEND=memory \\
    xvfb-run -a python3 src/sound/tests/host_shots.py OUTPUT_FOLDER

THEMES, SIZES and SHOTS narrow a run."""
import os
from pathlib import Path
import sys
import tempfile
import time


def run(dest, scratch):
    os.environ.update(XDG_STATE_HOME=scratch, XDG_CONFIG_HOME=scratch, XDG_DATA_HOME=scratch)
    from handtop_theme import builtin, render, theme
    repo = Path(__file__).resolve().parents[3]
    themes = os.path.join(scratch, "builtins")
    builtin.assemble(repo, themes)
    fonts = Path(scratch) / "fonts"
    fonts.mkdir()
    for path in Path(themes).glob("*/fonts"):
        (fonts / path.parent.name).symlink_to(path)
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk
    from handtop_sound import app

    def widgets(widget):
        yield widget
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                yield from widgets(child)

    def settle(seconds=0.4):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.002)

    screen, settings = Gdk.Screen.get_default(), Gtk.Settings.get_default()
    for tid in os.environ.get("THEMES", "").split() or builtin.IDS:
        t = theme.load(os.path.join(themes, tid), themes)
        rendered = render.render(t, os.path.join(scratch, "rg35xxh", "theme"))
        settings.props.gtk_theme_name = t.gtk["theme"]
        settings.props.gtk_application_prefer_dark_theme = (t.gtk["color_scheme"] == "prefer-dark"
                                                           and t.gtk["theme"] == "Adwaita")
        settings.props.gtk_font_name = t.fonts["ui"] + " 9"
        settings.props.gtk_xft_dpi = int(96 * 1024 * t.fonts["scale"])
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(rendered, "gtk.css"))
        Gtk.StyleContext.add_provider_for_screen(screen, css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        for size in os.environ.get("SIZES", "640x420 720x660").split():
            width, height = map(int, size.split("x"))
            app.initial_size = lambda: (width, height)
            for shot in os.environ.get("SHOTS", "display:output call:output many:output headset:microphone "
                                       "usb:microphone display:microphone many:apps alone:apps").split():
                state, page = shot.split(":")
                window = app.App(app.sample(state))
                window.tabs.set_current_page(("output", "microphone", "apps").index(page))
                settle()
                name = f"{tid}-{size}-{state}-{page}"
                assert tuple(window.window.get_size()) == (width, height), (name, window.window.get_size())
                scrolls = [w for w in widgets(window.window) if isinstance(w, Gtk.ScrolledWindow) and w.get_mapped()]
                for part in ("", "-end"):
                    if part:
                        view = scrolls[0].get_vadjustment()
                        if view.get_upper() <= view.get_page_size():
                            break
                        view.set_value(view.get_upper())
                        settle(0.2)
                    image = Gdk.pixbuf_get_from_window(window.window.get_window(), 0, 0, width, height)
                    image.savev(str(dest / f"{name}{part}.png"), "png", [], [])
                for w in widgets(window.window):
                    if w.get_mapped() and isinstance(w, (Gtk.Button, Gtk.Scale, Gtk.Switch)):
                        x, _y = w.translate_coordinates(window.window, 0, 0)
                        assert 0 <= x and x + w.get_allocated_width() <= width, (name, w)
                window.window.destroy()
                settle(0.05)
        Gtk.StyleContext.remove_provider_for_screen(screen, css)


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        run(target, folder)
