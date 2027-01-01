"""What PipeWire knows, reduced to what Sound shows. Reads pw-dump's JSON, changes things with wpctl."""
from dataclasses import dataclass
import json
import logging
import re
import subprocess

HDMI_CARD = "alsa_card.platform-soc_ahub1_mach_hdmi"      # build/06f-hdmi-audio.sh
AUTOSWITCH = "bluetooth.autoswitch-to-headset-profile"
MONO = "handtop.mono"                                     # handtop-mono.lua
CALL = "headset-head-unit"
OURS = "handtop-sound-test"                              # the name of our own streams
# Without "restore-props" WirePlumber gives our streams the volume last used for any music, and the
# next music ours.
STREAM_PROPS = (f"node.name={OURS} state.restore-props=false state.restore-target=false "
                "node.dont-fallback=true node.dont-reconnect=true")
OUR_STREAM = f"{{ {STREAM_PROPS} }}"
METER_STREAM = f"{{ {STREAM_PROPS} stream.monitor=true }}"
APP_NAMES = {"rg35xxh-music": "Music", "rg35xxh-videos": "Videos", "chromium": "Chromium", "vlc": "VLC",
             "mpv": "mpv", "moonlight": "Moonlight", "moonlight-qt": "Moonlight", "pw-play": "Test sound",
             "pw-cat": "Test sound", "aplay": "aplay"}


@dataclass(frozen=True)
class Item:
    """An output, a microphone or an app that is playing."""
    key: str                  # stays the same while it is there: node name, "display" or "app-<id>"
    name: str
    kind: str                 # speaker, headphones, display, bluetooth, usb, other, app
    node: int | None = None   # None: a display whose sound is off
    volume: float = 1.0       # 0 to 1, as the volume keys count it
    muted: bool = False
    active: bool = False
    call: bool = False        # a Bluetooth headset in call mode
    serial: int | None = None  # pw-play and pw-record take object.serial, wpctl takes the node id
    card: int | None = None    # the same Bluetooth device survives a profile change

    @property
    def target(self):
        # The jack and speaker share even the node's serial.
        return self.node, self.serial, self.key, self.kind, self.card


class Graph:
    """PipeWire's objects by id, kept up to date with the arrays pw-dump --monitor prints."""

    def __init__(self, objects=()):
        self.objects = {}
        self.apply(objects)

    def apply(self, objects):
        for o in objects:
            if not isinstance(o, dict) or "id" not in o:
                continue
            if o.get("info", 0) is None:                 # gone
                self.objects.pop(o["id"], None)
            elif "metadata" in o and o["id"] in self.objects:
                # Only the entries that changed. (What was removed can't be told: the list is empty then.)
                entries = {(e.get("subject"), e.get("key")): e
                           for e in (self.objects[o["id"]].get("metadata") or []) + (o["metadata"] or [])}
                self.objects[o["id"]] = {**o, "metadata": list(entries.values())}
            else:
                self.objects[o["id"]] = o

    def _infos(self, kind):
        for i, o in sorted(self.objects.items()):
            if str(o.get("type", "")).endswith(":" + kind):
                info = o.get("info") or {}
                yield i, info.get("props") or {}, info.get("params") or {}

    def nodes(self, media_class):
        return [(i, p, params) for i, p, params in self._infos("Node") if p.get("media.class") == media_class]

    def device(self, wanted):
        """(id, properties, parameters) of a device, by id or by name."""
        return next(((i, p, params) for i, p, params in self._infos("Device")
                     if i == wanted or p.get("device.name") == wanted), (None, {}, {}))

    def metadata(self, name, key):
        for o in self.objects.values():
            if str(o.get("type", "")).endswith(":Metadata") and (o.get("props") or {}).get("metadata.name") == name:
                for entry in o.get("metadata") or []:
                    if entry.get("key") == key:
                        return entry.get("value")
        return None

    def default(self, what):
        value = self.metadata("default", f"default.audio.{what}")
        return value.get("name") if isinstance(value, dict) else None


class Decoder:
    """Splits pw-dump --monitor's output, one JSON array after another, into arrays."""

    def __init__(self):
        self.text = ""
        self.decoder = json.JSONDecoder()

    def feed(self, text):
        self.text += text
        while True:
            self.text = self.text.lstrip()
            # An array ends with "]" at the start of a line; anything before that is still coming.
            if not self.text or not re.search(r"^\]", self.text, re.M):
                return
            try:
                value, end = self.decoder.raw_decode(self.text)
            except ValueError:
                return
            self.text = self.text[end:]
            if isinstance(value, list):
                yield value


def _level(params, node=None, device=None, direction="Output"):
    """(volume, muted). A card keeps both with its route; the output itself only follows while it plays."""
    routes = [r for r in (device or {}).get("Route") or []
              if r.get("direction") == direction and str(r.get("device")) == str((node or {}).get("card.profile.device"))]
    found = [r.get("props") or {} for r in routes] + (params.get("Props") or [])
    props = next((p for p in found if "channelVolumes" in p), {})
    volumes = [v for v in props.get("channelVolumes") or [] if isinstance(v, (int, float))]
    # wpctl and the volume keys count on a cubic scale.
    volume = round((sum(volumes) / len(volumes)) ** (1 / 3), 2) if volumes else 1.0
    return min(max(volume, 0.0), 1.0), bool(props.get("mute"))


def _kind(props, device):
    if props.get("device.api") == "bluez5" or str(props.get("node.name", "")).startswith("bluez_"):
        return "bluetooth"
    if device.get("device.bus") == "usb":
        return "usb"
    return "other"


def _headphones(params):
    """Whether the built-in card's active route is the headphone jack."""
    return any("headphones" in str(r.get("name")) for r in params.get("Route") or [])


