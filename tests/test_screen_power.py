"""Screen off and wake against temporary state, real shell locks and fake hardware."""
import subprocess
import time
from pathlib import Path

import pytest

TOP = Path(__file__).resolve().parents[1] / "overlay/usr/local"


@pytest.fixture
def screen(tmp_path):
    def put(name, value):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        return path

    def command(name, body):
        put("bin/" + name, body).chmod(0o755)

    for name in ("sbin/rg35xxh-lowpower", "bin/rg35xxh-screen-off", "bin/rg35xxh-screen-on"):
        script = (TOP / name).read_text()
        for prefix in ("/sys/", "/run/", "/etc/", "/var/lib/"):
            script = script.replace(prefix, str(tmp_path) + prefix)
        command(Path(name).name, script)

    for name in ("iw", "nmcli", "systemctl"):
        command(name, "#!/bin/sh\nexit 0\n")
    command("sudo", '#!/bin/sh\nexec rg35xxh-lowpower "$3"\n')
    command("amixer", '#!/bin/sh\necho "$*" >> "$XDG_RUNTIME_DIR/mixer"\n')
    command("wlopm", """#!/bin/sh
if [ "$1" = --off ] && [ "$PAUSE" = panel ]; then gate; fi
echo "$1" > "$XDG_RUNTIME_DIR/outputs"
""")
    command("cat", """#!/bin/sh
case "$1" in
  */policy0/scaling_governor) if [ "$PAUSE" = save ]; then gate; fi ;;
esac
exec /bin/cat "$@"
""")
    command("gate", """#!/bin/sh
: > "$XDG_RUNTIME_DIR/paused"
flock -w 6 "$XDG_RUNTIME_DIR/gate" true
""")
    (tmp_path / "run").mkdir()
    put("etc/rg35xxh/lowpower.conf", "WIFI_OFF=no\n")
    cpu = "sys/devices/system/cpu/"
    gov = put(cpu + "cpufreq/policy0/scaling_governor", "schedutil\n")
    gpu = put("sys/devices/platform/soc/1800000.gpu/devfreq/1800000.gpu/governor", "simple_ondemand\n")
    cores = [put(cpu + f"cpu{i}/online", "1\n") for i in (1, 2, 3)]
    panel = put("sys/class/backlight/panel/bl_power", "0\n")

    class Screen:
        root = tmp_path / "run/rg35xxh-lowpower"
        flag = tmp_path / "rg35xxh-screen-off"
        env = {"PATH": f"{tmp_path}/bin:/usr/bin:/bin", "XDG_RUNTIME_DIR": str(tmp_path)}

        def run(self, *args):
            return subprocess.run(args, env=self.env, timeout=10).returncode

        def awake(self):
            assert panel.read_text().strip() == "0"
            assert [c.read_text().strip() for c in cores] == ["1"] * 3
            assert gov.read_text().strip() == "schedutil"
            assert gpu.read_text().strip() == "simple_ondemand"
            assert not self.root.exists() and not self.flag.exists()

    return Screen()


@pytest.mark.parametrize("pause", ["panel", "save"])
def test_wake_waits_for_entry(screen, tmp_path, pause):
    """A button before sudo, or login recovery in the middle of the root transition."""
    import fcntl

    wake = ["rg35xxh-screen-on"] if pause == "panel" else ["rg35xxh-lowpower", "off"]
    with (tmp_path / "gate").open("w") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        enter = subprocess.Popen(["rg35xxh-screen-off", "--music"], env=dict(screen.env, PAUSE=pause))
        try:
            until = time.monotonic() + 4
            while not (tmp_path / "paused").exists():
                assert enter.poll() is None and time.monotonic() < until
                time.sleep(0.01)
            leave = subprocess.Popen(wake, env=screen.env)
            try:
                with pytest.raises(subprocess.TimeoutExpired):
                    leave.wait(timeout=0.6)
            finally:
                fcntl.flock(gate, fcntl.LOCK_UN)
                assert leave.wait(timeout=8) == 0
        finally:
            fcntl.flock(gate, fcntl.LOCK_UN)
            assert enter.wait(timeout=8) == 0
    if pause == "save":
        # Login recovery runs without the old session flag.
        screen.flag.unlink()
    else:
        assert (tmp_path / "outputs").read_text().strip() == "--on"
    screen.awake()


