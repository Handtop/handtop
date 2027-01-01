"""Exercise the outgoing package's downgrade hook in a private root."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[3]
MIXER = "/etc/alsa-card-profile/mixer/paths/analog-output-speaker.conf"
RULE = "/etc/wireplumber/wireplumber.conf.d/54-handtop-mono.conf"
OLD = "/etc/wireplumber/wireplumber.conf.d/50-rg35xxh.conf"


DEFAULTS = ["/" + f.relative_to(ROOT / "overlay").as_posix()
            for folder in ("alsa-card-profile/mixer/paths", "wireplumber/wireplumber.conf.d")
            for f in (ROOT / "overlay/etc" / folder).glob("*.conf") if f.name != "50-rg35xxh.conf"]


@pytest.fixture
def postrm():
    spec = importlib.util.spec_from_file_location("build_debs", ROOT / "build/pkg/build-debs.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    return builder.maintainer_scripts("handtop-core", [OLD] + DEFAULTS, {})["postrm"]


def copy_config(root, path):
    target = root / path[1:]
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "overlay" / path[1:], target)
    return target


@pytest.mark.skipif(not shutil.which("dash"), reason="needs dash")
def test_only_unchanged_new_rules_go(tmp_path, postrm):
    mixer, rule, old = [copy_config(tmp_path, path) for path in (MIXER, RULE, OLD)]
    rule.write_text("my setting")
    # The test's working directory stands in for the card, including on MSYS.
    script = tmp_path / "postrm"
    script.write_text('DPKG_ROOT=.\ndpkg() { [ "$2" = 0.6.5 ]; }\n' + postrm, newline="\n")
    for version in ("0.6.7", "0.6.5", "0.6.5"):
        subprocess.run(["dash", "postrm", "upgrade", version], cwd=tmp_path, check=True, timeout=10)
        assert mixer.exists() == (version == "0.6.7")
        assert rule.read_text() == "my setting" and old.is_file()


@pytest.mark.skipif(not shutil.which("dpkg"), reason="needs Debian dpkg")
@pytest.mark.parametrize("edited", [False, True])
def test_dpkg_upgrade_back_and_forward_again(tmp_path, postrm, edited):
    root = tmp_path / "root"
    (root / "var/lib/dpkg").mkdir(parents=True)
    (root / "var/lib/dpkg/status").touch()
    for version in ("0.6.5", "0.6.6"):
        tree = tmp_path / version
        control = tree / "DEBIAN"
        control.mkdir(parents=True)
        (control / "control").write_text(f"Package: handtop-core\nVersion: {version}\nArchitecture: all\n"
                                         "Maintainer: Test <test@example.org>\nDescription: test\n")
        files = [OLD] if version == "0.6.5" else [OLD] + DEFAULTS
        for path in files:
            copy_config(tree, path)
        (control / "conffiles").write_text("".join(p + "\n" for p in files))
        if version == "0.6.6":
            hook = control / "postrm"
            hook.write_text('#!/bin/sh\n[ "$DPKG_ROOT" = "$TEST_ROOT" ] || exit 1\n' + postrm)
            hook.chmod(0o755)
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(tree)], check=True, timeout=30)

    for i, v in enumerate(("0.6.5", "0.6.6", "0.6.5", "0.6.6")):
        subprocess.run(["dpkg", f"--root={root}", "--force-not-root", "--force-script-chrootless",
                        "--force-confdef", "--force-confold", "-i", str(tmp_path / (v + ".deb"))],
                       env=dict(os.environ, TEST_ROOT=str(root)), timeout=30, check=True)
        for path in DEFAULTS:
            if not edited or i < 2 or path != RULE:
                assert (root / path[1:]).exists() == (v == "0.6.6")
        assert (root / OLD[1:]).is_file()
        if edited and i == 1:
            (root / RULE[1:]).write_text("my setting")
        if edited and i >= 2:
            assert (root / RULE[1:]).read_text() == "my setting"
