"""rg35xxh-bluetooth --watch: the notification for a device that connects, with stand-ins for BlueZ's tools."""
import json
import os
from pathlib import Path
import signal
import subprocess
import time

SCRIPT = Path(__file__).resolve().parents[1] / "overlay/usr/local/bin/rg35xxh-bluetooth"
NAME = "누군가’s \"AirPods\" & Pro"


def test_shows_the_name_as_it_is(tmp_path):
    tools = tmp_path / "bin"
    tools.mkdir()
    shown = tmp_path / "shown"
    for name, body in {
        "gdbus": "[ -e $0.done ] && exec sleep 9; : > $0.done\n"
                 "echo \"/org/bluez/hci0/dev_C4_14_11_6A_58_63: org.freedesktop.DBus.Properties.PropertiesChanged"
                 " ('org.bluez.Device1', {'Connected': <true>}, @as [])\"\n",
        "busctl": "case $* in *Connected) echo 'b true';;"
                  " --json=short*dev_C4_14_11_6A_58_63*Alias) cat \"$0.alias\";; *) exit 1;; esac\n",
        "notify-send": f"for a in \"$@\"; do echo \"$a\"; done > {shown}\n",
        "pidof": "exit 1\n", "pgrep": "exit 1\n",
    }.items():
        (tools / name).write_text("#!/bin/sh\n" + body, encoding="utf-8")
        (tools / name).chmod(0o755)
    (tools / "busctl.alias").write_text(json.dumps({"type": "s", "data": NAME}, ensure_ascii=False,
                                                   separators=(",", ":")) + "\n", encoding="utf-8")
    env = os.environ | {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path),
                        "HANDTOP_BLUETOOTH_SYSFS": str(tmp_path / "none")}
    watch = subprocess.Popen(["sh", str(SCRIPT), "--watch"], env=env, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.monotonic() + 8
        while time.monotonic() < end and not (shown.exists() and shown.read_text(encoding="utf-8")):
            time.sleep(0.1)
        assert shown.read_text(encoding="utf-8").splitlines()[-1] == f"{NAME} connected"
    finally:
        os.killpg(watch.pid, signal.SIGKILL)
        watch.wait()
