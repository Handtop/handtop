"""Which Bluetooth adapter is which: the handheld's own one or one of the USB adapters.

The kernel numbers adapters in the order it finds them, so hci0 is a USB adapter when that was there
first. Used by External Controller, its services and handtop-bluetooth-wake; rg35xxh-bluetooth (shell)
has its own check.
"""
import glob
import json
import os
import re
import stat
import subprocess

BUILT_IN, USB = "built-in", "usb"
ADDRESS = re.compile(r"([0-9A-F]{2}:){5}[0-9A-F]{2}")
SYSFS = "/sys/class/bluetooth"
# External Controller leaves the choice here for its services, which run as root.
CHOICE = "rg35xxh-extpad-adapter"
RUN_USER = "/run/user"


def objects():
    """What BlueZ knows: {path: {interface: {property: value}}}; {} if it isn't running."""
    try:
        out = subprocess.run(["busctl", "--json=short", "call", "org.bluez", "/",
                              "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"],
                             capture_output=True, text=True, timeout=3).stdout
        return {path: {name: {k: v["data"] for k, v in props.items()} for name, props in ifs.items()}
                for path, ifs in json.loads(out)["data"][0].items()}
    except (OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError, AttributeError):
        return {}


def adapters():
    """{"hci1": BUILT_IN, "hci0": USB, "hci2": USB}: those that are there, the built-in one first."""
    found = {}
    names = [os.path.basename(p) for p in glob.glob(f"{SYSFS}/hci*")]
    for name in sorted((n for n in names if n[3:].isdigit()), key=lambda n: int(n[3:])):
        parts = os.path.realpath(f"{SYSFS}/{name}/device").split("/")
        found[name] = USB if any(p.startswith("usb") and p[3:].isdigit() for p in parts) else BUILT_IN
    return dict(sorted(found.items(), key=lambda item: item[1] != BUILT_IN))


def describe(found=None):
    """[(choice, name, label)] of the adapters there are, for a list to pick from. The choice of a USB
    adapter is its address, which stays the same in another port. Its label has the number it has in
    its Bluetooth name ("RG35XX H (USB 2)"), or is the name you gave it."""
    found, known, out = adapters() if found is None else found, objects(), []
    for name, kind in found.items():
        bluez = known.get(f"/org/bluez/{name}", {}).get("org.bluez.Adapter1", {})
        if kind == BUILT_IN:
            out.append((BUILT_IN, name, "Built-in"))
            continue
        alias, own = bluez.get("Alias", ""), bluez.get("Name", "")
        numbered = re.search(r"\(USB( \d+)?\)$", alias)
        label = "USB dongle" + (numbered[1] or "" if numbered else "")
        if alias and not numbered and alias != own and alias not in ("Pro Controller", "Handtop (Xbox)"):
            label = alias
        out.append((bluez.get("Address") or USB, name, label))
    return out


def pick(want, found=None):
    """The adapter to use, (kind, name): the wanted one (BUILT_IN, an address, or USB for the first USB
    one), else the built-in one, else any, else (None, None)."""
    found = adapters() if found is None else found
    if ADDRESS.fullmatch(want or ""):
        known = objects()
        for name in found:
            if known.get(f"/org/bluez/{name}", {}).get("org.bluez.Adapter1", {}).get("Address") == want:
                return found[name], name
    for kind in (want, BUILT_IN, USB):
        for name in found:
            if found[name] == kind:
                return kind, name
    return None, None


def save_choice(choice):
    folder = os.environ.get("XDG_RUNTIME_DIR")
    if folder:
        with open(os.path.join(folder, CHOICE), "w") as f:
            f.write(choice + "\n")


def saved_choice():
    """The choice of the newest External Controller start; the built-in adapter without one."""
    best, choice = -1, BUILT_IN
    for path in glob.glob(f"{RUN_USER}/*/{CHOICE}"):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd) as f:
                info = os.fstat(f.fileno())
                if stat.S_ISREG(info.st_mode) and info.st_mtime > best:
                    text = f.read(32).strip()
                    best, choice = info.st_mtime, text if text == USB or ADDRESS.fullmatch(text) else BUILT_IN
        except (OSError, ValueError):
            continue
    return choice


def connected():
    """Names of the devices connected now, on any adapter; [] if none or unknown."""
    devices = [ifs["org.bluez.Device1"] for ifs in objects().values() if "org.bluez.Device1" in ifs]
    return [str(d.get("Alias") or d.get("Address")) for d in devices if d.get("Connected") is True]
