"""Upload only the notes assets, then verify the public copies without gh credentials."""

from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import HTTPRedirectHandler, build_opener

from contract import (
    DOCUMENT, MAX_DOCUMENT, MAX_IMAGE, RELEASE, REPO, NotesError, asset_root,
    read_limited, require, validate,
)


class HTTPSRedirects(HTTPRedirectHandler):
    max_redirections = 3
    max_repeats = 1

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        require(newurl.startswith("https://"), "release download redirected away from HTTPS")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def public_download(url, cap):
    opener = build_opener(HTTPSRedirects())
    with opener.open(url, timeout=20) as response:
        data = response.read(cap + 1)
    require(len(data) <= cap, "public release asset exceeds its size limit")
    return data


def publish(folder, release):
    require(re.fullmatch(RELEASE, release), "publish to the supported release only")
    _, images = validate(folder, release)
    names = sorted(images) + [DOCUMENT]
    with TemporaryDirectory(prefix="handtop-notes-publish-") as work:
        staging = Path(work) / "upload"
        readback = Path(work) / "readback"
        staging.mkdir()
        readback.mkdir()

        # Validate the exact snapshot passed to gh, including on an overlapping local rerun.
        payloads = {name: read_limited(folder / name, MAX_DOCUMENT if name == DOCUMENT else MAX_IMAGE)
                    for name in names}
        for name, data in payloads.items():
            (staging / name).write_bytes(data)
        _, snapshot_images = validate(staging, release)
        require(images == snapshot_images, "generated notes changed while preparing the upload")

        for name in names:
            argv = ["gh", "release", "upload", f"v{release}", "--repo", REPO,
                    "--clobber", str(staging / name)]
            try:
                subprocess.run(argv, check=True, timeout=120)
            except (OSError, subprocess.SubprocessError) as exc:
                raise NotesError(f"could not upload {name} using gh") from exc

        for name, expected in payloads.items():
            (readback / name).write_bytes(public_download(f"{asset_root(release)}/{name}", len(expected)))
        validate(readback, release)
        for name, expected in payloads.items():
            require((readback / name).read_bytes() == expected, f"public copy of {name} differs from the upload")
    return names
