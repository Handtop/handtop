"""The schema, HTTPS request policy and image checks use only synthetic data."""
from copy import deepcopy
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from threading import Event
from unittest.mock import Mock
import zlib

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from handtop_update import notes as N
from notes_fixtures import RELEASE, document, image_metadata, png, write_document


def parse(doc, release=RELEASE):
    return N.parse(json.dumps(doc, ensure_ascii=True).encode(), release)


def test_valid_and_forward_compatible():
    doc = document()
    doc["unrecognized"] = {"link": "http://example.com/"}
    blocks = doc["sections"][0]["blocks"]
    known_types = [block["type"] for block in blocks]
    blocks.append({"type": "future", "text": 42})
    parsed = parse(doc)
    assert "unrecognized" not in parsed
    assert [block["type"] for block in parsed["sections"][0]["blocks"]] == known_types
    assert parsed["sections"][0]["blocks"][0]["text"][5] == {"text": "<code>&", "code": True}
    doc["cover"] = image_metadata(png())
    assert parse(doc)["cover"] == doc["cover"]


@pytest.mark.parametrize("field,value", [
    ("schema", 2), ("schema", True), ("schema", 1.0), ("release", "0.5.2"),
    ("summary", 22), ("title", "x" * 81), ("summary", "x" * 401),
    ("sections", []), ("sections", [document()["sections"][0]] * 25),
    ("known_issues", [{"text": ["test"]}] * 13),
    ("cover", None),
])
def test_top_level_limits_and_types(field, value):
    doc = document()
    doc[field] = value
    with pytest.raises(N.InvalidNotes):
        parse(doc)


def test_wrong_release_and_malformed_json():
    with pytest.raises(N.InvalidNotes):
        parse(document(), "0.5.1-test")
    for data in (b'{"schema":', b"\xff", b"[]", b" " * (N.DOCUMENT_BYTES + 1)):
        with pytest.raises(N.InvalidNotes):
            N.parse(data, RELEASE)


@pytest.mark.parametrize("block", [
    {"type": "heading", "text": "x" * 101},
    {"type": "heading", "text": []},
    {"type": "toggle", "title": "x" * 101, "blocks": [{"type": "heading", "text": "short"}]},
    {"type": "toggle", "title": "x", "blocks": [{"type": "heading", "text": "short"}] * 21},
    {"type": "toggle", "title": "x", "blocks": [{"type": "toggle", "title": "y", "blocks": [{}]}]},
    {"type": "list", "items": [{"text": ["x"]}] * 31},
    {"type": "list", "items": [{"text": ["x"], "items": [{"text": ["y"], "items": [{"text": ["z"]}]}]}]},
    {"type": "list", "items": [{"text": ["x"], "items": [{"text": ["y"]}] * 31}]},
    {"type": "paragraph", "text": ["a" * 600, "b" * 401]},
    {"type": "paragraph", "text": ["a"] * 41},
    {"type": "paragraph", "text": "not runs"},
    {"type": "paragraph", "text": [{"text": "a", "bold": 1}]},
    {"type": "paragraph", "text": [{"text": "a", "link": "http://example.com/"}]},
    {"type": "paragraph", "text": [{"text": "a", "link": "https://user:pw@example.com/"}]},
    {"type": "paragraph", "text": [{"text": "a", "link": "https://@example.com/"}]},
    {"type": "paragraph", "text": [{"text": "a", "link": "https://example.com/" + "a" * 281}]},
    {"type": "paragraph", "text": [{"text": "a", "link": "https:///absent"}]},
    {"type": 5},
])
def test_block_limits_and_types(block):
    doc = document()
    doc["sections"][0]["blocks"] = [block]
    with pytest.raises(N.InvalidNotes):
        parse(doc)


def test_section_and_document_text_limits():
    doc = {"schema": 1, "release": RELEASE, "title": "", "summary": "",
           "sections": [{"heading": "", "blocks": [{"type": "paragraph", "text": ["a" * 1000]}] * 30}]}
    parse(doc)
    for section in ({"heading": "a", "blocks": doc["sections"][0]["blocks"]},
                    {"heading": "a" * 101, "blocks": [{"type": "heading", "text": ""}]},
                    {"heading": "", "blocks": [{"type": "unknown"}] * 41}):
        with pytest.raises(N.InvalidNotes):
            parse(dict(doc, sections=[section]))


