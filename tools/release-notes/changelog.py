"""The release CHANGELOG subset used for GitHub and the Update app."""

from dataclasses import dataclass
from html import unescape
import re
from urllib.parse import quote, urlsplit

from contract import GITHUB, NotesError, https_link, require

BULLET = re.compile(r"^( *)([-*+]) +(.*\S)\s*$")
LEAD = re.compile(r"^\*\*(.+?)\*\*(.*)$")
DETAILS = re.compile(r"^<details>\s*<summary>(.+?)</summary>\s*$")
TOKEN = re.compile(
    r"(?P<escape>\\[!\"#$%&'()*+,\-./:;<=>?@\[\]\\^_`{|}~])"
    r"|(?P<code>`+)(?P<code_text>[^`]+)(?P=code)(?!`)"
    r"|\[(?P<label>(?:\\.|[^\]\\])+)\]\((?P<url>[^\s()]+)\)"
    r"|(?P<bold>\*{2,3})(?P<strong>\S(?:.*?\S)?)(?P=bold)(?!\*)"
    r"|(?<!\*)\*(?P<italic>[^*\s](?:[^*]*?[^*\s])?)\*(?!\*)"
    r"|(?P<html><!--|</?[A-Za-z][^\n<>]*>|<![A-Z][^\n<>]*>)"
)


def link_target(url, release):
    if https_link(url):
        return url
    try:
        parts = urlsplit(url)
    except ValueError:
        raise NotesError("invalid link URL") from None
    path = parts.path.removeprefix("./")
    require(not parts.scheme and not parts.netloc and path and not path.startswith("/") and
            "\\" not in path and ".." not in path.split("/"),
            "links must use https:// or be relative to the repository")
    return f"{GITHUB}/blob/v{release}/{quote(url.removeprefix('./'), safe='/?#@&=+%:;,-._~')}"


def inline(value, release, **style):
    runs, markdown = [], []

    def append(text, flags):
        if not text:
            return
        if flags:
            runs.append({"text": text, **flags})
        elif runs and isinstance(runs[-1], str):
            runs[-1] += text
        else:
            runs.append(text)

    end = 0
    for match in TOKEN.finditer(value):
        literal = value[end:match.start()]
        append(unescape(literal), style)
        markdown.append(literal)
        end = match.end()
        require(not match["html"], "raw HTML is supported only for details and summary tags")
        if match["escape"]:
            append(match[0][1:], style)
            markdown.append(match[0])
        elif match["code"]:
            append(match["code_text"], {**style, "code": True})
            markdown.append(match[0])
        elif match["url"]:
            start = match.start()
            require(not (start and value[start - 1] == "!" and
                         value[max(0, start - 2):start] != r"\!"),
                    "supply notes artwork through notes.toml")
            link = link_target(match["url"], release)
            formatted, label = inline(match["label"], release, **{**style, "link": link})
            runs.extend(formatted)
            markdown.append(f"[{label}]({link})")
        else:
            marker = match["bold"] or "*"
            flags = {"bold": True} if match["bold"] else {}
            if len(marker) != 2:
                flags["italic"] = True
            formatted, inner = inline(match["strong"] or match["italic"], release, **{**style, **flags})
            runs.extend(formatted)
            markdown.append(f"{marker}{inner}{marker}")
    append(unescape(value[end:]), style)
    markdown.append(value[end:])
    return runs, "".join(markdown)


def plain(value, release):
    runs, _ = inline(value, release)
    return "".join(run if isinstance(run, str) else run["text"] for run in runs)


@dataclass
class Change:
    heading: str
    first: str
    rest: list[str]
    bullet: bool = True

    @property
    def builders(self):
        return self.heading.casefold().startswith("for builders")

    @property
    def known(self):
        return bool(re.match(r"known (?:limits?|issues?)(?:$|\W)", self.heading, re.I))


def read_release(path, release):
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    try:
        start = lines.index(f"## v{release}") + 1
    except ValueError:
        raise NotesError(f"CHANGELOG is missing ## v{release}") from None
    section = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        section.append(line.rstrip())
    while section and not section[0]:
        section.pop(0)
    require(section and not section[0].startswith(("-", "*", "+", "#", "<")),
            "start the CHANGELOG section with a one-line plain summary")
    summary, *body = section
    summary_runs, _ = inline(summary, release)
    require(summary_runs == [summary], "start the CHANGELOG section with a one-line plain summary")
    require(not body or not body[0], "leave a blank line after the one-line summary")
    changes = []
    current = Change("Highlights", "", [], bullet=False)
    in_details = False
    for line in body:
        bullet = BULLET.fullmatch(line)
        if bullet and bullet[1] == "" and not in_details:
            if current.bullet or any(current.rest):
                changes.append(current)
            text = bullet[3]
            lead = LEAD.match(text)
            heading = plain(lead[1] if lead else "Changes", release).rstrip(".:, ")
            current = Change(heading, line, [])
        else:
            current.rest.append(line)
        tag = line.strip()
        if tag.startswith("<details>"):
            in_details = True
        if tag == "</details>":
            in_details = False
    if current.bullet or any(current.rest):
        changes.append(current)
    return summary, changes