def test_failed_restore_leaves_a_retry(screen, tmp_path):
    assert screen.run("rg35xxh-screen-off") == 0
    panel = tmp_path / "sys/class/backlight/panel/bl_power"
    panel.unlink()
    panel.mkdir()                      # even root cannot write the brightness here
    assert screen.run("rg35xxh-screen-on") != 0
    assert screen.flag.exists() and (screen.root / "cpu-gov").exists()
    assert (tmp_path / "outputs").read_text().strip() == "--on"
    panel.rmdir()
    panel.write_text("4\n")
    assert screen.run("rg35xxh-screen-on") == 0
    screen.awake()


def test_failed_save_never_enters_low_power(screen, tmp_path):
    gov = tmp_path / "sys/devices/system/cpu/cpufreq/policy0/scaling_governor"
    gov.unlink()
    assert screen.run("rg35xxh-screen-off", "--music") != 0
    assert (tmp_path / "outputs").read_text().strip() == "--on"
    gov.write_text("schedutil\n")
    screen.awake()


def test_denied_entry_does_not_swallow_buttons(screen, tmp_path):
    (tmp_path / "bin/sudo").write_text("#!/bin/sh\nexit 1\n")
    assert screen.run("rg35xxh-screen-off") != 0
    assert (tmp_path / "outputs").read_text().strip() == "--on"
    screen.awake()


def test_a_mixer_that_fails_does_not_cancel_screen_off(screen, tmp_path):
    (tmp_path / "bin/amixer").write_text("#!/bin/sh\nexit 1\n")
    assert screen.run("rg35xxh-lowpower", "on") == 0 and screen.root.is_dir()
    assert screen.run("rg35xxh-lowpower", "off") == 0
    assert not screen.root.exists()                 # a state left behind would block auto-sleep
    screen.awake()


def test_partial_root_entry_unwinds_even_without_the_session(screen, tmp_path):
    panel = tmp_path / "sys/class/backlight/panel/bl_power"
    panel.unlink()
    panel.mkdir()                                   # can't be written
    assert screen.run("rg35xxh-lowpower", "on") != 0
    assert (tmp_path / "sys/devices/system/cpu/cpu1/online").read_text().strip() == "1"


def test_dac_follows_the_codec_even_if_usb_is_first(screen, tmp_path):
    assert screen.run("rg35xxh-screen-off") == screen.run("rg35xxh-screen-on") == 0
    assert (tmp_path / "mixer").read_text().splitlines() == ["-q -c Codec sset DAC off", "-q -c Codec sset DAC on"]
    screen.awake()


def test_stalled_light_submission_does_not_delay_screen_on(screen, tmp_path):
    assert screen.run("rg35xxh-screen-off", "--music") == 0
    led = tmp_path / "sys/class/leds/rgb:kbd_backlight/brightness"
    led.parent.mkdir(parents=True)
    led.touch()
    (tmp_path / "bin/systemctl").write_text(f"""#!/bin/sh
echo "$*" > "{tmp_path}/job"
sleep 0.7
touch "{tmp_path}/done"
""")
    assert screen.run("rg35xxh-screen-on") == 0
    assert not (tmp_path / "done").exists()
    screen.awake()
    until = time.monotonic() + 3
    while not (tmp_path / "done").exists():
        assert time.monotonic() < until
        time.sleep(0.02)
    assert (tmp_path / "job").read_text().strip() == "--no-block restart handtop-stick-lights.service"