@pytest.mark.parametrize("field,value", [
    ("file", "../handtop-notes-cover.png"), ("file", "handtop-notes-1.png"),
    ("sha256", "a" * 63), ("bytes", N.IMAGE_BYTES + 1), ("width", 1281),
    ("height", 721), ("alt", "a" * 121), ("height", True),
])
def test_image_limits_and_types(field, value):
    doc = document()
    doc["cover"] = dict(image_metadata(png()), **{field: value})
    with pytest.raises(N.InvalidNotes):
        parse(doc)


def test_total_image_limits():
    doc = document()
    cover = dict(image_metadata(png()), bytes=N.IMAGE_BYTES)
    blocks = [dict(cover, type="image", file=f"handtop-notes-{n}.png") for n in range(1, 6)]
    doc = dict(doc, cover=cover, sections=[{"heading": "", "blocks": blocks}])
    parse(doc)
    blocks[-1]["bytes"] -= 1
    blocks.append(dict(blocks[-1], file="handtop-notes-6.jpg", bytes=2))
    with pytest.raises(N.InvalidNotes):
        parse(doc)
    doc["cover"]["bytes"] = 1
    for block in blocks:
        block["bytes"] = 1
    blocks.extend(dict(blocks[0], file=f"handtop-notes-{n}.png") for n in (7, 8))
    assert len(parse(doc)["sections"][0]["blocks"]) == 8
    blocks.append(dict(blocks[0], file="handtop-notes-8.jpg"))
    with pytest.raises(N.InvalidNotes):
        parse(doc)
    blocks[-1] = blocks[0]
    with pytest.raises(N.InvalidNotes):
        parse(doc)


def test_fetch_policy_and_in_memory_cache(monkeypatch):
    monkeypatch.delenv("HANDTOP_NOTES_DIR", raising=False)
    runner = Mock(return_value=subprocess.CompletedProcess([], 0, json.dumps(document()).encode()))
    monkeypatch.setattr(N.subprocess, "run", runner)
    source = N.Source(RELEASE)
    assert source.document(Event()) is source.document(Event())
    runner.assert_called_once()
    args = runner.call_args.args[0]
    assert args[:2] == ["curl", "--disable"]
    assert args[-1] == "https://github.com/Handtop/handtop/releases/download/v0.5.1/handtop-notes.json"
    for option, value in (("--proto", "=https"), ("--proto-redir", "=https"), ("--max-redirs", "3"),
                          ("--connect-timeout", "10"), ("--max-time", "20"), ("--max-filesize", "65536")):
        assert args[args.index(option) + 1] == value
    assert "--location" in args and "--fail" in args
    assert runner.call_args.kwargs["timeout"] == 20
    assert runner.call_args.kwargs["check"]


@pytest.mark.parametrize("error", [
    subprocess.TimeoutExpired("curl", 20),                   # slow overall or stalled
    subprocess.CalledProcessError(28, "curl"),              # connection timeout
    subprocess.CalledProcessError(47, "curl"),              # too many redirects
    subprocess.CalledProcessError(1, "curl"),               # non-HTTPS redirect
    subprocess.CalledProcessError(63, "curl"),              # response too large
    subprocess.CalledProcessError(6, "curl"),               # offline / no DNS
])
def test_failed_fetch_is_unavailable(monkeypatch, error):
    monkeypatch.delenv("HANDTOP_NOTES_DIR", raising=False)
    monkeypatch.setattr(N.subprocess, "run", Mock(side_effect=error))
    assert N.Source(RELEASE).document(Event()) is None


