"""Validate and fetch display-only release notes in the desktop user's process."""
import hashlib
import json
import os
import re
import stat
import subprocess
import threading
from urllib.parse import urlsplit

BASE_URL = "https://github.com/Handtop/handtop/releases/download/v"
DOCUMENT_BYTES = 64 * 1024
IMAGE_BYTES = 1024 * 1024
MAX_IMAGES_BYTES = 6 * IMAGE_BYTES
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_CHUNKS = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"}


class InvalidNotes(ValueError):
    pass


def supported_release(release):
    return isinstance(release, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", release) is not None


def _object(value):
    if not isinstance(value, dict):
        raise InvalidNotes("expected an object")
    return value


def _array(value, limit, minimum=0):
    if not isinstance(value, list) or not minimum <= len(value) <= limit:
        raise InvalidNotes("invalid array")
    return value


def _integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise InvalidNotes("invalid integer")
    return value


class _Validator:
    def __init__(self):
        self.characters = 0
        self.images = {}
        self.image_bytes = 0

    def text(self, value, limit=None):
        if not isinstance(value, str) or (limit is not None and len(value) > limit):
            raise InvalidNotes("invalid text")
        value.encode("utf-8")  # Escaped lone surrogates aren't Unicode text.
        self.characters += len(value)
        if self.characters > 30_000:
            raise InvalidNotes("too much text")
        return value

    def rich_text(self, value):
        runs = []
        for run in _array(value, 40):
            if isinstance(run, str):
                run = {"text": run}
            run = _object(run)
            normalized = {"text": self.text(run.get("text"))}
            for flag in ("bold", "italic", "code"):
                if flag in run:
                    if type(run[flag]) is not bool:
                        raise InvalidNotes("invalid style")
                    normalized[flag] = run[flag]
            if "link" in run:
                url = self.text(run["link"], 300)
                if not url.startswith("https://") or re.search(r"[\s\\\x00-\x1f\x7f]", url):
                    raise InvalidNotes("invalid link")
                parts = urlsplit(url)
                if not parts.hostname:
                    raise InvalidNotes("missing link host")
                if parts.username is not None:
                    raise InvalidNotes("link contains user information")
                _ = parts.port  # Reject malformed ports.
                normalized.update(link=url, host=parts.hostname)
            runs.append(normalized)
        if sum(len(run["text"]) for run in runs) > 1000:
            raise InvalidNotes("rich text is too long")
        return runs

    def items(self, value, limit, minimum=0, nested=False):
        items = []
        for item in _array(value, limit, minimum):
            item = _object(item)
            normalized = {"text": self.rich_text(item.get("text"))}
            if "items" in item:
                if nested:
                    raise InvalidNotes("list nesting is too deep")
                normalized["items"] = self.items(item["items"], 30, nested=True)
            items.append(normalized)
        return items

    def image(self, value, cover=False):
        value = _object(value)
        name, digest = value.get("file"), value.get("sha256")
        suffix = "cover" if cover else "[1-8]"
        if (not isinstance(name, str)
                or not re.fullmatch(rf"handtop-notes-{suffix}\.(png|jpg)", name)
                or name in self.images):
            raise InvalidNotes("invalid or duplicate image filename")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
            raise InvalidNotes("invalid image digest")
        image = {"file": name, "sha256": digest.lower(),
                 "width": _integer(value.get("width"), 1, 1280),
                 "height": _integer(value.get("height"), 1, 720),
                 "bytes": _integer(value.get("bytes"), 1, IMAGE_BYTES),
                 "alt": self.text(value.get("alt"), 120)}
        self.images[name] = image
        self.image_bytes += image["bytes"]
        if len(self.images) > (9 if cover else 8) or self.image_bytes > MAX_IMAGES_BYTES:
            raise InvalidNotes("too many images or image bytes")
        return image

    def blocks(self, value, inside_toggle=False):
        blocks = []
        for block in _array(value, 20 if inside_toggle else 40, 1):
            block = _object(block)
            kind = block.get("type")
            if not isinstance(kind, str):
                raise InvalidNotes("invalid block type")
            if kind == "paragraph":
                data = {"text": self.rich_text(block.get("text"))}
            elif kind == "heading":
                data = {"text": self.text(block.get("text"), 100)}
            elif kind == "list":
                data = {"items": self.items(block.get("items"), 30, 1)}
            elif kind == "image":
                data = self.image(block)
            elif kind == "toggle":
                if inside_toggle:
                    raise InvalidNotes("nested toggle")
                data = {"title": self.text(block.get("title"), 100),
                        "blocks": self.blocks(block.get("blocks"), inside_toggle=True)}
            else:
                continue
            blocks.append(dict(data, type=kind))
        return blocks


def parse(data, release):
    """Return a checked document with only the fields the reader uses."""
    if len(data) > DOCUMENT_BYTES:
        raise InvalidNotes("document is too large")
    try:
        doc = _object(json.loads(data.decode("utf-8"), parse_constant=_invalid_constant))
        _integer(doc.get("schema"), 1, 1)
        if not supported_release(release) or doc.get("release") != release:
            raise InvalidNotes("wrong release")
        v = _Validator()
        result = {"schema": 1, "release": release, "title": v.text(doc.get("title"), 80),
                  "summary": v.text(doc.get("summary"), 400), "sections": []}
        for section in _array(doc.get("sections"), 24, 1):
            section = _object(section)
            result["sections"].append({"heading": v.text(section.get("heading"), 100),
                                       "blocks": v.blocks(section.get("blocks"))})
        if "cover" in doc:
            result["cover"] = v.image(doc["cover"], cover=True)
        if "known_issues" in doc:
            result["known_issues"] = v.items(doc["known_issues"], 12)
        return result
    except (ValueError, RecursionError) as exc:
        raise InvalidNotes(str(exc)) from exc


def _invalid_constant(value):
    raise InvalidNotes("invalid JSON constant: " + value)


def _read_asset(release, name, limit, directory):
    if directory is not None:
        fd = os.open(os.path.join(directory, name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise InvalidNotes("expected a regular fixture file")
            data = source.read(limit + 1)
    else:
        # curl 8.4+ enforces max-filesize even when the server supplies no Content-Length.
        # --disable is first so ~/.curlrc cannot change the TLS or redirect policy.
        data = subprocess.run(
            ["curl", "--disable", "--proto", "=https", "--proto-redir", "=https",
             "--location", "--max-redirs", "3", "--connect-timeout", "10", "--max-time", "20",
             "--cacert", "/etc/ssl/certs/ca-certificates.crt", "--capath", "/etc/ssl/certs",
             "--max-filesize", str(limit), "--fail", "--silent", "--",
             f"{BASE_URL}{release}/{name}"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=20,
        ).stdout
    if len(data) > limit:
        raise InvalidNotes("asset is too large")
    return data


def _check_png(data, image):
    """Check chunks before even the dimension probe can pass them to libpng."""
    start = offset = len(PNG_SIGNATURE)
    while offset + 12 <= len(data):
        length = int.from_bytes(data[offset:offset + 4], "big")
        kind = data[offset + 4:offset + 8]
        payload = offset + 8
        end = payload + length + 4       # Include the chunk CRC.
        if kind not in PNG_CHUNKS or end > len(data):
            break
        if offset == start:
            if kind != b"IHDR" or length != 13:
                break
            width = int.from_bytes(data[payload:payload + 4], "big")
            height = int.from_bytes(data[payload + 4:payload + 8], "big")
            if (width, height) != (image["width"], image["height"]):
                raise InvalidNotes("PNG dimensions differ")
        elif kind == b"IHDR":
            break
        if kind == b"IEND":
            if length == 0 and end == len(data):
                return
            break
        offset = end
    raise InvalidNotes("invalid PNG chunks")


def _check_jpeg(data):
    """Find the first real EOI, skipping segments and escaped bytes in scan data."""
    offset, scanning = 2, False          # Start after SOI.
    while offset < len(data):
        if scanning:
            offset = data.find(b"\xff", offset)
            if offset < 0:
                break
        elif data[offset] != 0xff:
            break

        while offset < len(data) and data[offset] == 0xff:
            offset += 1
        if offset == len(data):
            break
        marker = data[offset]
        offset += 1
        if scanning and (marker == 0 or 0xd0 <= marker <= 0xd7):
            continue                    # Byte stuffing or restart marker.
        if marker == 0xd9:
            if offset == len(data):
                return
            break
        if marker == 0x01:               # Standalone TEM marker.
            continue
        if marker < 0xc0 or 0xd0 <= marker <= 0xd8 or offset + 2 > len(data):
            break
        length = int.from_bytes(data[offset:offset + 2], "big")
        if length < 2 or offset + length > len(data):
            break
        offset += length
        scanning = marker == 0xda       # SOS starts an entropy-coded scan.
    raise InvalidNotes("invalid JPEG marker stream")


def _decode_image(data, image):

    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib

    # The header check takes a filename. An anonymous RAM file supplies one without a disk cache.
    with os.fdopen(os.memfd_create("handtop-notes-image"), "w+b") as file:
        file.write(data)
        file.flush()
        path = f"/proc/self/fd/{file.fileno()}"
        kind, width, height = GdkPixbuf.Pixbuf.get_file_info(path)
        if (kind is None or kind.get_name() not in ("png", "jpeg")
                or (width, height) != (image["width"], image["height"])):
            raise InvalidNotes("image format or dimensions differ")
        try:
            return GdkPixbuf.Pixbuf.new_from_file(path)
        except GLib.Error as exc:
            raise InvalidNotes("could not decode image") from exc


class Source:
    """One release's in-memory cache. Offer and details threads can share a pending request."""
    def __init__(self, release):
        if not supported_release(release):
            raise InvalidNotes("unsupported release")
        self.release = release
        self.directory = os.environ.get("HANDTOP_NOTES_DIR")
        self._document_lock = threading.Lock()
        self._image_lock = threading.Lock()
        self._document_ready = False
        self._document = None
        self._images = {}

    def document(self, cancelled):
        with self._document_lock:
            if not self._document_ready and not cancelled.is_set():
                try:
                    data = _read_asset(self.release, "handtop-notes.json", DOCUMENT_BYTES, self.directory)
                    self._document = parse(data, self.release)
                except (OSError, subprocess.SubprocessError, InvalidNotes):
                    pass
                self._document_ready = True
            return self._document

    def image(self, image, cancelled):
        name = image["file"]
        with self._image_lock:
            if cancelled.is_set():
                return None
            try:
                if name not in self._images:
                    data = _read_asset(self.release, name, image["bytes"], self.directory)
                    if len(data) != image["bytes"] or hashlib.sha256(data).hexdigest() != image["sha256"]:
                        raise InvalidNotes("image size or digest differs")
                    if data.startswith(PNG_SIGNATURE):
                        _check_png(data, image)
                    elif data.startswith(b"\xff\xd8\xff"):
                        _check_jpeg(data)
                    else:
                        raise InvalidNotes("expected PNG or JPEG bytes")
                else:
                    data = self._images[name]
                    if data is None:
                        return None
                pixbuf = _decode_image(data, image)
                self._images[name] = data
                return pixbuf
            except (OSError, subprocess.SubprocessError, InvalidNotes):
                self._images[name] = None
                return None
