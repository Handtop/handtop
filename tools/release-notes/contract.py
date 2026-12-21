"""Schema 1 validation shared by generation, preview and publication."""

import hashlib
from io import BytesIO
import json
import re
from urllib.parse import urlsplit

REPO = "Handtop/handtop"
GITHUB = f"https://github.com/{REPO}"
DOCUMENT = "handtop-notes.json"
RELEASE = r"[0-9]+\.[0-9]+\.[0-9]+"
MAX_DOCUMENT = 64 * 1024
MAX_IMAGE = 1024 * 1024
MAX_IMAGES_BYTES = 6 * MAX_IMAGE
MAX_WIDTH, MAX_HEIGHT = 1280, 720
HASH = r"[0-9a-f]{64}"
IMAGE_NAME = re.compile(r"handtop-notes-(cover|[1-8])\.(png|jpg)")


class NotesError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise NotesError(message)


def asset_root(release):
    return f"{GITHUB}/releases/download/v{release}"


def read_limited(path, cap):
    with path.open("rb") as stream:
        data = stream.read(cap + 1)
    require(len(data) <= cap, f"{path.name} exceeds {cap} bytes")
    return data


def pillow():
    try:
        from PIL import Image
    except ImportError as exc:
        raise NotesError("Artwork requires Pillow (python -m pip install Pillow)") from exc
    return Image


def list_field(value, minimum, maximum, field):
    require(isinstance(value, list) and minimum <= len(value) <= maximum,
            f"{field} must contain {minimum}–{maximum} entries")
    return value


def object_field(value, field):
    require(isinstance(value, dict), f"{field} must be an object")
    return value


def https_link(url):
    try:
        parts = urlsplit(url)
        _ = parts.port  # Reject malformed ports.
        return (url.startswith("https://") and bool(parts.hostname) and
                parts.username is None and parts.password is None and
                not re.search(r"[\s\x00-\x20\x7f\\]", url))
    except ValueError:
        return False


class Document:
    def __init__(self, data, release):
        self.text_size = 0
        self.images = {}
        self.image_bytes = 0
        doc = object_field(data, "document")
        require(type(doc.get("schema")) is int and doc["schema"] == 1,
                "schema must be the integer 1")
        require(doc.get("release") == release, "document release does not match the requested release")
        self.string(doc.get("title"), 80, "title")
        self.string(doc.get("summary"), 400, "summary")
        if "cover" in doc:
            self.image(doc["cover"], cover=True)
        for section in list_field(doc.get("sections"), 1, 24, "sections"):
            object_field(section, "section")
            self.string(section.get("heading"), 100, "section heading")
            self.blocks(section.get("blocks"), in_toggle=False)
        if "known_issues" in doc:
            self.items(doc["known_issues"], minimum=0, maximum=12, depth=1)

    def string(self, value, maximum, field):
        require(isinstance(value, str) and len(value) <= maximum,
                f"{field} must be a string of at most {maximum} characters")
        require(not any(0xD800 <= ord(char) <= 0xDFFF for char in value),
                f"{field} contains invalid Unicode")
        self.text_size += len(value)
        require(self.text_size <= 30_000, "document text exceeds 30,000 characters")
        return len(value)

    def runs(self, value):
        length = 0
        for run in list_field(value, 0, 40, "rich-text runs"):
            if isinstance(run, str):
                length += self.string(run, 1000, "rich text")
                continue
            object_field(run, "rich-text run")
            length += self.string(run.get("text"), 1000, "run text")
            for style in ("bold", "italic", "code"):
                if style in run:
                    require(type(run[style]) is bool, f"{style} must be a boolean")
            if "link" in run:
                self.string(run["link"], 300, "link URL")
                require(https_link(run["link"]), "links must use https:// with a host")
        require(length <= 1000, "rich text exceeds 1,000 characters")

    def items(self, value, minimum, maximum, depth):
        for item in list_field(value, minimum, maximum, "list items"):
            object_field(item, "list item")
            self.runs(item.get("text"))
            if "items" in item:
                require(depth == 1, "list exceeds two levels")
                self.items(item["items"], minimum=0, maximum=30, depth=2)

    def blocks(self, value, in_toggle):
        for block in list_field(value, 1, 20 if in_toggle else 40, "blocks"):
            object_field(block, "block")
            kind = block.get("type")
            require(isinstance(kind, str), "block type must be a string")
            if kind == "paragraph":
                self.runs(block.get("text"))
            elif kind == "heading":
                self.string(block.get("text"), 100, "block heading")
            elif kind == "list":
                self.items(block.get("items"), minimum=1, maximum=30, depth=1)
            elif kind == "toggle":
                require(not in_toggle, "toggle inside a toggle")
                self.string(block.get("title"), 100, "toggle title")
                self.blocks(block.get("blocks"), in_toggle=True)
            elif kind == "image":
                self.image(block, cover=False)

    def image(self, entry, cover):
        object_field(entry, "image")
        name = entry.get("file")
        match = IMAGE_NAME.fullmatch(name) if isinstance(name, str) else None
        require(match and (match[1] == "cover") == cover, "invalid notes image file name")
        section_images = sum(not file.startswith("handtop-notes-cover.") for file in self.images)
        require((cover or section_images < 8) and name not in self.images,
                "too many or repeated images (a cover and at most eight section images)")
        for key, cap in (("bytes", MAX_IMAGE), ("width", MAX_WIDTH), ("height", MAX_HEIGHT)):
            value = entry.get(key)
            require(type(value) is int and 1 <= value <= cap, f"image {key} outside 1–{cap}")
        digest = entry.get("sha256")
        require(isinstance(digest, str) and re.fullmatch(HASH, digest, re.I), "invalid image SHA-256")
        self.string(entry.get("alt"), 120, "image alt")
        self.image_bytes += entry["bytes"]
        require(self.image_bytes <= MAX_IMAGES_BYTES, "images exceed 6 MiB in total")
        self.images[name] = entry


