"""Build the public GitHub notes and Update assets from release inputs."""

from dataclasses import dataclass
import hashlib
from html import escape, unescape
from io import BytesIO
import json
import re
from tempfile import TemporaryDirectory
import tomllib
from pathlib import Path
from urllib.parse import unquote

from changelog import app_sections, inline, markdown_lines, read_release
from contract import (
    DOCUMENT, GITHUB, HASH, IMAGE_NAME, MAX_HEIGHT, MAX_IMAGE, MAX_WIDTH,
    RELEASE, NotesError, asset_root, pillow, require, validate,
)

TOP = Path(__file__).resolve().parents[2]
DISCLAIMER = (
    "Handtop is an unofficial hobby project with no affiliation with Anbernic, ROCKNIX, "
    "LibreELEC, Debian, Microsoft or Nintendo. See the disclaimer in the README."
)
PRIVATE = re.compile(
    r"(?:file://|\b[A-Z]:(?:\\|/(?!/))|\\\\[\w.]|(?<![\w./-])/(?:home|users|mnt|media|private|tmp)/[\w.])"
    r"|(?:\b(?:localhost|[\w-]+\.(?:local|internal|lan))\b)"
    r"|(?:\b(?:10|127|192\.168|172\.(?:1[6-9]|2\d|3[01])|169\.254)\.(?:\d{1,3}\.)?\d{1,3}\b)"
    r"|(?:[\w.+-]+@[\w.-]+\.[a-z]{2,})",
    re.I,
)


def check_public(text):
    require(not PRIVATE.search(unquote(unescape(text))),
            "public notes contain a local path, private address, machine name or email address")


def public_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for field in value.values():
            yield from public_strings(field)
    elif isinstance(value, list):
        for field in value:
            yield from public_strings(field)


@dataclass
class Model:
    name: str
    slug: str
    status: str
    confirmed: str
    details: str

    @property
    def supported(self):
        return self.status == "Supported"


@dataclass
class DiskImage:
    model: Model
    ram: str
    name: str
    sha256: str


def read_models(path, release):
    models = []
    in_table = False
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line == "## Models":
            in_table = True
        elif in_table and line.startswith("## "):
            break
        elif in_table and line.startswith("|"):
            columns = [cell.strip() for cell in line.strip("|").split("|")]
            if columns[0] == "Model" or columns[0].startswith("-"):
                continue
            require(len(columns) == 5, "invalid model row in ports/README.md")
            name, _, status, confirmed, details = columns
            match = re.fullmatch(r"\[[^\]]+\]\((testing/[a-z0-9-]+\.md)\)", details)
            require(match, "expected model details under ports/testing/")
            slug = Path(match[1]).stem.removesuffix("-baseline")
            models.append(Model(name, slug, status.strip("*"), inline(confirmed, release)[1],
                                f"{GITHUB}/blob/v{release}/ports/{match[1]}"))
    require(models and any(model.supported for model in models), "no supported models in ports/README.md")
    require(len({model.slug for model in models}) == len(models), "duplicate model in ports/README.md")
    return models


def read_disks(folder, release, models):
    pattern = re.compile(
        rf"handtop-\d{{8}}-v{re.escape(release)}(?:-([a-z0-9]+(?:-[a-z0-9]+)*?))?(-DDR3)?\.img\.xz"
    )
    found = {}
    for sidecar in sorted(folder.glob("*.img.xz.sha256")):
        name = sidecar.name.removesuffix(".sha256")
        match = pattern.fullmatch(name)
        require(match, "expected sidecars for the requested release and a Handtop image name")
        slug, ddr3 = match.groups()
        key = (slug or "rg35xx-h", "DDR3" if ddr3 else "DDR4")
        require(key not in found, "duplicate image for a model and RAM type")
        require((folder / name).is_file(), f"missing image for {key[0]} ({key[1]})")
        checksum = re.fullmatch(rf"({HASH})[ \t]+\*?{re.escape(name)}",
                                sidecar.read_text(encoding="utf-8-sig").strip(), re.I)
        require(checksum, f"expected SHA-256 and image basename for {key[0]} ({key[1]})")
        found[key] = (name, checksum[1].lower())

    disks = []
    for model in models:
        for ram in ("DDR4", "DDR3"):
            require((model.slug, ram) in found, f"missing {ram} checksum for {model.name}")
            disks.append(DiskImage(model, ram, *found.pop((model.slug, ram))))
    require(not found, "image present for a model missing from ports/README.md")
    return disks


