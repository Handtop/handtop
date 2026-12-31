"""Notifications about sound: where it plays now, and why a headset sounds worse.

Sound says only that. What connected is told by whoever looks after the connection (Bluetooth, USB,
Display). handtop-sound-status runs this whenever handtop-status.lua reports a change."""
from html import escape
import json
import logging
import os
import subprocess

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
    """Show it; its number, for the next one to take its place."""
    command = ["notify-send", "-a", "Sound", "-t", "4000", "-p"]
    if isinstance(replace, int):
        command += ["-r", str(replace)]
    try:
        out = subprocess.run([*command, title, text], capture_output=True, text=True, timeout=5).stdout.strip()
        return int(out) if out.isdigit() else None
    except (OSError, subprocess.SubprocessError) as e:
        logging.warning("notify-send: %s", e)
        return None


def changed(quiet=False, graph=None):
    """Tell what is different from last time. quiet: only remember it (at login)."""
    graph = graph or state.Graph(state.dump())
    display = displays.connected()
    outputs = state.outputs(graph, display[1] if display else "the display")
    output = next((o for o in outputs if o.active), None)
    last = _last()
    now = dict(last)
    if output:
        now["output"] = [output.kind, output.key, output.name]
        if not quiet and last.get("output") != now["output"]:
            now["id"] = _show(f"Sound plays on {NAMES.get(output.kind, output.name)}",
                              "It is muted. Vol+ turns it on." if output.muted else "", last.get("id"))
    call = any(o.call for o in outputs)
    names = state.recording(graph) if call else []
    now["recording"] = bool(names)
    if names and not last.get("recording") and not quiet:
        _show("Reduced sound quality", escape(state.using_microphone(names), quote=False) + " Full quality returns when it stops.")
    if now != last:
        temporary = f"{STATE}.{os.getpid()}"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(now, f)
        os.replace(temporary, STATE)