def validate_jpeg_markers(raw, name):
    # A scan's entropy data can contain stuffed FF bytes and restart markers.
    # All other markers end the scan, including SOS when another scan follows.
    offset = 2  # SOI was checked by the caller.
    in_scan = False
    while offset < len(raw):
        if in_scan:
            offset = raw.find(b"\xff", offset)
        require(offset >= 0 and raw[offset] == 0xFF, f"{name}: invalid JPEG marker stream")
        while offset < len(raw) and raw[offset] == 0xFF:
            offset += 1
        require(offset < len(raw), f"{name}: incomplete JPEG marker")
        marker = raw[offset]
        offset += 1
        if in_scan and (marker == 0 or 0xD0 <= marker <= 0xD7):
            continue
        if marker == 0xD9:  # EOI
            require(offset == len(raw), f"{name}: bytes after JPEG EOI")
            return
        require(marker != 0xFE and not 0xE1 <= marker <= 0xEF,
                f"{name}: unexpected JPEG metadata")
        require(marker not in (0, 0xD8) and not 0xD0 <= marker <= 0xD7,
                f"{name}: invalid JPEG marker")
        if marker == 0x01:  # TEM has no payload.
            in_scan = False
            continue
        require(offset + 2 <= len(raw), f"{name}: incomplete JPEG segment")
        length = int.from_bytes(raw[offset:offset + 2], "big")
        require(2 <= length <= len(raw) - offset, f"{name}: invalid JPEG segment length")
        if marker == 0xE0:
            require(length == 16 and raw[offset + 2:offset + 7] == b"JFIF\0",
                    f"{name}: unexpected JPEG APP0 segment")
        in_scan = marker == 0xDA
        offset += length
    raise NotesError(f"{name}: missing JPEG EOI")


def validate_image(path, entry):
    raw = read_limited(path, entry["bytes"])
    require(len(raw) == entry["bytes"], f"{path.name}: wrong byte count")
    require(hashlib.sha256(raw).hexdigest() == entry["sha256"].lower(), f"{path.name}: SHA-256 mismatch")
    if raw.startswith(b"\xff\xd8"):
        validate_jpeg_markers(raw, path.name)
    image = pillow()
    try:
        with image.open(BytesIO(raw), formats=("PNG", "JPEG")) as picture:
            require(picture.size == (entry["width"], entry["height"]),
                    f"{path.name}: wrong pixel dimensions")
            require(getattr(picture, "n_frames", 1) == 1, f"{path.name}: animated artwork")
            picture.verify()
        with image.open(BytesIO(raw)) as picture:
            picture.load()
            if picture.format == "PNG":
                # Permit image data and transparency. Inspect chunks in addition to
                # Pillow's decoded fields so unrecognized metadata cannot slip through.
                offset = 8
                while offset < len(raw):
                    kind = raw[offset + 4:offset + 8]
                    require(kind in {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"},
                            f"{path.name}: unexpected PNG chunk or metadata")
                    offset += 12 + int.from_bytes(raw[offset:offset + 4], "big")
                    if kind == b"IEND":
                        break
                require(kind == b"IEND" and offset == len(raw), f"{path.name}: invalid PNG ending")
    except (OSError, SyntaxError, image.DecompressionBombError) as exc:
        raise NotesError(f"{path.name}: invalid PNG or JPEG content") from exc


def validate(folder, release):
    require(re.fullmatch(RELEASE + r"(?:-test)?", release), "invalid release identifier")
    raw = read_limited(folder / DOCUMENT, MAX_DOCUMENT)
    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=reject_constant)
    except (ValueError, RecursionError) as exc:
        raise NotesError("malformed UTF-8 JSON document") from exc
    document = Document(data, release)
    for name, entry in document.images.items():
        validate_image(folder / name, entry)
    return data, document.images


def reject_constant(value):
    raise NotesError(f"{value} is not a JSON value")