def outputs(graph, display=None):
    """The outputs to choose from. display: the name of a connected display that takes sound."""
    default, found, shown = graph.default("sink"), [], False
    for node, props, params in graph.nodes("Audio/Sink"):
        _id, device, device_params = graph.device(props.get("device.id"))
        volume, muted = _level(params, props, device_params)
        name = props.get("node.name", str(node))
        kind = _kind(props, device)
        label = device.get("device.description") or props.get("node.description") or name
        key = name
        if device.get("device.name") == HDMI_CARD:
            if display is None:                          # nothing plugged in: not an output
                continue
            key, kind, label, shown = "display", "display", display, True
        elif device.get("device.form-factor") == "internal":
            headphones = _headphones(device_params)
            kind, label = ("headphones", "Headphones") if headphones else ("speaker", "Handheld speaker")
        found.append(Item(key, str(label), kind, node, volume, muted, name == default,
                          props.get("api.bluez5.profile") == CALL, props.get("object.serial"),
                          device.get("object.serial")))
    if display is not None and not shown and graph.device(HDMI_CARD)[0] is not None:
        found.append(Item("display", display, "display"))
    order = ("speaker", "headphones", "display", "bluetooth", "usb", "other")
    return sorted(found, key=lambda o: (order.index(o.kind), o.name.lower()))


def microphones(graph):
    default, found = graph.default("source"), []
    for node, props, params in graph.nodes("Audio/Source"):
        _id, device, device_params = graph.device(props.get("device.id"))
        volume, muted = _level(params, props, device_params, "Input")
        name = props.get("node.name", str(node))
        label = device.get("device.description") or props.get("node.description") or name
        found.append(Item(name, str(label), _kind(props, device), node, volume, muted, name == default,
                          serial=props.get("object.serial"), card=device.get("object.serial")))
    # With no microphone PipeWire names an output here. A single microphone is always the one used.
    if len(found) == 1 and not found[0].active:
        found = [Item(**{**found[0].__dict__, "active": True})]
    return sorted(found, key=lambda m: m.name.lower())


def _app_name(props):
    binary = str(props.get("application.process.binary") or "")
    return str(APP_NAMES.get(binary) or APP_NAMES.get(str(props.get("node.name")))
               or props.get("application.name") or props.get("node.name") or binary or "App")


def apps(graph):
    found = []
    for node, props, params in graph.nodes("Stream/Output/Audio"):
        if props.get("node.link-group") or props.get("node.name") == OURS:
            continue                                     # PipeWire's own plumbing, our test sound
        volume, muted = _level(params)
        found.append(Item(f"app-{node}", _app_name(props), "app", node, volume, muted,
                          serial=props.get("object.serial")))
    return found


def recording(graph, source=None):
    """The names of the apps that are recording (not counting our own level bars and test)."""
    if source is not None:
        # An input may be idle, monitoring output, or recording from a different microphone.
        linked = {info.get("input-node-id") for obj in graph.objects.values()
                  if obj.get("type") == "PipeWire:Interface:Link" and (info := obj.get("info"))
                  and info.get("output-node-id") == source and info.get("state") == "active"}
    names = [_app_name(props) for node, props, _params in graph.nodes("Stream/Input/Audio")
             if not props.get("node.link-group") and props.get("node.name") != OURS
             and props.get("stream.monitor") not in (True, "true")
             and (source is None or (node in linked and graph.objects[node]["info"].get("state") == "running"))]
    return list(dict.fromkeys(names))


def using_microphone(names):
    """The sentence for the drop to call quality. An app is named as it names itself: PipeWire knows
    the browser, not the website."""
    who = (" and ".join(names) if len(names) < 3 else f"{len(names)} apps") if names else "An app"
    return f"{who} {'is' if len(names) < 2 else 'are'} using your headset's microphone."


def has_headset(graph):
    # WirePlumber may only add the source on the next connection after enabling autoswitch.
    for _, props, params in graph._infos("Device"):
        if props.get("device.api") == "bluez5":
            profiles = [str(p.get("name", "")) for p in params.get("EnumProfile") or []]
            if any("a2dp" in p and "sink" in p for p in profiles) and any("headset" in p for p in profiles):
                return True
    return False


def autoswitch(graph):
    return graph.metadata("sm-settings", AUTOSWITCH) is not False


def mono(graph):
    return graph.metadata("sm-settings", MONO) is True


def dump():
    """A snapshot of PipeWire's objects ([] when it doesn't answer)."""
    try:
        out = subprocess.run(["pw-dump", "--no-colors"], capture_output=True, text=True, timeout=8, check=True).stdout
        value = json.loads(out)
        return value if isinstance(value, list) else []
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        logging.warning("pw-dump: %s", e)
        return []


def wpctl(*args):
    try:
        r = subprocess.run(["wpctl", *map(str, args)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                           timeout=5)
    except (OSError, subprocess.SubprocessError) as e:
        logging.warning("wpctl %s: %s", args, e)
        return False
    if r.returncode:
        logging.warning("wpctl %s: %s", args, r.stderr.strip()[-200:])
    return r.returncode == 0


def set_volume(node, volume):
    return wpctl("set-volume", node, f"{min(max(volume, 0.0), 1.0):.2f}")


def set_mute(node, muted):
    return wpctl("set-mute", node, int(muted))


def set_default(node):
    return wpctl("set-default", node)


def set_setting(key, on):
    """Change a WirePlumber setting, then save it. In one command (--save KEY VALUE) WirePlumber 0.5.8
    saves the value from before and goes back to it."""
    return wpctl("settings", key, "true" if on else "false") and wpctl("settings", "--save", key)
