"""What the handheld is doing right now, in a few lines at the top of a problem report's logs.

Only finite values: kinds, numbers, on / off, and USB IDs. Never a name: no device, network, display or
file name, no address. Every line still goes through redact_line. Each part is read by itself, so one
that fails is left out. A new feature adds its line here (docs/apps/reporter.md, "With every release")."""

import glob
import importlib
import json
import os
import re
import sys
import time
from pathlib import Path

from . import _profile_tools

_SYS, _PROC = Path("/sys"), Path("/proc")
_STICK_LIGHTS = Path("/var/lib/handtop/stick-lights")
_BLUETOOTH_LIBRARY = "/usr/local/lib/handtop-bluetooth"
# Modules Handtop adds to ROCKNIX's kernel and that something depends on: missing ones explain a lot.
_MODULES = ("btusb", "rfcomm", "uhid", "sunxi_cedrus", "rocknix_singleadc_joypad", "snd_soc_sunxi_ahub",
            "handtop_hdmi_5v")
_WORD = re.compile(r"[a-z0-9][a-z0-9._-]{0,31}")


def _read(path, default=None):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return default


def _runtime(name):
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / name


def _config(name):
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "rg35xxh" / name


def _word(value, default="unknown"):
    return value if isinstance(value, str) and _WORD.fullmatch(value) else default


