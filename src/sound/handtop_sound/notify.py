"""Deliver a sound change published by WirePlumber, preserving its route or recorder."""
from html import escape
import json
import logging
import os
import subprocess
import time

from . import displays, state

STATE = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "handtop-sound-last.json")
NAMES = {"speaker": "the handheld speaker", "headphones": "headphones"}


def _last():
    try:
        with open(STATE, encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _show(title, text, replace=None):
    command = ["notify-send", "-a", "Sound", "-t", "4000", "-p"]
    if isinstance(replace, int):
        command += ["-r", str(replace)]
    try:
        out = subprocess.run([*command, "--", title, text], capture_output=True,
                             text=True, timeout=2, check=True).stdout.strip()
        return int(out) if out.isdigit() else None
    except (OSError, subprocess.SubprocessError) as e:
        logging.warning("notify-send: %s", type(e).__name__)
        return None


def _deliver(*args):
    result = _show(*args)
    if result is None:
        time.sleep(0.2)
        result = _show(*args)
    return result


def _still_muted():
    """A change between speaker and jack is silent for a moment: that isn't a mute of yours."""
    for wait in (0, 0.6):
        time.sleep(wait)
        try:
            p = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], capture_output=True, text=True, timeout=2)
        except (OSError, subprocess.SubprocessError):
            return False
        if "MUTED" not in p.stdout:
            return False
    return True


def _update(now, event, quiet):
    if "kind" in event:
        kind = event["kind"]
        if kind == "none":
            now.pop("output", None)
            return
        name = str(event["name"])
        if kind == "display" and "time" in event:
            # EDID belongs to the currently plugged-in monitor. A queued move knows only the HDMI route.
            age = time.time() - event["time"]
            display = displays.connected() if 0 <= age < 2 else None
            name = display[1] if display else "the display"
        output = [kind, event["key"], name]
        if output == now.get("output"):
            return
        if not quiet:
            notice = _deliver(f"Sound plays on {NAMES.get(kind, name)}",
                              "It is muted. Vol+ turns it on." if event.get("muted") and _still_muted() else "", now.get("id"))
            if notice is None:
                return
            now["id"] = notice
        now["output"] = output
    else:
        names = event["recorders"]
        streams = event.get("streams")
        previous = now.get("streams")
        new_recording = not now.get("recording") or (
            streams is not None and previous is not None and set(streams).isdisjoint(previous))
        if names and new_recording and not quiet:
            body = escape(state.using_microphone(names), quote=False) + " Full quality returns when it stops."
            if _deliver("Reduced sound quality", body) is None:
                return
        now["recording"] = bool(names)
        if streams is not None:
            now["streams"] = streams
        else:
            now.pop("streams", None)


def changed(quiet=False, graph=None):
    last = _last()
    now = dict(last)
    raw = os.environ.get("HANDTOP_SOUND_EVENT", "")
    if raw.startswith("{"):
        try:
            event = json.loads(raw)
            cutoff = int(os.environ.get("HANDTOP_SOUND_QUIET_UNTIL", "0"))
            if cutoff and "time" in event:
                quiet = event["time"] < cutoff
            _update(now, event, quiet)
        except (KeyError, TypeError, ValueError):
            return
    else:
        # A session that was running during an update still publishes the old metadata.
        if graph is None:
            objects = state.dump()
            if not objects:
                return
            graph = state.Graph(objects)
        display = displays.connected()
        outputs = state.outputs(graph, display[1] if display else "the display")
        output = next((o for o in outputs if o.active), None)
        if not output:
            return
        _update(now, dict(kind=output.kind, key=output.key, name=output.name, muted=output.muted), quiet)
        recording = graph.metadata("handtop-sound", "recording") if isinstance(graph, state.Graph) else None
        if isinstance(recording, str) and recording.startswith("{"):
            try:
                recording = json.loads(recording)
            except ValueError:
                return
        if isinstance(recording, dict) and "recorders" in recording:
            _update(now, recording, quiet)
        else:
            names = state.recording(graph) if any(o.call for o in outputs) else []
            _update(now, {"recorders": names}, quiet)
    if now != last:
        temporary = f"{STATE}.{os.getpid()}"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(now, f)
        os.replace(temporary, STATE)
