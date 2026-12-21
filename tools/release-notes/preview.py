"""A local HTML stand-in for the Update details view while the reader is being built."""

from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from contract import validate


def rich_text(runs):
    fragments = []
    for run in runs:
        if isinstance(run, str):
            fragments.append(escape(run))
            continue
        label = escape(run["text"])
        for style, element in (("code", "code"), ("bold", "strong"), ("italic", "em")):
            if run.get(style):
                label = f"<{element}>{label}</{element}>"
        if "link" in run:
            url = escape(run["link"], quote=True)
            label = f'<a href="{url}">{label} ({escape(urlsplit(run["link"]).hostname)})</a>'
        fragments.append(label)
    return "".join(fragments)


def image_view(image):
    return (f'<img src="{image["file"]}" alt="{escape(image["alt"], quote=True)}" '
            f'width="{image["width"]}" height="{image["height"]}">')


def list_view(items):
    content = []
    for item in items:
        sublist = list_view(item["items"]) if item.get("items") else ""
        content.append(f'<li>{rich_text(item["text"])}{sublist}</li>')
    return "<ul>" + "".join(content) + "</ul>"


def blocks_view(blocks):
    lines = []
    for block in blocks:
        match block["type"]:
            case "paragraph":
                lines.append(f'<p>{rich_text(block["text"])}</p>')
            case "heading":
                lines.append(f'<h3>{escape(block["text"])}</h3>')
            case "list":
                lines.append(list_view(block["items"]))
            case "image":
                lines.append(image_view(block))
            case "toggle":
                lines.append(f'<details><summary>{escape(block["title"])}</summary>'
                             f'{blocks_view(block["blocks"])}</details>')
    return "\n".join(lines)


def preview(folder: Path, release: str):
    data, _ = validate(folder, release)
    title = escape(data["title"])
    lines = [
        "<!DOCTYPE html>", '<html lang="en">', '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{title}</title>",
        """<style>
:root {color-scheme: light dark}
body {font: 1rem/1.5 system-ui, sans-serif; max-width: 42rem; margin: auto; padding: 1rem}
img {max-width: 100%; height: auto; display: block}
details {padding: .5rem 0}
summary {cursor: pointer}
</style>""",
        f"<h1>{title}</h1>",
        f'<p>{escape(data["summary"])}</p>',
    ]
    if "cover" in data:
        lines.append(image_view(data["cover"]))
    for section in data["sections"]:
        lines.append(f'<section><h2>{escape(section["heading"])}</h2>')
        lines.append(blocks_view(section["blocks"]))
        lines.append("</section>")
    if data.get("known_issues"):
        lines.extend(["<h2>Known issues</h2>", list_view(data["known_issues"])])
    lines.append("</html>")
    path = folder / "update-preview.html"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
