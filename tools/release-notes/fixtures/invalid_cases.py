"""Materialize invalid downloads without storing multi-MiB files in git."""

import hashlib
import json
from pathlib import Path

DOCUMENT = "handtop-notes.json"
RELEASE = "0.6.4"
TOGGLE = {"type": "toggle", "title": "Details", "blocks": []}
IMAGE = "handtop-notes-1.png"
CASES = {
    "absent": "No such file",
    "http-link": "https://",
    "nested-toggle": "toggle inside a toggle",
    "third-list-level": "two levels",
    "wrong-release": "does not match",
    "malformed": "malformed UTF-8 JSON",
    "wrong-schema": "schema",
    "oversized-document": "65536 bytes",
    "too-many-section-images": "too many or repeated images",
    "too-many-images": "too many or repeated images",
    "oversized-image": "1048576 bytes",
    "wrong-bytes": "wrong byte count",
    "wrong-hash": "SHA-256 mismatch",
    "wrong-dimensions": "wrong pixel dimensions",
    "wrong-format": "invalid PNG or JPEG",
    "missing-key": "summary must be a string",
    "empty-sections": "sections must contain",
}


def materialize(folder, name):
    folder.mkdir()
    if name == "absent":
        return
    path = folder / DOCUMENT
    if name == "malformed":
        path.write_bytes(b'{"schema":')
        return
    if name == "oversized-document":
        path.write_bytes(b" " * 65537)
        return

    blocks = [{"type": "paragraph", "text": ["Release fixture"]}]
    doc = dict(schema=1, release=RELEASE, summary="One line", title="Handtop",
               sections=[{"heading": "Changes", "blocks": blocks}])
    if name == "http-link":
        blocks[0]["text"] = [{"text": "Broken link", "link": "http://example.com"}]
    elif name == "nested-toggle":
        blocks.append({**TOGGLE, "blocks": [TOGGLE]})
    elif name == "third-list-level":
        third = {"text": ["Third"]}
        second = {"text": ["Second"], "items": [third]}
        first = {"text": ["First"], "items": [second]}
        blocks.append({"type": "list", "items": [first]})
    elif name == "wrong-release":
        doc["release"] = "0.6.3"
    elif name == "wrong-schema":
        doc["schema"] = 2
    elif name == "missing-key":
        del doc["summary"]
    elif name == "empty-sections":
        doc["sections"] = []
    else:
        source = Path(__file__).resolve().parent / "rich"
        rich_doc = json.loads((source / DOCUMENT).read_text(encoding="utf-8"))
        image = next(block for block in rich_doc["sections"][0]["blocks"] if block["type"] == "image")
        data = (source / IMAGE).read_bytes()
        blocks.append(image)
        if name == "too-many-images":
            doc["cover"] = {**image, "file": "handtop-notes-cover.png"}
            blocks.extend({**image, "file": f"handtop-notes-{n}.png"} for n in range(2, 10))
            blocks[-1]["file"] = IMAGE
        elif name == "too-many-section-images":
            blocks.extend({**image, "file": f"handtop-notes-{n}.png"} for n in range(2, 9))
            blocks.append({**image, "file": "handtop-notes-1.jpg"})
            # The document is invalid independently of image content and the cover.
            for entry in blocks[1:]:
                (folder / entry["file"]).write_bytes(data)
        elif name == "oversized-image":
            data = b"\0" * 1048577
            image["bytes"] = 1048576
        elif name == "wrong-bytes":
            image["bytes"] += 1
        elif name == "wrong-hash":
            image["sha256"] = "0" * 64
        elif name == "wrong-dimensions":
            image["width"] -= 1
        elif name == "wrong-format":
            data = b"GIF89a"
            image.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        (folder / IMAGE).write_bytes(data)
    path.write_text(json.dumps(doc), encoding="utf-8")