def parse_list(lines, start, release):
    items = []
    parents = None
    indent = len(BULLET.fullmatch(lines[start])[1])
    nested_indent = None
    pos = start
    while pos < len(lines):
        line = lines[pos]
        match = BULLET.fullmatch(line)
        if not match:
            if line.strip() or pos + 1 == len(lines) or not BULLET.fullmatch(lines[pos + 1]):
                break
            pos += 1
            continue
        level, _, value = match.groups()
        if len(level) == indent:
            parents = []
            item = {"text": inline(value, release)[0]}
            items.append(item)
            nested_indent = None
        else:
            require(parents is not None and len(level) > indent, "invalid list indentation")
            nested_indent = len(level) if nested_indent is None else nested_indent
            require(len(level) == nested_indent, "list exceeds two levels or has inconsistent indentation")
            parents.append({"text": inline(value, release)[0]})
            items[-1]["items"] = parents
        pos += 1
    return {"type": "list", "items": items}, pos


def parse_blocks(lines, release, in_toggle=False):
    blocks = []
    pos = 0
    while pos < len(lines):
        line = lines[pos].strip()
        if not line:
            pos += 1
        elif (details := DETAILS.fullmatch(line)):
            require(not in_toggle, "toggle inside a toggle")
            end = next((n for n in range(pos + 1, len(lines))
                        if lines[n].strip() == "</details>"), len(lines))
            require(end < len(lines), "details block is missing </details>")
            inner = parse_blocks(lines[pos + 1:end], release, in_toggle=True)
            blocks.append({"type": "toggle", "title": plain(details[1], release), "blocks": inner})
            pos = end + 1
        elif line.startswith("<details>"):
            raise NotesError("start a details block with <details><summary>Title</summary>")
        elif line.startswith("### "):
            blocks.append({"type": "heading", "text": plain(line[4:], release)})
            pos += 1
        elif BULLET.fullmatch(lines[pos]):
            block, pos = parse_list(lines, pos, release)
            blocks.append(block)
        else:
            paragraph = []
            while pos < len(lines):
                part = lines[pos].strip()
                if not part or part.startswith(("### ", "<details>")) or BULLET.fullmatch(lines[pos]):
                    break
                require(not part.startswith(("```", "~~~", "#", ">")) and
                        not re.match(r"\d+[.)] ", part),
                        "unsupported CHANGELOG block syntax")
                paragraph.append(part)
                pos += 1
            blocks.append({"type": "paragraph", "text": inline(" ".join(paragraph), release)[0]})
    return blocks


def app_blocks(change, release):
    lines = [line[2:] if line.startswith("  ") else line for line in change.rest] if change.bullet else change.rest
    if not change.bullet:
        return parse_blocks(lines, release)
    first = BULLET.fullmatch(change.first)[3]
    lead = LEAD.match(first)
    body = lead[2].lstrip(" .:,") if lead else first
    if body:
        lines = [body] + lines
    return parse_blocks(lines, release) or [{"type": "paragraph", "text": inline(first, release)[0]}]


def markdown_lines(lines, release):
    for line in lines:
        if details := DETAILS.fullmatch(line.strip()):
            indent = line[:len(line) - len(line.lstrip())]
            title = inline(details[1], release)[1]
            yield f"{indent}<details><summary>{title}</summary>"
        elif line.strip() == "</details>":
            yield line
        else:
            yield inline(line, release)[1]


def app_sections(changes, screenshots, release):
    sections, known = [], []
    for change in changes:
        blocks = app_blocks(change, release)
        if change.builders:
            continue
        if change.known:
            if change.first and not re.match(r"known (?:limits?|issues?)$", change.heading, re.I):
                known.append({"text": inline(BULLET.fullmatch(change.first)[3], release)[0]})
                blocks = blocks[1:] if blocks[0]["type"] == "paragraph" else blocks
            for block in blocks:
                if block["type"] == "paragraph":
                    known.append({"text": block["text"]})
                elif block["type"] == "list":
                    known.extend(block["items"])
                else:
                    raise NotesError("known issues accept paragraphs and lists")
        else:
            blocks.extend({"type": "image", **image} for image in screenshots.get(change.heading, []))
            sections.append({"heading": change.heading, "blocks": blocks})
    return sections, known
