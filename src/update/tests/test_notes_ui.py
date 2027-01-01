"""Normal GTK entry points with synthetic worker responses and offline notes fixtures."""
from copy import deepcopy
from pathlib import Path
import sys
from threading import Event
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
except ValueError as exc:
    pytest.skip(str(exc), allow_module_level=True)
from gi.repository import Gdk, GLib, Gtk

if not Gtk.init_check()[0]:
    pytest.skip("requires a display (run with xvfb-run)", allow_module_level=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from handtop_update import app, notes, notes_view, worker
from notes_fixtures import document, image_metadata, png, write_document


def drain_until(predicate):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("window did not settle")


def walk(widget):
    yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from walk(child)


def find_button(root, label):
    for widget in walk(root):
        if isinstance(widget, Gtk.Button):
            child = widget.get_child()
            if widget.get_label() == label or (isinstance(child, Gtk.Label) and child.get_text() == label):
                return widget
    return None


def labels(widget):
    return [child.get_text() for child in walk(widget) if isinstance(child, Gtk.Label)]


def find_label(root, text):
    return next(widget for widget in walk(root) if isinstance(widget, Gtk.Label) and widget.get_text() == text)


@pytest.fixture
def preview(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDTOP_NOTES_DIR", str(tmp_path))
    monkeypatch.setattr(app, "SEEN", str(tmp_path / "update-seen"))
    monkeypatch.setattr(app, "initial_size", lambda: (640, 440))
    opened = []

    def show(scenario="updates", page=None):
        monkeypatch.setattr(worker, "FAKE", scenario)
        window = app.App(page)
        opened.append(window)
        drain_until(lambda: not window.busy)
        return window

    yield show
    for window in opened:
        window.win.destroy()


def settled(app, name):
    drain_until(lambda: not app.notes_loading and app.stack.get_visible_child_name() == name)


@pytest.mark.parametrize("scenario,offer", [("updates", True), ("mixed", False), ("uptodate", False)])
def test_only_handtop_offer_has_notes(preview, scenario, offer):
    window = preview(scenario, "results")
    settled(window, "results")
    page = window.stack.get_visible_child()
    assert (find_button(page, "Release notes ›") is not None) is offer
    if offer:
        summary, *items = worker._CHECK["release_notes"]["lines"]
        assert summary in labels(page)
        assert labels(page).count("•") == len(items)
        assert all(item in labels(page) for item in items)


def test_test_and_dev_offers_skip_notes(preview):
    window = preview()
    for version, release in (("0.5.1-test", "0.5.1-test"), ("0.5.1+dev", "0.5.1")):
        window.check = deepcopy(worker._CHECK)
        window.check["updates"][0]["new"] = version
        window.check["release_notes"]["release"] = release
        window._results()
        assert find_button(window.stack.get_visible_child(), "Release notes ›") is None


@pytest.mark.parametrize("scenario,notes_expected,again", [
    ("notes-installed", True, False), ("pending", True, True), ("notes-dev", False, False),
    ("notes-rollback", False, False),
])
def test_installed_notes_and_check_again(preview, scenario, notes_expected, again, tmp_path):
    write_document(tmp_path, document())
    window = preview(scenario)
    page = window.stack.get_visible_child()
    if scenario == "notes-rollback":
        window.status.update(check_again=True, last_result={"ok": True, "message": "back to the previous release"})
        window._main()
        page = window.stack.get_visible_child()
    notes_button = find_button(page, "Release notes ›")
    again_button = find_button(page, "Check again")
    assert (notes_button is not None) is notes_expected
    assert (again_button is not None) is again
    if again:
        assert again_button.get_style_context().has_class("suggested-action")
        assert window.win.get_focus() == again_button
        assert "Check again to see if a newer Handtop release is available." in labels(page)
    if notes_button is not None:
        assert window._notes_source is None
        assert not any(isinstance(widget, notes_view.ImageSlot) for widget in walk(page))
        notes_button.clicked()
        settled(window, "notes")
        expected = document()["title"]
        assert expected in labels(window.stack.get_visible_child())
        window._key(window.win, SimpleNamespace(keyval=Gdk.KEY_Escape))
        assert window.stack.get_visible_child() is page
        assert window.win.get_focus() == notes_button


def test_unavailable_notes_keep_signed_summary(preview):
    window = preview(page="results")
    find_button(window.stack.get_visible_child(), "Release notes ›").clicked()
    settled(window, "notes")
    text = labels(window.stack.get_visible_child())
    assert notes_view.UNAVAILABLE in text
    assert all(line in text for line in worker._CHECK["release_notes"]["lines"])


def test_unexpected_read_error_ends_offer_and_details_loads(preview, monkeypatch):
    fetch = Mock(side_effect=RuntimeError("fixture read failed unexpectedly"))
    monkeypatch.setattr(notes.Source, "document", fetch)
    window = preview(page="results")
    settled(window, "results")
    assert not window._offer_cover.get_visible()
    find_button(window.stack.get_visible_child(), "Release notes ›").clicked()
    settled(window, "notes")
    text = labels(window.stack.get_visible_child())
    assert notes_view.UNAVAILABLE in text
    assert all(line in text for line in worker._CHECK["release_notes"]["lines"])
    assert fetch.call_count == 2


def test_unexpected_image_error_drops_only_that_image(preview, monkeypatch, tmp_path):
    doc = document()
    data = png()
    doc["cover"] = image_metadata(data)
    section = image_metadata(data, "handtop-notes-1.png")
    doc["sections"][0]["blocks"].append(dict(section, type="image"))
    write_document(tmp_path, doc)
    (tmp_path / section["file"]).write_bytes(data)
    real = notes.Source.image

    def load_image(source, image, cancelled):
        if image["file"] == doc["cover"]["file"]:
            raise AttributeError("fixture decoder unavailable for cover")
        return real(source, image, cancelled)

    monkeypatch.setattr(notes.Source, "image", load_image)
    window = preview(page="results")
    settled(window, "results")
    assert not window._offer_cover.get_visible()
    find_button(window.stack.get_visible_child(), "Release notes ›").clicked()
    settled(window, "notes")
    reader = window.stack.get_visible_child()
    assert doc["title"] in labels(reader)
    assert notes_view.UNAVAILABLE not in labels(reader)
    slots = [slot for slot in walk(reader) if isinstance(slot, notes_view.ImageSlot)]
    assert [bool(slot.get_children()) for slot in slots] == [False, True]


def test_back_during_fetch(preview, monkeypatch):
    waiting, release = Event(), Event()

    def load(_self, _cancelled):
        waiting.set()
        assert release.wait(4)
        return document()

    monkeypatch.setattr(notes.Source, "document", load)
    window = preview("notes-installed")
    button = find_button(window.stack.get_visible_child(), "Release notes ›")
    button.clicked()
    assert waiting.wait(2)
    page = window.stack.get_visible_child()
    assert "Loading release notes…" in labels(page)
    assert not window.busy
    page.back.clicked()
    assert window.stack.get_visible_child_name() == "main"
    assert window.win.get_focus() == button
    release.set()


def test_candidate_switch_discards_late_cover(preview, monkeypatch):
    window = preview()
    waiting, release, completed = Event(), Event(), Event()
    pixbuf = Mock()
    original = notes_view.ImageSlot.show_image
    inserted = Mock(side_effect=original)
    monkeypatch.setattr(notes_view.ImageSlot, "show_image", inserted)

    def read_document(source, _event):
        doc = document()
        doc["release"] = source.release
        return dict(doc, cover=image_metadata(png())) if source.release == "0.5.1" else doc

    def get_image(_source, _image, cancel):
        waiting.set()
        assert release.wait(4)
        assert cancel.is_set()
        completed.set()
        return pixbuf

    monkeypatch.setattr(notes.Source, "document", read_document)
    monkeypatch.setattr(notes.Source, "image", get_image)
    window.check = worker._CHECK
    window._results()
    assert waiting.wait(2)
    window.check = deepcopy(worker._CHECK)
    window.check["updates"][0]["new"] = window.check["release_notes"]["release"] = "0.5.2"
    window._results()
    settled(window, "results")
    release.set()
    assert completed.wait(2)
    assert not window._offer_cover.get_visible()
    inserted.assert_not_called()


def test_offer_cover_and_details_images_load_on_demand(preview, tmp_path, monkeypatch):
    doc = document()
    cover = png(900, 300)
    doc["cover"] = image_metadata(cover, width=900, height=300)
    (tmp_path / doc["cover"]["file"]).write_bytes(cover)
    section = image_metadata(png(), "handtop-notes-1.png")
    doc["sections"][0]["blocks"].append(dict(section, type="image"))
    write_document(tmp_path, doc)
    real = notes._read_asset
    fetch = Mock(side_effect=real)
    monkeypatch.setattr(notes, "_read_asset", fetch)
    window = preview(page="results")
    settled(window, "results")
    slot = window._offer_cover
    assert slot.get_visible()
    drain_until(lambda: slot.get_children()[0].get_pixbuf() is not None)
    picture = slot.get_children()[0].get_pixbuf()
    assert 500 < picture.get_width() <= 640 and picture.get_height() < 300
    scroll = slot.get_ancestor(Gtk.ScrolledWindow)
    assert not scroll.get_overlay_scrolling()
    footer = find_button(window.stack.get_visible_child(), "Download (24.6 MB)")
    before = footer.translate_coordinates(window.win, 0, 0)
    adj = scroll.get_vadjustment()
    drain_until(lambda: adj.get_upper() > adj.get_page_size())
    adj.set_value(adj.get_upper() - adj.get_page_size())
    assert footer.translate_coordinates(window.win, 0, 0) == before
    assert [call.args[1] for call in fetch.call_args_list] == ["handtop-notes.json", "handtop-notes-cover.png"]
    find_button(window.stack.get_visible_child(), "Release notes ›").clicked()
    settled(window, "notes")
    assert not slot.get_children()
    assert fetch.call_args.args[1] == "handtop-notes-1.png"   # missing section image only
    reader = window.stack.get_visible_child()
    assert doc["sections"][0]["heading"] in labels(reader)
    assert sum(isinstance(x, notes_view._Picture) for x in walk(reader)) == 1
    reader.back.clicked()
    settled(window, "results")
    assert len(slot.get_children()) == 1


def test_inline_links_wrapping_escaping_and_explicit_activation(preview, monkeypatch, tmp_path):
    body = "<b>A & β > α</b>"
    uri = 'https://example.org/?a="b"&c=d'
    second = "https://handtop.org/"
    doc = document()
    doc["sections"][0]["blocks"].insert(0, {
        "type": "paragraph", "text": [
            {"text": body, "link": uri, "bold": True, "italic": True, "code": True},
            " then read these notes for a closer look at the changes in this release" * 3 + " (",
            {"text": "more", "link": second}, ").",
        ],
    })
    doc["sections"][0]["blocks"].extend([{"type": "paragraph", "text": ["More updates. " * 35]}] * 6)
    write_document(tmp_path, doc)
    launch = Mock()
    monkeypatch.setattr(notes_view.Gio.AppInfo, "launch_default_for_uri", launch)
    window = preview(page="results")
    find_button(window.stack.get_visible_child(), "Release notes ›").clicked()
    settled(window, "notes")
    page = window.stack.get_visible_child()
    text = body + " (example.org)" + doc["sections"][0]["blocks"][0]["text"][1] + "more (handtop.org))."
    paragraph = find_label(page, text)
    drain_until(lambda: paragraph.get_layout().get_line_count() > 1)
    markup = paragraph.get_label()
    assert markup.count("<a href=") == 2
    assert "&quot;b&quot;&amp;c=d" in markup and "&lt;b&gt;A &amp; β &gt; α&lt;/b&gt;" in markup
    assert "<tt><i><b>" in markup
    find_label(page, "See the Update guide (handtop.org) for help checking for updates.")
    find_label(page, "More about Handtop (handtop.org)")
    toggle = find_button(page, "▸ Which packages appear?")
    link = find_label(page, "Update guide (github.com)")
    assert toggle and not link.get_mapped()
    launch.assert_not_called()
    assert paragraph.emit("activate-link", uri)
    launch.assert_called_once_with(uri, None)
    assert paragraph.emit("activate-link", second)
    assert launch.call_count == 2 and launch.call_args.args == (second, None)
    assert window._key(window.win, SimpleNamespace(keyval=Gdk.KEY_Right))
    assert window.win.get_focus() == toggle
    toggle.clicked()
    assert link.get_mapped() and window.win.get_focus() == toggle
    assert window._key(window.win, SimpleNamespace(keyval=Gdk.KEY_Right))
    assert window.win.get_focus() == toggle
    assert link.emit("activate-link", "https://github.com/Handtop/handtop")
    assert launch.call_count == 3
    toggle.clicked()
    assert not link.get_mapped() and window.win.get_focus() == toggle
    assert launch.call_count == 3
    adj = page.scroll.get_vadjustment()
    drain_until(lambda: adj.get_upper() > adj.get_page_size())
    adj.set_value(0)
    assert window._key(window.win, SimpleNamespace(keyval=Gdk.KEY_Down))
    assert adj.get_value() > 0


def test_download_tick_uses_live_progress_and_keeps_second_phase(preview, monkeypatch):
    window = preview()
    window.check = {"download_mb": 50}
    run = Mock()
    monkeypatch.setattr(window, "_run", run)
    timer = Mock()
    monkeypatch.setattr(app.GLib, "timeout_add", timer)
    steps = Mock(side_effect=[None, ("plan", None), ("fetch", 40), ("fetch", 35), ("fetch", None), ("verify", None),
                              ("keep", None), ("keep", 10), ("trial", None), ("fetch", 98), ("keep", 4)])
    monkeypatch.setattr(worker, "progress", steps)
    monkeypatch.setattr(worker, "downloaded_mb", Mock(return_value=30))
    window._do_download()
    bar, label = window.busy_bar, window.busy_label
    assert label.get_text() == "Preparing the download…" and bar.get_opacity() == 0
    _, tick = timer.call_args.args
    seen = []
    for _ in range(11):
        assert tick()
        seen.append((label.get_text(), round(bar.get_fraction(), 2) if bar.get_opacity() else None))
    assert seen == [
        ("Preparing the download…", None), ("Preparing the download…", None),
        ("Downloading… 40 %", 0.4), ("Downloading… 35 %", 0.4), ("Downloading… 30.0 MB of 50.0 MB", 0.6),
        ("Checking the downloaded files…", None), ("Keeping the current release, so that you can go back…", None),
        ("Downloading the current release, so that you can go back… 10 %", 0.1),
        ("Checking that you can go back…", None), ("Downloading… 98 %", 0.98),
        ("Downloading the current release, so that you can go back… 4 %", 0.04)]
    worker.downloaded_mb.assert_called_once_with()
    window._main()
    assert not tick()
