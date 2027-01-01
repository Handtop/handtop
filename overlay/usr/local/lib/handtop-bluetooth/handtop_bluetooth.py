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
import time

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
        address = bluez.get("Address")
        if address and ADDRESS.fullmatch(address):
            out.append((address, name, label))
    return out


def pick(want, found=None, known=None):
    """The adapter to use, (kind, name): the wanted one (BUILT_IN, an address, or USB for the first USB
    one), else the built-in one, else any, else (None, None)."""
    found = adapters() if found is None else found
    if ADDRESS.fullmatch(want or ""):
        known = objects() if known is None else known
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


# The service starts before the input daemon connects and ends after it disconnects.
MODE = "/run/handtop-bluetooth-controller"
ALIASES = "/var/lib/rg35xxh/bluetooth-alias"
ADAPTER, DEVICE = "org.bluez.Adapter1", "org.bluez.Device1"


def controller_started():
    """Let the desktop sleep until the service exits, including on a crash."""
    import fcntl
    marker = open(MODE, "w")
    fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return marker


def controller_stopped(*sockets):
    """ExecStopPost runs even if the service was killed with the sockets still open."""
    for path in (*sockets, MODE):
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


def instance(hci):
    """The sysfs directory survives a bluetoothd restart, but not unplugging the adapter."""
    try:
        return os.stat(f"{SYSFS}/{hci}").st_ino
    except OSError:
        return None


def controller_adapter():
    want = saved_choice()
    found = adapters()
    before = {h: instance(h) for h in found}
    known = objects()
    kind, hci = pick(want, found, known)

    def address_of(h):
        return known.get(f"/org/bluez/{h}", {}).get(ADAPTER, {}).get("Address") or ""

    address = address_of(hci)
    if ADDRESS.fullmatch(want) and address != want:
        # An unreadable dongle could be the chosen one. Falling back would pair on another radio.
        if any(k == USB and not ADDRESS.fullmatch(address_of(h)) for h, k in found.items()):
            return None, None, None, None
    if not hci or not ADDRESS.fullmatch(address or "") or not before[hci] or instance(hci) != before[hci]:
        return None, None, None, None
    return kind, hci, address, before[hci]


class Controller:
    """Pin the service to one adapter and one bluetoothd after the intended restart."""
    def __init__(self, dbus, bus, hci, address, required, instance_id):
        self.hci, self.instance_id = hci, instance_id
        self.path, self.address = f"/org/bluez/{hci}", address
        self.bus, self.dbus = bus, dbus
        self.lost = False
        self.before = None
        self.adapter = None
        complete = True
        end = time.monotonic() + 10
        while time.monotonic() < end:
            try:
                self.owner = bus.get_name_owner("org.bluez")
                self.om = dbus.Interface(bus.get_object(self.owner, "/"), "org.freedesktop.DBus.ObjectManager")
                objects = self.om.GetManagedObjects(timeout=3)
                if required in objects.get(self.path, {}):
                    if objects[self.path].get(ADAPTER, {}).get("Address") != address:
                        return
                    adapter = bus.get_object(self.owner, self.path)
                    self.props = dbus.Interface(adapter, "org.freedesktop.DBus.Properties")
                    bus.add_signal_receiver(self.removed, signal_name="InterfacesRemoved",
                                            dbus_interface="org.freedesktop.DBus.ObjectManager", bus_name=self.owner)
                    self.adapter = adapter
                    devices = self.devices(objects)
                    if complete and all(d.get("Paired") is not None for d in devices.values()):
                        self.before = {p for p, d in devices.items() if d["Paired"]}
                    return
            except dbus.exceptions.DBusException:
                complete = False
            time.sleep(0.1)

    def removed(self, path, interfaces):
        if path == self.path and ADAPTER in interfaces:
            self.lost = True

    def current(self):
        if not self.lost:
            try:
                if (instance(self.hci) == self.instance_id and self.bus.get_name_owner("org.bluez") == self.owner
                        and self.props.Get(ADAPTER, "Address", timeout=2) == self.address):
                    return True
            except self.dbus.exceptions.DBusException:
                pass
            self.lost = True
        return False

    def accepts(self, path):
        return str(path).startswith(self.path + "/dev_") and self.current()

    def devices(self, objects=None):
        if objects is None:
            try:
                objects = self.om.GetManagedObjects(timeout=3)
            except self.dbus.exceptions.DBusException:
                return {}
        if objects.get(self.path, {}).get(ADAPTER, {}).get("Address") != self.address:
            return {}
        return {str(p): ifs[DEVICE] for p, ifs in objects.items()
                if DEVICE in ifs and str(p).startswith(self.path + "/dev_")}

    def rename(self, name):
        # Keep the original across a crash, a power cut or a second mode before desktop recovery.
        old = str(self.props.Get(ADAPTER, "Alias"))
        os.makedirs(ALIASES, exist_ok=True)
        path = os.path.join(ALIASES, self.address.replace(":", ""))
        try:
            with open(path) as f:
                expected, _, previous = f.read().partition("\n")
            if old == expected:
                old = previous
        except FileNotFoundError:
            pass
        with open(path + ".new", "w") as f:
            f.write(name + "\n" + old)
            f.flush()
            os.fsync(f.fileno())
        os.replace(path + ".new", path)
        if hasattr(os, "O_DIRECTORY"):
            fd = os.open(ALIASES, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        if self.current():
            self.props.Set(ADAPTER, "Alias", name)
        return old

    def restore(self, name, old):
        if self.current() and self.props.Get(ADAPTER, "Alias") == name and self.current():
            self.props.Set(ADAPTER, "Alias", old)