def read_packages(folder, release):
    published = f"handtop-v{release}-packages.txt"
    path = folder / published
    if not path.exists():
        path = folder / "packages.txt"
    manifest = path.read_text(encoding="utf-8-sig").splitlines()
    row = re.compile(rf"([\w.+-]+)\s+([0-9A-Za-z.+:~\-]+)\s+(all|arm64)\s+{HASH}")
    matches = [row.fullmatch(line) for line in manifest if line.strip()]
    require(matches and all(matches), "invalid packages.txt manifest row")
    require(any(match[1] == "handtop" and match[2] == release for match in matches),
            "packages.txt does not list the requested Handtop release")
    return published


def encode_image(source, resize=None):
    image = pillow()
    try:
        with image.open(source) as original:
            from PIL import ImageOps
            original = ImageOps.exif_transpose(original)
            original.thumbnail(resize or (MAX_WIDTH, MAX_HEIGHT), image.Resampling.LANCZOS)
            mode = "RGBA" if "A" in original.getbands() or "transparency" in original.info else "RGB"
            pixels = image.new(mode, original.size)
            pixels.paste(original.convert(mode))
    except (OSError, SyntaxError, image.DecompressionBombError) as exc:
        raise NotesError("could not decode a notes artwork source") from exc

    result = BytesIO()
    pixels.save(result, "PNG", optimize=True)
    if result.tell() <= MAX_IMAGE:
        return result.getvalue(), "png", pixels.size

    # Transparent artwork that needs JPEG uses a white background.
    rgb = image.new("RGB", pixels.size, "white")
    rgb.paste(pixels, mask=pixels.getchannel("A") if pixels.mode == "RGBA" else None)
    result = BytesIO()
    rgb.save(result, "JPEG", quality=90, subsampling=2)
    if result.tell() > MAX_IMAGE:
        rgb.thumbnail((1024, 576), image.Resampling.LANCZOS)
        result = BytesIO()
        rgb.save(result, "JPEG", quality=90, subsampling=2)
    require(result.tell() <= MAX_IMAGE, "JPEG artwork exceeds 1 MiB after re-encoding")
    return result.getvalue(), "jpg", rgb.size


def artwork(spec, source_dir, dest, suffix):
    require(isinstance(spec, dict), "artwork must be a TOML table")
    name, alt = spec.get("file"), spec.get("alt")
    require(isinstance(name, str) and name and isinstance(alt, str) and alt.strip(),
            "each artwork entry needs a file and alt text")
    require(len(alt) <= 120 and not re.search(r"[\r\n]", alt),
            "image alt must be one line of at most 120 characters")
    check_public(alt)
    data, extension, (width, height) = encode_image(source_dir / name)
    file = f"handtop-notes-{suffix}.{extension}"
    (dest / file).write_bytes(data)
    return dict(file=file, sha256=hashlib.sha256(data).hexdigest(), bytes=len(data),
                width=width, height=height, alt=alt)


@dataclass
class NotesInput:
    cover: dict | None
    screenshots: list[dict]
    tested: list[str]
    test_required_tested: list[str]
    test_required_focus: list[str]

    @classmethod
    def load(cls, path, release):
        config = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path else {}
        require(not config.keys() - cls.__annotations__.keys(), "unknown notes.toml key")
        screenshots = config.get("screenshots", [])
        require(isinstance(screenshots, list) and len(screenshots) <= 8,
                "screenshots must contain at most eight entries")
        evidence = []
        for key in ("tested", "test_required_tested", "test_required_focus"):
            lines = config.get(key, [])
            require(isinstance(lines, list) and
                    all(isinstance(line, str) and line.strip() and "\n" not in line and "\r" not in line
                        for line in lines), f"{key} must be an array of single-line results")
            evidence.append([inline(line, release)[1] for line in lines])
        return cls(config.get("cover"), screenshots, *evidence)


def github_caption(image):
    return re.sub(r"([\\\[\]`*_!])", r"\\\1", escape(image["alt"], quote=False))


def github_art(image, assets):
    return f"![{github_caption(image)}]({assets}/{image['file']})"


def markdown_table(disks, with_model):
    headings = ["File", "SHA-256"]
    if with_model:
        headings.insert(0, "Model")
    yield "| " + " | ".join(headings) + " |"
    yield "|" + "---|" * len(headings)
    for disk in disks:
        model = disk.model.name + (" (DDR3)" if disk.ram == "DDR3" else "")
        label = f"{model} | " if with_model else ""
        yield f"| {label}{disk.name} | `{disk.sha256}` |"


