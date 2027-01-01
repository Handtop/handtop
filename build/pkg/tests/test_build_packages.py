"""Build-host checks on temporary files. Nothing is mounted or loaded."""
import hashlib
import io
from pathlib import Path
import re
import runpy
import struct
import subprocess
import tarfile

import pytest


TOP = Path(__file__).resolve().parents[3]
PKG = TOP / "build/pkg"
HOOK = "usr/lib/systemd/system-sleep/handtop-resumed"
USB = TOP / "build/kernel/usb-bluetooth"


def section(script, start, end):
    text = (TOP / script).read_text()
    return text[text.index(start):text.index(end, text.index(start))]


def bash(tmp_path, text):
    # Exercise the actual guards, substituting only their inputs and host tools.
    return subprocess.run(["bash", "--noprofile", "--norc"], cwd=tmp_path, text=True,
                          input="set -euo pipefail\ndie() { echo \"$*\" >&2; exit 1; }\n" + text,
                          capture_output=True, timeout=10)


@pytest.mark.parametrize("script", ["tools/update-test.sh", "tools/update-device-archive.sh"])
def test_overlay_modes(tmp_path, script):
    fragment = section(script, "rsync -a --chown", "#")  # before the generated files
    result = bash(tmp_path, 'TOP=. ROOTFS=root\nrsync() { :; }\nchmod() { echo "$@"; }\n' + fragment)
    assert result.returncode == 0
    assert "755 root/" + HOOK in result.stdout.splitlines()


def test_archive_checks(monkeypatch):
    builder = runpy.run_path(str(PKG / "build-platform-debs.py"))
    notice = (USB / "btmtk-ISC").read_bytes()
    assert b"Copyright (C) 2021 MediaTek Inc." in notice and b"appear in all copies" in notice
    for path, mode, content in [(HOOK, 0o755, None), ("usr/lib/firmware/7.2.0/licenses/btmtk-ISC", 0o644, notice)]:
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w") as archive:
            member = tarfile.TarInfo("./" + path)
            member.mode = mode
            member.size = len(content or b"")
            archive.addfile(member, io.BytesIO(content or b""))
        monkeypatch.setattr(subprocess, "check_output", lambda *a, **k: data.getvalue())
        check = builder["check_archive"]
        check("fixture.deb", "/" + path, mode, content)
        with pytest.raises(SystemExit):
            check("fixture.deb", "/" + path, mode ^ 0o111, content)
        with pytest.raises(SystemExit):
            check("fixture.deb", "/" + path, mode, b"different")


def test_required_input_files():
    lines = [line.split() for line in (PKG / "required.txt").read_text().splitlines()]
    for app, package, files in (("inputd", "rg35xxh_inputd", ["sticks"]),
                                ("controls", "handtop_controls", ["buttontest", "calibration", "sticklights"])):
        base = f"/usr/local/lib/rg35xxh-{app}/{package}/"
        count = len(list((TOP / "src" / app / package).glob("*.py")))
        minimum = next(int(row[2]) for row in lines if row[:2] == ["handtop-core", base + "*.py"])
        assert (10 if app == "inputd" else 14) <= minimum <= count
        for name in files:
            assert ["handtop-core", base + name + ".py", "1"] in lines


def test_stock_joypad(tmp_path, monkeypatch):
    builder = runpy.run_path(str(PKG / "build-platform-debs.py"))
    driver = tmp_path / "joypad.ko"
    driver.write_bytes(b"stock")
    check = builder["check_joypad"]
    monkeypatch.setitem(check.__globals__, "STOCK_JOYPAD", hashlib.sha256(b"stock").hexdigest())
    with pytest.raises(SystemExit, match="06d"):
        check(driver)
    driver.write_bytes(b"patched")
    check(driver)


def test_module_providers(tmp_path, monkeypatch):
    check = runpy.run_path(str(PKG / "check-modules.py"))["check_modules"]
    directory = tmp_path / "usr/lib/modules/7.2.0"
    dep = directory / "modules.dep"
    rtl = "kernel/btrtl.ko"
    usb = "extra/btusb.ko"
    providers = [rtl, "kernel/bluetooth.ko", "extra/btintel.ko", "extra/btbcm.ko", "extra/btmtk.ko"]
    for path in [usb, *providers]:
        (directory / path).parent.mkdir(exist_ok=True, parents=True)
        (directory / path).touch()
    dep.write_text(usb + ": " + " ".join(providers) + "\n" + "".join(p + ":\n" for p in providers[1:])
                   + rtl + ": kernel/bluetooth.ko\n")

    def dump(command, **kwargs):
        assert command[:3] == ["chroot", str(tmp_path), "/sbin/modprobe"]
        name = Path(command[-1]).name
        if command[-2] == "--show-exports":
            return "0x12345678 btrtl_setup_realtek\n" if name == "btrtl.ko" else "0x10000000 stub\n"
        return "0x00000001 module_layout\n" + (version if name == "btusb.ko" else "")

    monkeypatch.setattr(subprocess, "check_output", dump)
    kernel = {"module_layout": 1}
    version = "0x12345678 btrtl_setup_realtek\n"
    check(tmp_path, "7.2.0", kernel, [usb])
    with pytest.raises(SystemExit, match="module_layout"):
        check(tmp_path, "7.2.0", {"module_layout": 2}, [usb])
    version = "0x12345679 btrtl_setup_realtek\n"
    with pytest.raises(SystemExit, match="btrtl_setup_realtek"):
        check(tmp_path, "7.2.0", kernel, [usb])
    version = ""
    dep.write_text(dep.read_text().replace(rtl + " ", ""))
    with pytest.raises(SystemExit, match="btrtl"):
        check(tmp_path, "7.2.0", kernel, [usb])

    hub = "extra/snd_soc_sunxi_ahub.ko"
    (directory / hub).touch()
    dep.write_text(hub + ":\n")
    with pytest.raises(SystemExit, match="ahub_dam"):
        check(tmp_path, "7.2.0", kernel, [hub])