def test_override_size_and_missing_file(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDTOP_NOTES_DIR", str(tmp_path))
    runner = Mock(side_effect=AssertionError("unexpected network"))
    monkeypatch.setattr(N.subprocess, "run", runner)
    assert N.Source(RELEASE).document(Event()) is None
    (tmp_path / "handtop-notes.json").write_bytes(b" " * (N.DOCUMENT_BYTES + 1))
    assert N.Source(RELEASE).document(Event()) is None
    write_document(tmp_path, document())
    assert N.Source(RELEASE).document(Event())["release"] == RELEASE
    runner.assert_not_called()


def test_bad_image_bytes_and_digest(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDTOP_NOTES_DIR", str(tmp_path))
    monkeypatch.setattr(N, "_decode_image", Mock(side_effect=AssertionError("unexpected decode")))
    data = png()
    image = image_metadata(data)
    file = tmp_path / image["file"]
    file.write_bytes(data + b"x")
    assert N.Source(RELEASE).image(image, Event()) is None
    file.write_bytes(data[:-1] + b"x")
    assert N.Source(RELEASE).image(image, Event()) is None
    N._decode_image.assert_not_called()


def _chunk(kind, payload):
    return (struct.pack(">I", len(payload)) + kind + payload
            + struct.pack(">I", zlib.crc32(kind + payload)))


@pytest.mark.parametrize("case", ["compressed-text", "wrong-dimensions", "late-IHDR", "truncated",
                                  "chunk-length", "trailing", "nonempty-IEND"])
def test_invalid_png_stays_out_of_decoder(tmp_path, monkeypatch, case):
    monkeypatch.setenv("HANDTOP_NOTES_DIR", str(tmp_path))
    decoder = Mock()
    monkeypatch.setattr(N, "_decode_image", decoder)
    data = png()
    header, pixels = data[:33], data[33:]
    cases = {
        "compressed-text": header + _chunk(b"zTXt", b"Note\0\0" + zlib.compress(b"Test note")) + pixels,
        "wrong-dimensions": png(7, 6),
        "late-IHDR": data[:8] + pixels[:-12] + data[8:33] + pixels[-12:],
        "truncated": data[:-1],
        "chunk-length": header + struct.pack(">I", len(data)) + pixels[4:],
        "trailing": data + b"x",
        "nonempty-IEND": data[:-12] + _chunk(b"IEND", b"x"),
    }
    invalid = cases[case]
    image = image_metadata(invalid)
    (tmp_path / image["file"]).write_bytes(invalid)
    assert N.Source(RELEASE).image(image, Event()) is None
    decoder.assert_not_called()


def test_jpeg_stream_checks_the_first_real_eoi(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDTOP_NOTES_DIR", str(tmp_path))
    decoder = Mock()
    monkeypatch.setattr(N, "_decode_image", decoder)
    # Marker-stream fixture with a segment containing EOI bytes, escaped scan bytes, a
    # restart marker and a second scan. Pixel decoding is exercised separately below.
    start = b"\xff\xd8\xff\xe0\x00\x04\xff\xd9"
    scan = b"\xff\xda\x00\x02" + b"\x34\xff\x00\xd9\xff\xd0\x12"
    jpeg = start + scan + scan + b"\xff\xff\xd9"
    for data in (jpeg + b"trailing\xff\xd9", jpeg[:-1], start[:6] + b"\x01",
                 b"\xff\xd8\xff\xe0\x00\x01\xff\xd9"):
        image = image_metadata(data, "handtop-notes-cover.jpg")
        (tmp_path / image["file"]).write_bytes(data)
        assert N.Source(RELEASE).image(image, Event()) is None
    decoder.assert_not_called()
    image = image_metadata(jpeg, "handtop-notes-cover.jpg")
    (tmp_path / image["file"]).write_bytes(jpeg)
    assert N.Source(RELEASE).image(image, Event()) is decoder.return_value


@pytest.mark.skipif(not hasattr(os, "memfd_create"), reason="uses an anonymous Linux file")
def test_image_type_dimensions_and_corrupt_pixels(tmp_path, monkeypatch):
    gi = pytest.importorskip("gi")
    try:
        gi.require_version("GdkPixbuf", "2.0")
    except ValueError as exc:
        pytest.skip(str(exc))
    pytest.importorskip("gi.repository.GdkPixbuf")
    monkeypatch.setenv("HANDTOP_NOTES_DIR", str(tmp_path))
    data = png()
    # Filename extension is independent of the decoded type.
    good = image_metadata(data, "handtop-notes-cover.jpg")
    (tmp_path / good["file"]).write_bytes(data)
    picture = N.Source(RELEASE).image(good, Event())
    assert (picture.get_width(), picture.get_height()) == (8, 6)
    assert N.Source(RELEASE).image(dict(good, width=7), Event()) is None
    file = tmp_path / good["file"]
    picture.savev(str(file), "jpeg", [], [])
    jpeg = image_metadata(file.read_bytes(), good["file"])
    assert N.Source(RELEASE).image(jpeg, Event()).get_width() == 8
    wrong_type = b'GIF89a\x08\x00\x06\x00\x00\x00\x00;'
    for invalid in (wrong_type, data[:40]):
        (tmp_path / good["file"]).write_bytes(invalid)
        meta = image_metadata(invalid, good["file"])
        assert N.Source(RELEASE).image(meta, Event()) is None