def migration_section():
    guide = (TOP / "docs/migrate.md").read_text(encoding="utf-8")
    command = re.search(r"^```sh\n(.+)\n```$", guide, re.M)
    require(command, "cannot find the migration one-liner in docs/migrate.md")
    return [
        "### On v0.4.0 or v0.4.1? Move over without reflashing",
        "",
        "Charge the handheld, connect Wi-Fi and paste this one line into Terminal.",
        "",
        command[0],
        "",
        "The command checks Handtop's archive signature and installs the bridge release. "
        "After it finishes, open **Apps → Update** and check again for the latest release. "
        "Cards older than v0.4.0 need a fresh flash.",
        "",
        f"[Migration instructions]({GITHUB}/blob/main/docs/migrate.md)",
        "",
    ]


def model_status(models, release):
    lines = ["| Model | Status | Newest image confirmed |", "|---|---|---|"]
    for model in models:
        lines.append(f"| [{model.name}]({model.details}) | {model.status} | {model.confirmed} |")
    lines.extend(["", f"[Testing guide]({GITHUB}/blob/v{release}/docs/testing.md) · "
                      f"[Model status]({GITHUB}/blob/v{release}/ports/README.md)", ""])
    return lines


def supported_markdown(release, data, changes, screenshots, notes, models, disks, packages):
    pre_release = f"[Handtop v{release} — Test required]({GITHUB}/releases/tag/v{release}-test)"
    assets = asset_root(release)
    supported = [model for model in models if model.supported]
    testing = [model for model in models if not model.supported]
    lines = []
    if "cover" in data:
        lines.extend([github_art(data["cover"], assets), ""])
    if testing:
        support_names = ", ".join(model.name for model in supported)
        lines.extend(["> [!IMPORTANT]",
                      f"> **These images are for {support_names}.** "
                      f"Get images for other models from {pre_release}.", ""])
    lines.extend([escape(data["summary"], quote=False), "", "### Already on Handtop v0.5.x or later?",
                  "", "Open **Apps → Update → Check for updates**, then **Download** and "
                  "**Restart and install**. Your files and settings stay on the card.", ""])
    lines.extend(migration_section())
    stable_disks = [disk for disk in disks if disk.model.supported]
    lines.extend(["### New install", ""])
    for disk in stable_disks:
        label = f"{disk.model.name} ({disk.ram})"
        lines.append(f"- **{label}:** `{disk.name}`")
    lines.extend(["", "Try the DDR4 image first. If the handheld shows no sign of power-on, try "
                  "the DDR3 image for the same model.", "",
                  "Flash with balenaEtcher or Rufus and boot from TF1. To set Wi-Fi or the "
                  "timezone before the first boot, edit `wifi.txt` on the boot drive. "
                  "Log in with `rg` / `rg35xxh`. Use Apps → **Enable SSH** to turn on SSH.", ""])
    lines.extend(markdown_table(stable_disks, with_model=len(supported) > 1))
    lines.extend(["", f"`{packages}` lists the release's Handtop and FFmpeg packages with SHA-256.", "",
                  "### Model status", ""])
    if testing:
        lines.extend([f"Images for models awaiting confirmation are in {pre_release}.", ""])
    lines.extend(model_status(models, release))
    lines.extend([f"### What's new in v{release}", ""])
    for change in changes:
        if change.known:
            continue
        source = ([change.first] if change.bullet else []) + change.rest
        lines.extend(markdown_lines(source, release))
        for image in screenshots.get(change.heading, []):
            lines.extend(["", "  " + github_art(image, assets), "", "  " + github_caption(image)])
    if notes.tested:
        lines.extend(["", "**Tested:**", "", *(f"- {line}" for line in notes.tested)])
    if data.get("known_issues") or testing:
        lines.extend(["", "### Known issues", ""])
        for change in changes:
            if change.known:
                lines.extend(markdown_lines([change.first, *change.rest], release))
        if testing:
            lines.append("- **Test required models:** features may still need confirmation. Keep your stock card.")
    lines.extend(["", "### Disclaimer", "", DISCLAIMER, "", "Full history in `CHANGELOG.md`."])
    return "\n".join(lines) + "\n"