def test_hdmi_checks(tmp_path):
    audio = section("build/06f-hdmi-audio.sh", "# 3.", "# 4.")
    audio = audio.replace("/sbin/modprobe", "probe").replace("/sbin/modinfo", "info")
    setup = """K=. ROCKNIX_EX=. KVER=kernel
mkdir -p modules/kernel
touch modules/kernel/stock.ko
KO=(first middle last)
info() { echo vermagic; }
echo '0x00000001 symbol' >rocknix.versions
probe() { if [[ $2 == middle ]]; then return 42; fi; echo '0x00000001 symbol'; }
"""
    assert bash(tmp_path, setup.replace("== middle", "== none") + audio).returncode == 0
    assert bash(tmp_path, setup + audio).returncode == 42
    supply = section("build/06h-hdmi-5v.sh", "DTSI=", 'M="$K/')
    setup = 'T=.\ngrep() { if [[ "$*" == *regulator* ]]; then return 0; fi; return 2; }\n'
    assert bash(tmp_path, setup + supply).returncode != 0
    assert bash(tmp_path, setup.replace("return 2", "return 1") + supply).returncode == 0


def test_usb_inputs(tmp_path):
    config = (USB / "config.txt").read_text()
    (tmp_path / "rocknix.config").write_text("CONFIG_BT=m\nCONFIG_BT_RTL=m\n")
    options = "P=. K=.\n" + section("build/06i-usb-bluetooth.sh", "# 1.", "# 2.")
    (tmp_path / "config.txt").write_text(config)
    assert bash(tmp_path, options).returncode == 0
    assert bash(tmp_path, 'sed() { command sed "$@"; return 42; }\n' + options).returncode != 0
    (tmp_path / "config.txt").write_text(config.replace("CONFIG_BT_HCIBTUSB_RTL=y", ""))
    assert bash(tmp_path, options).returncode != 0


def test_manifest_and_audit(tmp_path):
    script = "build/09b-packages.sh"
    manifest = section(script, 'for d in "$PKG_OUT"/*.deb', 'echo "packages $PKG_VERSION')
    setup = 'PKG_OUT=. FFMPEG_PKGS=.\ntouch package.deb\ndpkg-deb() { return 42; }\n'
    assert bash(tmp_path, setup + manifest).returncode == 42
    valid = setup.replace("return 42", "printf 'Package: core\\nVersion: 1\\nArchitecture: arm64\\n'")
    assert bash(tmp_path, valid + manifest).returncode == 0
    assert bash(tmp_path, valid + "sha256sum() { return 42; }\n" + manifest).returncode == 42
    audit = section(script, "# Nothing classed", "# Test the installed")
    setup = 'TOP=. ROOTFS=.\npython3() { if [[ $4 == handtop-core ]]; then return 42; fi; }\n'
    assert bash(tmp_path, setup + audit).returncode != 0


def test_cached_firmware(tmp_path):
    fw = section("build/06i-usb-bluetooth.sh", "# 5.", "dpkg-deb -x")
    setup = """WORK=. ROOTFS=root P=. KVER=7.2.0 DEBIAN_SUITE=trixie
chroot_mount() { :; }
in_chroot() { exit 77; }
safe_rm() { :; }
dpkg-deb() { echo '20261124-1~bpo13+1'; }
"""
    (tmp_path / "firmware.txt").write_text("rtl_bt/test.bin\n")
    cache = tmp_path / "download/firmware-realtek_20261124-1~bpo13+1_all.deb"
    cache.parent.mkdir()
    cache.write_bytes(b"fixture")
    assert bash(tmp_path, setup + fw).returncode == 1
    digest = hashlib.sha256(cache.read_bytes()).hexdigest()
    pinned = re.sub(r"(?m)^sha=[0-9a-f]{64}$", "sha=" + digest, fw)
    assert bash(tmp_path, setup + pinned).returncode == 0
    assert bash(tmp_path, setup + 'sed() { command sed "$@"; return 42; }\n' + pinned).returncode == 42


def test_kernel_versions(monkeypatch):
    versions = runpy.run_path(str(PKG / "check-modules.py"))["kernel_versions"]
    image = struct.pack("<iiiI", 0, 12, 0, 0x12345678) + b"module_layout\0"
    for key, value in (("KERNEL_SHA256", hashlib.sha256(image).hexdigest()), ("KSYMTAB", 0), ("KCRCTAB", 12)):
        monkeypatch.setitem(versions.__globals__, key, value)
    assert versions(image) == {"module_layout": 0x12345678}
    with pytest.raises(SystemExit):
        versions(image[:-1])


@pytest.mark.parametrize("failed", ["first.ko", "helper.ko"])
def test_stock_and_cedrus_dumps(tmp_path, failed):
    block = section("build/06b-cedrus.sh", 'VKO="$T/', "# 5. Install")
    block = block[block.index("\n") + 1:].replace("/sbin/modprobe", "probe").replace("/sbin/modinfo", "info")
    setup = """K=. ROCKNIX_EX=. KVER=kernel KO=cedrus.ko VKO=helper.ko
mkdir -p modules/kernel
touch modules/kernel/first.ko modules/kernel/second.ko
info() { echo vermagic; }
probe() { if [[ $2 == *FAILED ]]; then return 42; fi; echo '0x00000001 symbol'; }
"""
    assert bash(tmp_path, setup.replace("FAILED", "absent") + block).returncode == 0
    assert bash(tmp_path, setup.replace("FAILED", failed) + block).returncode != 0
