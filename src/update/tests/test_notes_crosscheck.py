"""The Update reader against the release-notes generator's fixtures (tools/release-notes/fixtures)."""
import importlib.util
import json
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tools/release-notes/fixtures"
VALID = ["v0.6.0", "v0.6.2", "rich"]


def _invalid_cases():
    spec = importlib.util.spec_from_file_location("invalid_cases", FIXTURES / "invalid_cases.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def notes(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "src/update"))
    from handtop_update import notes
    return notes


def _images(doc):
    found = [doc["cover"]] if "cover" in doc else []

    def walk(blocks):
        for block in blocks:
            if block["type"] == "image":
                found.append(block)
            elif block["type"] == "toggle":
                walk(block["blocks"])
    for section in doc["sections"]:
        walk(section["blocks"])
    return found


@pytest.mark.parametrize("name", VALID)
def test_reader_accepts_the_generator_fixtures(notes, name, monkeypatch):
    folder = FIXTURES / name
    release = json.loads((folder / "handtop-notes.json").read_text(encoding="utf-8"))["release"]
    notes.parse((folder / "handtop-notes.json").read_bytes(), release)
    monkeypatch.setenv("HANDTOP_NOTES_DIR", str(folder))
    source = notes.Source(release)
    doc = source.document(threading.Event())
    assert doc is not None
    images = _images(doc)
    if images:
        pytest.importorskip("gi")
        for image in images:
            assert source.image(image, threading.Event()) is not None, image["file"]


@pytest.mark.parametrize("case", sorted(_invalid_cases().CASES))
def test_reader_refuses_the_generator_invalid_cases(notes, case, tmp_path, monkeypatch):
    cases = _invalid_cases()
    folder = tmp_path / case
    cases.materialize(folder, case)
    monkeypatch.setenv("HANDTOP_NOTES_DIR", str(folder))
    source = notes.Source(cases.RELEASE)
    doc = source.document(threading.Event())
    if doc is None:
        return
    images = _images(doc)
    assert images, "a document-level fault was accepted"
    pytest.importorskip("gi")
    assert any(source.image(image, threading.Event()) is None for image in images)