def test_markdown(release, notes, models, disks):
    release_page = f"{GITHUB}/releases/tag/v{release}"
    repository = f"{GITHUB}/blob/v{release}"
    names = ", ".join(model.name for model in models)
    lines = [
        f"**Handtop on {names}.**", "",
        f"These images use the same code and packages as [Handtop v{release}]({release_page}), "
        "with settings for each model drawn from documented public sources. The models below "
        "still need confirmation on hardware. Keep your stock firmware card.", "",
    ]
    lines.extend(model_status(models, release))
    lines.extend([
        "Already on a Handtop test image? Check for the release in **Apps → Update**.", "",
        "### What to expect", "",
        "Please report problems with buttons, display, sleep or other features in the test checklist.", "",
        "### Become a tester", "",
        "1. Download the image and its `.sha256`. Try DDR4 first, then DDR3 if the handheld shows no sign of power-on.",
        "2. Flash with balenaEtcher or Rufus. Edit `wifi.txt` on the boot drive to set Wi-Fi and `TIMEZONE=`.",
        f"3. Follow the [test checklist]({repository}/ports/testing/checklist.md).",
        "4. Send any problems from **Apps → Reporter**. You can review the report before sending it.",
        f"5. Send your results with the [Test report form]({GITHUB}/issues/new?template=test-report.yml).", "",
        f"See the [testing guide]({repository}/docs/testing.md). Fixes arrive through **Apps → Update**.", "",
        "### Images", "",
    ])
    lines.extend(markdown_table([disk for disk in disks if not disk.model.supported], with_model=True))
    lines.extend(["", "Log in with `rg` / `rg35xxh`. Use Apps → **Enable SSH** to turn on SSH."])
    if notes.test_required_tested:
        lines.extend(["", "### Tested", "", *(f"- {line}" for line in notes.test_required_tested)])
    if notes.test_required_focus:
        lines.extend(["", "### Please check especially", "", *(f"- {line}" for line in notes.test_required_focus)])
    lines.extend(["", "### Disclaimer", "", DISCLAIMER])
    return "\n".join(lines) + "\n"


def generate(release, changelog, ports, images, config, output):
    require(re.fullmatch(RELEASE, release), "use a release version such as 0.6.4")
    summary, changes = read_release(changelog, release)
    models = read_models(ports, release)
    testing = [model for model in models if not model.supported]
    disks = read_disks(images, release, models)
    packages = read_packages(images, release)
    notes = NotesInput.load(config, release)
    screenshots = {}
    with TemporaryDirectory(prefix="handtop-notes-", dir=output.parent) as work:
        stage = Path(work)
        source_dir = config.parent if config else images
        document = dict(schema=1, release=release, title=f"Handtop v{release}", summary=summary)
        if notes.cover is not None:
            document["cover"] = artwork(notes.cover, source_dir, stage, "cover")
        for number, spec in enumerate(notes.screenshots, 1):
            item = spec.get("item") if isinstance(spec, dict) else None
            matches = [change for change in changes if change.heading == item
                       and not change.known and not change.builders]
            require(len(matches) == 1, "screenshot item must name exactly one user-facing CHANGELOG heading")
            screenshots.setdefault(item, []).append(artwork(spec, source_dir, stage, number))
        document["sections"], known = app_sections(changes, screenshots, release)
        if known:
            document["known_issues"] = known
        raw = json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n"
        # Scan decoded text as well as the Markdown written below, including alt text.
        check_public(" ".join(public_strings(document)))
        (stage / DOCUMENT).write_text(raw, encoding="utf-8", newline="\n")
        validate(stage, release)
        primary = f"handtop-v{release}-release-notes.md"
        prerelease = f"handtop-v{release}-test-required-notes.md"
        markdown = {primary: supported_markdown(release, document, changes, screenshots, notes,
                                                models, disks, packages)}
        if testing:
            markdown[prerelease] = test_markdown(release, notes, testing, disks)
        for name, content in markdown.items():
            check_public(content)
            (stage / name).write_text(content, encoding="utf-8", newline="\n")

        output.mkdir(exist_ok=True)
        new_names = {file.name for file in stage.iterdir()}
        for name in sorted(new_names - {DOCUMENT}) + [DOCUMENT]:
            (stage / name).replace(output / name)
        for file in output.iterdir():
            if file.name not in new_names and (IMAGE_NAME.fullmatch(file.name) or file.name == prerelease):
                file.unlink()
    return output / primary
