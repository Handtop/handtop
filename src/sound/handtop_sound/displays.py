"""Sound on an HDMI display.

The HDMI card can't tell whether a display is plugged in, so its profile is off (no output listed)
until a display is there that takes sound and is wanted for it. A display is asked about once: many
accept sound but have no speakers. The answer is kept per display.

`handtop-sound display-connected` and `display-gone` are run by rg35xxh-display, which already
follows displays; nothing of this stays running."""
import fcntl
import glob
import json
import logging
import os
from pathlib import Path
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
            label = data[i + 5:i + 18].split(b"\n")[0]
            name = "".join(chr(c) for c in label if 32 <= c < 127).strip()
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


def _current(key):
    now = connected()
    return bool(now and now[0] == key and now[2])


def _run(deadline, *args):
    # state.dump and state.wpctl each have their own timeout. The whole switch shares one.
    left = deadline - time.monotonic()
    if left <= 0:
        raise subprocess.TimeoutExpired(args, 5)
    return subprocess.run(list(map(str, args)), capture_output=True, text=True, timeout=left, check=True).stdout


def _graph(deadline):
    objects = json.loads(_run(deadline, "pw-dump", "--no-colors"))
    return state.Graph(objects if isinstance(objects, list) else [])


def _switch(key, on, sleep, if_off=False, recover=False):
    deadline = time.monotonic() + 5
    try:
        # Serialize only the actual switch. Unplug must not wait for the picker or a reply.
        with open(PICKER + ".sound.lock", "a") as lock:
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return False
                    sleep(min(0.05, left))
            graph = _graph(deadline)
            device, _props, params = graph.device(state.HDMI_CARD)
            if recover:
                # The built-in card might appear before HDMI after a restart.
                for _ in range(20):
                    if device is not None or not _current(key):
                        break
                    sleep(max(0, min(0.25, deadline - time.monotonic())))
                    graph = _graph(deadline)
                    device, _props, params = graph.device(state.HDMI_CARD)
                selected = graph.metadata("default", "default.configured.audio.sink")
                if isinstance(selected, dict) and any(p.get("node.name") == selected.get("name")
                                                      for _, p, _ in graph.nodes("Audio/Sink")):
                    return False                          # keep a newer explicit selection
                if not choices().get(key) or _is_on(params):
                    return False
            index = _profile(params, on)
            if device is None or index is None:
                return False
            if not on:
                now = connected()
                if now and now[2] and (now[0] != key or choices().get(key)):
                    return True                       # a replacement or a newer Yes while waiting for the lock
                if _is_on(params):
                    _run(deadline, "wpctl", "set-profile", device, index)
                return True
            if not _current(key):
                return False
            if not _is_on(params):
                _run(deadline, "wpctl", "set-profile", device, index)
            elif if_off:                                  # a short drop: keep a newer headset choice
                return True
            for _ in range(20):
                graph = _graph(deadline)
                if graph.device(state.HDMI_CARD)[0] != device:
                    return False
                sink = next((o for o in state.outputs(graph, "Display")
                             if o.key == "display" and o.node is not None), None)
                if not _current(key):
                    # Undo only our own profile change. Otherwise the next TV can
                    # look like one which was already playing before a short drop.
                    off = _profile(params, False)
                    if not _is_on(params) and off is not None:
                        _run(deadline, "wpctl", "set-profile", device, off)
                    return False
                if sink:
                    _run(deadline, "wpctl", "set-default", sink.node)
                    return True
                sleep(max(0, min(0.25, deadline - time.monotonic())))
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        logging.warning("HDMI sound: %s", e)
    return False


def turn_on(sleep=time.sleep, *, key=None, if_off=False, recover=False):
    """Switch the connected display on and make it the output in use."""
    if key is None:                                       # selected in Sound
        display = connected()
        if not display or not display[2]:
            return False
        key = display[0]
    return _switch(key, True, sleep, if_off, recover)


def turn_off(key=None):
    """Switch off only while unplugged or still on the display that declined sound."""
    _switch(key, False, time.sleep)


def reconcile(run):
    """Remember which TV was playing when the sound watcher last saw WirePlumber."""
    run = Path(run)
    playing = run / "handtop-sound-display.playing"
    try:
        kind = (run / "handtop-sound-now").read_text().partition(" ")[0]
        if kind == "none" or (kind != "display" and not playing.exists()):
            return False
        # A new follower reports the temporary fallback output after a restart.
        # Compare the EDID key, since two TVs can have the same display name.
        owner = (run / "handtop-sound-follow").read_text().strip()
        if kind == "display":
            display = connected()
            if display and display[2] and owner:
                playing.write_text(f"{owner}\n{display[0]}")
            return False
        previous, key = playing.read_text().splitlines()
        playing.unlink()
    except (OSError, ValueError):
        return False
    if owner and owner != previous and _current(key) and choices().get(key):
        return turn_on(key=key, recover=True)
    return False


def ask(name):
    """True for a click, False for expiry, None if delivery failed."""
    try:
        r = subprocess.run(["notify-send", "-a", "Sound", "-t", str(ASK_MS), "-A", "default=Play sound here",
                            "--wait", f"Play sound on {name}?", "Tap to switch. Sound can change it later."],
                           capture_output=True, text=True, timeout=ASK_MS / 1000 + 60)
        if r.returncode == 0:
            return r.stdout.strip() == "default"         # delivered but expired counts as no
        logging.warning("notify-send exited with %s", r.returncode)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        logging.warning("notify-send: %s", e)
    return None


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
        if not _current(key):
            return
        if not os.path.exists(PICKER):
            break
        sleep(0.5)
    else:
        return
    wanted = choices().get(key)
    known = wanted is not None
    if not known:
        sleep(3)                                          # it needs a moment to show a picture
        if not _current(key) or key in choices():
            return
        wanted = ask(name)
        if wanted is None or not _current(key) or key in choices():
            return                                        # gone, undelivered or settled in Sound
        remember(key, wanted)
    if wanted:
        turn_on(key=key, if_off=known)
    else:
        turn_off(key)


def on_gone():
    """No display is connected (also at every login)."""
    if connected() is None:
        turn_off()
