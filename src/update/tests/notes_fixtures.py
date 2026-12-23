"""Synthetic release notes shared by parser, UI and screenshot tests."""
import hashlib
import json
import struct
import zlib

RELEASE = "0.5.1"


def document():
    return {
        "schema": 1, "release": RELEASE, "title": f"Handtop v{RELEASE}",
        "summary": "See what's changed in Update and the desktop.",
        "sections": [{
            "heading": "Update shows more about each release",
            "blocks": [
                {"type": "paragraph", "text": ["Read notes with ", {"text": "bold", "bold": True},
                                               ", ", {"text": "italic", "italic": True}, " and ",
                                               {"text": "<code>&", "code": True}, " text."]},
                {"type": "paragraph", "text": [
                    {"text": "Handtop", "link": "https://github.com/Handtop/handtop"},
                    " publishes release notes and a ",
                    {"text": "desktop guide", "link": "https://github.com/Handtop/handtop/blob/main/docs/desktop.md"},
                    " with tips for using the handheld."]},
                {"type": "heading", "text": "Also in this release"},
                {"type": "list", "items": [
                    {"text": ["Check download progress while packages arrive."],
                     "items": [{"text": ["Large packages count as they download."]}]},
                    {"text": ["See the ", {"text": "Update guide", "link": "https://handtop.org/"},
                              " for help checking for updates."]},
                    {"text": ["More about ", {"text": "Handtop", "link": "https://handtop.org/"}]},
                ]},
                {"type": "toggle", "title": "Which packages appear?",
                 "blocks": [{"type": "paragraph", "text": ["Update checks Handtop and Debian."]},
                            {"type": "paragraph", "text": [
                                {"text": "Update guide", "link": "https://github.com/Handtop/handtop"}]}]},
            ],
        }],
        "known_issues": [{"text": ["On an offline card, the signed summary is still available."]}],
    }


def png(width=8, height=6):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    row = b"\0" + b"\x2b\x38\x52" * width
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b"")


def image_metadata(data, name="handtop-notes-cover.png", width=8, height=6):
    return {"file": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            "width": width, "height": height, "alt": "An example Handtop screen"}


def write_document(directory, doc):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "handtop-notes.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def shots(directory, repo):
    from gi.repository import GdkPixbuf

    doc = document()
    write_document(directory / "plain", doc)
    assets = directory / "illustrated"
    assets.mkdir(exist_ok=True)
    for name, src in (("cover", repo / "media/handtop-v0.6.0.png"),
                      ("1", repo / "media/themes/theme-app.png")):
        file = assets / f"handtop-notes-{name}.png"
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(src), 1280, 720, True)
        pixbuf.savev(str(file), "png", [], [])
        # GdkPixbuf adds an sBIT chunk. Keep the same chunk types as the release encoder.
        data = file.read_bytes()
        chunks = [data[:8]]
        offset = 8
        while offset < len(data):
            end = offset + 12 + int.from_bytes(data[offset:offset + 4], "big")
            if data[offset + 4:offset + 8] in (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"):
                chunks.append(data[offset:end])
            offset = end
        data = b"".join(chunks)
        file.write_bytes(data)
        meta = image_metadata(data, file.name, pixbuf.get_width(), pixbuf.get_height())
        if name == "cover":
            doc["cover"] = meta
        else:
            doc["sections"][0]["blocks"].insert(1, dict(meta, type="image"))
    write_document(assets, doc)
