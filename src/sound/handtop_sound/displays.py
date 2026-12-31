"""Sound on an HDMI display.

The HDMI card can't tell whether a display is plugged in, so its profile is off (no output listed)
until a display is there that takes sound and is wanted for it. A display is asked about once: many
accept sound but have no speakers. The answer is kept per display.

`handtop-sound display-connected` and `display-gone` are run by rg35xxh-display, which already
follows displays; nothing of this stays running."""
import glob
import json
import logging
import os
import subprocess
import tempfile
import time

from . import state

CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "rg35xxh")
CHOICES = os.path.join(CONFIG, "sound.json")
CONNECTORS = "/sys/class/drm/card*-HDMI*"
PICKER = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "rg35xxh-display-picker")
ASK_MS = 12000


def parse_edid(data):
    """(key, name, takes sound) of a display, or None if this isn't an EDID."""
    if len(data) < 128 or data[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return None
    maker = int.from_bytes(data[8:10], "big")
    maker = "".join(chr(64 + (maker >> shift & 31)) for shift in (10, 5, 0))
    product, serial = int.from_bytes(data[10:12], "little"), int.from_bytes(data[12:16], "little")
    name = ""
    for i in range(54, 126, 18):
        if data[i:i + 3] == b"\0\0\0" and data[i + 3] == 0xFC:
            name = data[i + 5:i + 18].split(b"\n")[0].decode("ascii", "ignore").strip()
    audio = False
    for start in range(128, len(data) - 127, 128):
        block = data[start:start + 128]
        if block[0] == 2 and block[1] >= 2:                # CTA-861 extension
            audio = audio or bool(block[3] & 0x40)         # "basic audio"
    return f"{maker}-{product:04x}-{serial:08x}", name, audio


def connected():
    """The connected display as (key, name, takes sound), or None."""
    for path in sorted(glob.glob(CONNECTORS)):
        try:
            with open(os.path.join(path, "status")) as f:
                if f.read().strip() != "connected":
                    continue
            with open(os.path.join(path, "edid"), "rb") as f:
                found = parse_edid(f.read())
        except OSError:
            continue
        if found:
            key, name, audio = found
            return key, name or "Display", audio
    return None


def choices():
    try:
        with open(CHOICES, encoding="utf-8") as f:
            displays = json.load(f).get("displays")
        return {k: v for k, v in displays.items() if isinstance(v, bool)} if isinstance(displays, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def remember(key, wanted):
    """Keep whether this display plays sound."""
    kept = choices()
    if kept.get(key) == wanted:
        return
    kept[key] = wanted
    tmp = None
    try:
        os.makedirs(CONFIG, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=CONFIG, prefix="sound.", delete=False) as f:
            tmp = f.name
            json.dump({"displays": kept}, f, indent=1)
        os.replace(tmp, CHOICES)
    except OSError as e:
        logging.warning("could not keep the choice for this display: %s", e)
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def _profile(params, on):
    """The index of the card's output profile, or of "off"."""
    for p in params.get("EnumProfile") or []:
        name = str(p.get("name", ""))
        if (name == "off") != on and (not on or name.startswith("output:")):
            return p.get("index")
    return None


def _is_on(params):
    return any(p.get("name") not in (None, "off") for p in params.get("Profile") or [])


def turn_on(sleep=time.sleep):
    """Switch the HDMI card on and make it the output in use. False if that didn't work."""
    device, _props, params = state.Graph(state.dump()).device(state.HDMI_CARD)
    index = _profile(params, True)
    if device is None or index is None:
        return False
    if not _is_on(params) and not state.wpctl("set-profile", device, index):
        return False
    for _ in range(20):                                   # its output appears a moment later
        sink = next((o for o in state.outputs(state.Graph(state.dump()), "Display")
                     if o.key == "display" and o.node is not None), None)
        if sink:
            return state.set_default(sink.node)
        sleep(0.25)
    return False


def is_on():
    """Whether the HDMI card is switched on."""
    return bool(_is_on(state.Graph(state.dump()).device(state.HDMI_CARD)[2]))


def turn_off():
    """Switch the HDMI card off; PipeWire goes back to the output used before."""
    device, _props, params = state.Graph(state.dump()).device(state.HDMI_CARD)
    index = _profile(params, False)
    if device is None or index is None or not _is_on(params):
        return
    state.wpctl("set-profile", device, index)


def ask(name):
    """A toast that switches when clicked."""
    try:
        r = subprocess.run(["notify-send", "-a", "Sound", "-t", str(ASK_MS), "-A", "default=Play sound here",
                            "--wait", f"Play sound on {name}?", "Tap to switch. Sound can change it later."],
                           capture_output=True, text=True, timeout=ASK_MS / 1000 + 60)
        return r.stdout.strip() == "default"
    except (OSError, subprocess.SubprocessError) as e:
        logging.warning("notify-send: %s", e)
        return False


def on_connected(sleep=time.sleep):
    """A display was connected."""
    display = connected()
    if not display or not display[2]:
        turn_off()                                        # left on for the display before this one
        return
    key, name, _audio = display
    # The Display picker opens about now. It covers the screen, and the display is off meanwhile.
    sleep(3)
    for _ in range(600):
        if not os.path.exists(PICKER):
            break
        sleep(0.5)
    else:
        return
    now = connected()
    if not now or now[0] != key:                          # gone or replaced meanwhile
        return
    wanted = choices().get(key)
    if wanted and is_on():                                # it only dropped for a moment, or was there at login:
        return                                            # what plays now (a headset, say) goes on playing
    if wanted is None:
        sleep(3)                                          # it needs a moment to show a picture
        wanted = ask(name)
        if key in choices():                              # settled in Sound while the toast was there
            return
        remember(key, wanted)
    if wanted:
        turn_on()
    else:
        turn_off()


def on_gone():
    """No display is connected (also at every login)."""
    if connected() is None:
        turn_off()
