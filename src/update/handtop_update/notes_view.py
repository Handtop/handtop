"""GTK widgets for release notes. All document text goes through plain-text labels."""
import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

UNAVAILABLE = "Release notes aren't available"


def _text(text):
    # GTK strings are NUL-terminated. Keep the rest of the line visible.
    return text.replace("\0", "␀")


def label(text, cls=None):
    widget = Gtk.Label(label=_text(text), xalign=0)
    widget.set_line_wrap(True)
    widget.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if cls:
        widget.get_style_context().add_class(cls)
    return widget


def _column(spacing=4):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def _append(box, widget):
    box.pack_start(widget, False, False, 0)


def _bullet(parent, depth):
    row = Gtk.Box(spacing=8)
    marker = label("◦" if depth else "•")
    marker.set_valign(Gtk.Align.START)
    row.pack_start(marker, False, False, 0)
    body = _column()
    row.pack_start(body, True, True, 0)
    _append(parent, row)
    return body


def summary(parent, lines):
    if lines:
        _append(parent, label(lines[0]))
        if len(lines) > 1:
            items = _column()
            for line in lines[1:]:
                _append(_bullet(items, 0), label(line))
            _append(parent, items)


def styled_label(runs):
    text, offset = [], 0
    attrs = Pango.AttrList()
    for run in runs:
        chunk = _text(run["text"])
        text.append(chunk)
        end = offset + len(chunk.encode("utf-8"))
        for key, make in (("bold", lambda: Pango.attr_weight_new(Pango.Weight.BOLD)),
                          ("italic", lambda: Pango.attr_style_new(Pango.Style.ITALIC)),
                          ("code", lambda: Pango.attr_family_new("monospace"))):
            if run.get(key):
                attr = make()
                attr.start_index, attr.end_index = offset, end
                attrs.insert(attr)
        offset = end
    widget = label("".join(text))
    widget.set_attributes(attrs)
    return widget


def _launch(link):
    try:
        Gio.AppInfo.launch_default_for_uri(link, None)
    except GLib.Error:
        pass


def _rich_text(parent, runs):
    pending = []
    for run in runs:
        if "link" not in run:
            pending.append(run)
            continue
        if pending:
            _append(parent, styled_label(pending))
            pending = []
        link = run["link"]
        button = Gtk.Button(halign=Gtk.Align.START)
        button.get_style_context().add_class("rg-notes-link")
        button.add(styled_label([run, {"text": f" ({run['host']})"}]))
        button.connect("clicked", lambda _b, uri=link: _launch(uri))
        _append(parent, button)
    if pending:
        _append(parent, styled_label(pending))


def _items(parent, items, depth=0):
    for item in items:
        body = _bullet(parent, depth)
        _rich_text(body, item["text"])
        _items(body, item.get("items", []), depth + 1)


