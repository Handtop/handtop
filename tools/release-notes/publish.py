"""Upload changed notes assets, then verify the public copies without gh credentials."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from contract import (
    DOCUMENT, HASH, MAX_DOCUMENT, MAX_IMAGE, RELEASE, REPO, NotesError, asset_root,
    read_limited, require, validate,
)
from privacy import markdown_names, screen_outputs

GH_REPO = f"github.com/{REPO}"
ASSET_DEADLINE = 20
READBACK_DEADLINE = 60


def public_download(url, cap, deadline):
    timeout = min(ASSET_DEADLINE, deadline - time.monotonic())
    require(timeout > 0, "public release download deadline expired")
    helper = Path(__file__).with_name("download.py").resolve()
    try:
        response = subprocess.run([sys.executable, str(helper), url, str(cap)],
                                  capture_output=True, check=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise NotesError("public release download deadline expired") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip() if exc.stderr else ""
        raise NotesError(detail or "public release download failed") from exc
    return response.stdout


def published_assets(tag, staging):
    args = ["gh", "release", "view", tag, "--repo", GH_REPO, "--json",
            "tagName,publishedAt,isDraft,isPrerelease,assets"]
    try:
        result = subprocess.run(args, cwd=staging, check=True, timeout=30, stdout=subprocess.PIPE)
    except (OSError, subprocess.SubprocessError) as exc:
        raise NotesError(f"could not inspect release {tag} using gh") from exc
    release = json.loads(result.stdout)
    require(isinstance(release, dict) and release.get("tagName") == tag and
            isinstance(release.get("publishedAt"), str) and bool(release["publishedAt"]) and
            release.get("isDraft") is False and release.get("isPrerelease") is False,
            f"{tag} must be an existing published release without draft or prerelease flags")
    assets = release.get("assets")
    require(isinstance(assets, list) and
            all(isinstance(asset, dict) and isinstance(asset.get("name"), str) for asset in assets),
            "gh did not return a release asset list")
    return {asset["name"]: asset for asset in assets}


def asset_matches(asset, url, name, expected, deadline):
    if not asset or asset.get("state") == "starter":
        return False
    digest = asset.get("digest")
    if isinstance(digest, str) and re.fullmatch(f"sha256:{HASH}", digest, re.I):
        return digest.lower() == f"sha256:{hashlib.sha256(expected).hexdigest()}"
    cap = MAX_DOCUMENT if name == DOCUMENT else MAX_IMAGE
    return public_download(url, cap, deadline) == expected


def publish(folder, release):
    require(re.fullmatch(RELEASE, release), "publish to the supported release only")
    _, images = validate(folder, release)
    names = sorted(images) + [DOCUMENT]
    with TemporaryDirectory(prefix="handtop-notes-publish-") as work:
        staging = Path(work) / "upload"
        readback = Path(work) / "readback"
        staging.mkdir()
        readback.mkdir()

        # Check the exact snapshot that gh and public verification will use.
        payloads = {name: read_limited(folder / name, MAX_DOCUMENT if name == DOCUMENT else MAX_IMAGE)
                    for name in names}
        for name, data in payloads.items():
            (staging / name).write_bytes(data)
        for name in markdown_names(release):
            source = folder / name
            if source.exists():
                (staging / name).write_bytes(source.read_bytes())
        _, snapshot_images = validate(staging, release)
        require(images == snapshot_images, "generated notes changed while preparing the upload")
        screen_outputs(staging, release)

        tag = f"v{release}"
        existing = published_assets(tag, staging)
        urls = {name: f"{asset_root(release)}/{name}" for name in names}
        deadline = time.monotonic() + READBACK_DEADLINE
        changed = [name for name in names
                   if not asset_matches(existing.get(name), urls[name], name, payloads[name], deadline)]
        for name in changed:
            argv = ["gh", "release", "upload", tag, "--repo", GH_REPO, "--clobber", name]
            try:
                subprocess.run(argv, cwd=staging, check=True, timeout=120)
            except (OSError, subprocess.SubprocessError) as exc:
                raise NotesError(f"could not upload {name} using gh") from exc

        deadline = time.monotonic() + READBACK_DEADLINE
        for name, expected in payloads.items():
            raw = public_download(urls[name], len(expected), deadline)
            require(raw == expected, f"public copy of {name} differs from the upload")
            (readback / name).write_bytes(raw)
        validate(readback, release)
    return names