def _system(_command):
    up = int(float(_read(_PROC / "uptime").split()[0]) // 60)
    slept = _read(_SYS / "power/suspend_stats/success", "0")
    failed = _read(_SYS / "power/suspend_stats/fail", "0")
    line = f"up {up // 60} h {up % 60} min, slept {int(slept)} time{'' if int(slept) == 1 else 's'}"
    if int(failed):
        line += f" ({int(failed)} failed)"
    return f"{line}, kernel {os.uname().release}"


def _room(_command):
    memory = dict(re.findall(r"^(MemTotal|MemAvailable):\s+([0-9]+) kB$", _read(_PROC / "meminfo"), re.M))
    card = os.statvfs("/")
    return (f"memory {int(memory['MemAvailable']) // 1024} of {int(memory['MemTotal']) // 1024} MB free, "
            f"card {card.f_bavail * card.f_frsize // 10 ** 6} MB free")


def _battery(_command):
    supply = _SYS / "class/power_supply"
    charger = _read(supply / "axp20x-usb/online")
    return (f"battery {int(_read(supply / 'battery/capacity'))} %, "
            f"{_read(supply / 'battery/status').lower()}, charger {'in' if charger == '1' else 'out'}")


def _screens(command):
    parts = []
    for output in json.loads(command(["wlr-randr", "--json"])):
        name = output["name"]
        if not re.fullmatch(r"(?:DSI|HDMI-A|eDP|DP)-[0-9]{1,2}", name):
            continue
        mode = next((m for m in output.get("modes", []) if m.get("current")), None)
        text = (f"{name} {mode['width']}x{mode['height']} {round(mode['refresh'])} Hz" if output.get("enabled") and mode
                else f"{name} off")
        if name.startswith("HDMI") and not output.get("make") and not output.get("model"):
            text += " (display not identified)"
        parts.append(text)
    layout = _word(_read(_config("display-mode"), "none"))
    return "screens: " + ", ".join(parts) + f"; layout {layout}"


def _sound(command):
    kind, muted, level = (_read(_runtime("handtop-sound-now")) or "unknown 0 0").split()
    settings = command(["wpctl", "settings"]) or ""
    on = {name for name in ("handtop.mono", "handtop.one-speaker")
          if re.search(rf"^- Name: {re.escape(name)}$(?:\n\s.*)*?\n\s+Value: true", settings, re.M)}
    line = f"sound: {_word(kind)}, " + ("muted" if muted == "1" else f"volume step {int(level)} of 3")
    return line + "".join(f", {name.removeprefix('handtop.')}" for name in sorted(on))


def _usb_id(path):
    """The USB ID above a device in /sys, "0bda:a729"."""
    for folder in (path, *path.parents):
        vendor, product = _read(folder / "idVendor"), _read(folder / "idProduct")
        if vendor and product and re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{4}", f"{vendor}:{product}"):
            return f"{vendor}:{product}"
    return "unknown"


def _bluetooth(_command):
    if _BLUETOOTH_LIBRARY not in sys.path:
        sys.path.append(_BLUETOOTH_LIBRARY)
    bt = importlib.import_module("handtop_bluetooth")
    known, parts = bt.objects(), []
    for name, kind in bt.adapters().items():
        info = known.get(f"/org/bluez/{name}", {}).get("org.bluez.Adapter1", {})
        what = "built-in" if kind == bt.BUILT_IN else "USB " + _usb_id(Path(f"{bt.SYSFS}/{name}/device").resolve())
        parts.append(f"{what} {'on' if info.get('Powered') else 'off'} ({name})")
    line = "Bluetooth: " + (", ".join(parts) or "no adapter")
    devices = [o["org.bluez.Device1"] for o in known.values() if "org.bluez.Device1" in o]
    connected = sorted(_word(d.get("Icon"), "device") for d in devices if d.get("Connected"))
    return line + f"; {sum(bool(d.get('Paired')) for d in devices)} paired, connected: {', '.join(connected) or 'none'}"


def _usb(_command):
    found = []
    for folder in sorted((_SYS / "bus/usb/devices").glob("*-*")):
        if ":" in folder.name or not (folder / "idVendor").exists():
            continue
        drivers = sorted({_word(os.path.basename(os.path.realpath(d)).lower()) for d in glob.glob(f"{folder}/*:*/driver")})
        found.append(f"{_usb_id(folder)} ({', '.join(drivers) or 'no driver'})")
    return "USB devices: " + (", ".join(found) or "none")


def _controller(_command):
    mode = ("Bluetooth" if _runtime("rg35xxh-bt-mode").exists() else
            "USB cable" if _runtime("rg35xxh-wired-mode").exists() else "off")
    saved = dict(re.findall(r"^\s*(power|xbox-bt|adapter)\s*=\s*(\S+)\s*$", _read(_config("external-controller"), ""), re.M))
    adapter = "built-in" if saved.get("adapter", "built-in") == "built-in" else "USB"
    return (f"External Controller: {mode}; better compatibility {'on' if saved.get('xbox-bt') == 'classic' else 'off'}, "
            f"battery saver {'on' if saved.get('power') == 'saver' else 'off'}, adapter {adapter}")


def _stick_lights(_command):
    """Only on a model that has them. Whether the lights answer can't be known: nothing is read back."""
    found = list((_SYS / "class/leds").glob("*:kbd_backlight/brightness"))
    if not found:
        return None
    match = re.fullmatch(r"(on|off) ([a-z-]{1,20}) ([0-9]{1,3}) ([0-9]{1,3}) ([0-9a-f]{6}) ([0-9a-f]{6}) (red|plain)",
                         _read(_STICK_LIGHTS, ""))
    chosen = (f"{match[1]}, {match[2]}, speed {match[3]}, {match[4]} %, {match[5]} {match[6]}, "
              f"red on low battery {'on' if match[7] == 'red' else 'off'}" if match else "never set")
    low = ", battery low" if Path("/run/handtop-stick-lights-low").exists() else ""
    return f"stick lights: {chosen}; power {'on' if _read(found[0]) != '0' else 'off'}{low}"


def _settings(_command):
    theme = _word(_read(_config("theme"), "handtop-dark"), "own")
    if theme != "own" and not Path("/usr/share/rg35xxh/themes", theme).is_dir():
        theme = "own"
    controls = _config("controls")
    # Names of profiles are people's own words: only how many, and whether the standard one is in use.
    profiles = [p for p in controls.glob("*.conf")] if controls.is_dir() else []
    active = _read(controls / "active", "default")
    return (f"theme {theme}; Controls: {len(profiles)} changed profile{'' if len(profiles) == 1 else 's'}, "
            f"{'standard' if active in ('', 'default') else 'another'} profile in use")


def _parts(_command):
    """What the profile says the model has, and which of Handtop's kernel modules are loaded."""
    loaded = {line.split(" ", 1)[0] for line in _read(_PROC / "modules").splitlines()}
    line = "modules: " + (", ".join(m for m in _MODULES if m in loaded) or "none")
    missing = [m for m in _MODULES if m not in loaded and m not in ("btusb", "uhid", "handtop_hdmi_5v")]
    if missing:
        line += "; not loaded: " + ", ".join(missing)
    tools = _profile_tools()
    profile = tools.load() if tools is not None else None
    if profile is not None:
        line += (f"; profile: {profile.get('input.sticks', 0)} sticks, "
                 f"{profile.get('outputs.speakers', 2)} speakers")
    return line


READERS = (_system, _room, _battery, _screens, _sound, _bluetooth, _usb, _controller, _stick_lights, _settings, _parts)


def lines(command, probe):
    """The lines, in this order. command runs a program and returns its output or None; probe calls a
    function and returns None when it fails."""
    return [line for line in (probe(lambda reader=reader: reader(command)) for reader in READERS) if line]