class _Picture(Gtk.Image):
    def __init__(self, pixbuf, alt):
        super().__init__()
        self.pixbuf = pixbuf
        self.width, self.height = pixbuf.get_width(), pixbuf.get_height()
        self._scaled_width = 0
        self.connect("size-allocate", self._resize)
        self.get_accessible().set_name(_text(alt))

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_get_preferred_width(self):
        return 1, self.width

    def _size(self, width):
        width = min(self.width, max(1, width))
        return width, max(1, width * self.height // self.width)

    def do_get_preferred_height_for_width(self, width):
        _, height = self._size(width)
        return height, height

    def _resize(self, _widget, allocation):
        width, height = self._size(allocation.width)
        if width != self._scaled_width:
            self._scaled_width = width
            pixbuf = self.pixbuf if width == self.width else self.pixbuf.scale_simple(
                width, height, GdkPixbuf.InterpType.BILINEAR)
            self.set_from_pixbuf(pixbuf)


class ImageSlot(Gtk.Box):
    def __init__(self):
        super().__init__(no_show_all=True)

    def show_image(self, pixbuf, alt):
        picture = _Picture(pixbuf, alt)
        self.pack_start(picture, True, True, 0)
        picture.show()
        self.show()

    def clear(self):
        for picture in self.get_children():
            picture.destroy()
        self.hide()


class NotesPage(Gtk.Box):
    def __init__(self, release, lines, back):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                         margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        row = Gtk.Box(spacing=12)
        self.back = Gtk.Button(label="‹ Back")
        self.back.get_style_context().add_class("rg-big")
        self.back.connect("clicked", lambda *_: back())
        row.pack_start(self.back, False, False, 0)
        row.pack_start(label("Release notes", "rg-notes-title"), True, True, 0)
        _append(self, row)
        self.scroll = Gtk.ScrolledWindow(overlay_scrolling=False)
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.pack_start(self.scroll, True, True, 0)
        self.body = _column(12)
        self.scroll.add(self.body)
        self._fallback(release, lines, "Loading release notes…")

    def _fallback(self, release, lines, message):
        _append(self.body, label(f"Handtop {release}", "rg-notes-title"))
        summary(self.body, lines)
        self.message = label(message, "rg-dim")
        _append(self.body, self.message)

    def show_document(self, doc):
        slots = []
        if doc is None:
            self.message.set_text(UNAVAILABLE)
            self.message.get_style_context().add_class("rg-notes-heading")
            return slots
        for child in self.body.get_children():
            child.destroy()
        _append(self.body, label(doc["title"], "rg-notes-title"))
        if "cover" in doc:
            self._image_slot(self.body, doc["cover"], slots)
        _append(self.body, label(doc["summary"]))
        for section in doc["sections"]:
            group = _column(6)
            _append(group, label(section["heading"], "rg-notes-heading"))
            self._blocks(group, section["blocks"], slots)
            _append(self.body, group)
        if doc.get("known_issues"):
            group = _column(6)
            _append(group, label("Known issues", "rg-notes-heading"))
            _items(group, doc["known_issues"])
            _append(self.body, group)
        self.body.show_all()
        return slots

    def _image_slot(self, parent, image, slots):
        slot = ImageSlot()
        _append(parent, slot)
        slots.append((image, slot))

    def _blocks(self, parent, blocks, slots):
        for block in blocks:
            kind = block["type"]
            if kind == "paragraph":
                paragraph = _column()
                _rich_text(paragraph, block["text"])
                _append(parent, paragraph)
            elif kind == "heading":
                _append(parent, label(block["text"], "rg-notes-subheading"))
            elif kind == "list":
                _items(parent, block["items"])
            elif kind == "image":
                self._image_slot(parent, block, slots)
            elif kind == "toggle":
                self._toggle(parent, block, slots)

    def _toggle(self, parent, block, slots):
        group = _column(6)
        group.get_style_context().add_class("rg-card")
        button = Gtk.ToggleButton()
        button.get_style_context().add_class("rg-big")
        caption = label("▸ " + block["title"], "rg-notes-subheading")
        button.add(caption)
        _append(group, button)
        content = _column(6)
        self._blocks(content, block["blocks"], slots)
        content.show_all()
        content.set_no_show_all(True)
        content.hide()
        _append(group, content)

        def toggled(control):
            opened = control.get_active()
            caption.set_text(("▾ " if opened else "▸ ") + _text(block["title"]))
            content.set_visible(opened)
            control.grab_focus()

        button.connect("toggled", toggled)
        _append(parent, group)

    def move_focus(self, forward):
        def controls(widget):
            if widget.get_mapped():
                if isinstance(widget, Gtk.Button):
                    yield widget
                elif isinstance(widget, Gtk.Container):
                    for child in widget.get_children():
                        yield from controls(child)

        buttons = list(controls(self))
        focused = self.get_toplevel().get_focus()
        if focused not in buttons:
            self.back.grab_focus()
            return
        index = buttons.index(focused) + (1 if forward else -1)
        if not 0 <= index < len(buttons):
            return
        button = buttons[index]
        button.grab_focus()
        pos = button.translate_coordinates(self.body, 0, 0)
        if pos is not None:
            _, y = pos
            self.scroll.get_vadjustment().clamp_page(y, y + button.get_allocated_height())

    def scroll_key(self, key):
        if key not in (Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_Page_Up, Gdk.KEY_Page_Down):
            return False
        adj = self.scroll.get_vadjustment()
        step = adj.get_step_increment() if key in (Gdk.KEY_Up, Gdk.KEY_Down) else adj.get_page_increment()
        if key in (Gdk.KEY_Up, Gdk.KEY_Page_Up):
            step = -step
        adj.set_value(adj.get_value() + step)
        return True
