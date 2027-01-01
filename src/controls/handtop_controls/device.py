"""Device capabilities used by Controls."""
import logging
import sys

sys.path.append("/usr/local/lib/handtop-profile")


def capabilities():
    """Return model ID, stick count, stick clicks and lid support from the selected profile."""
    try:
        from handtop_profile import load
    except ImportError:
        logging.getLogger(__name__).warning("Controls: profile helper unavailable; using RG35XX H controls")
        return "rg35xx-h", 2, True, False

    profile = load()
    if profile is None:
        return "rg35xx-h", 2, True, False
    return (profile.id, profile.get("input.sticks", 2), profile.get("input.l3_r3", True),
            profile.get("input.lid", False))


def stick_lights():
    """Whether the model has coloured lights around its sticks."""
    try:
        from handtop_profile import load
    except ImportError:
        return False
    profile = load()
    return profile is not None and profile.get("outputs.rgb_leds", False) is True


def initial_size():
    """(width, height) for a new main window: the internal screen less the taskbar. labwc maximizes
    normal windows only after they map, so without this the window shows at its small natural size
    first. 640x440 on the RG35XX H, the size these apps always opened at."""
    try:
        from gi.repository import Gdk
        if "/usr/local/lib/handtop-profile" not in sys.path:
            sys.path.append("/usr/local/lib/handtop-profile")
        from handtop_profile.display import internal_output
        name = internal_output()
        display = Gdk.Display.get_default()
        screen = display.get_default_screen()
        for i in range(display.get_n_monitors()):
            if screen.get_monitor_plug_name(i) == name:
                geometry = display.get_monitor(i).get_geometry()
                return geometry.width, max(1, geometry.height - 40)
    except Exception:  # noqa: BLE001 - a window size is never worth failing to open the app
        pass
    return 640, 440
