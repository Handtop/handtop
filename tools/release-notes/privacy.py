"""Screen the staged files that can become public release notes."""

from html import unescape
import ipaddress
import json
import re
from urllib.parse import unquote, urlsplit

from contract import DOCUMENT, MAX_DOCUMENT, read_limited, reject_constant, require

PRIVATE_TEXT = re.compile(
    r"file://|\b[A-Z]:(?:\\|/(?!/))|\\\\[\w.-]+[\\/]|(?<![:/\w])//[\w.-]+/"
    r"|(?<![\w./-])(?:~/|/(?:home|users|root|mnt|media|private|tmp|run/user)/)\S"
    r"|\b[\w.-]+\\[^\W_][\w.$-]*"
    r"|\b(?:localhost|[\w-]+\.(?:local|internal|lan))\b"
    r"|\b(?:build|runner|workstation|desktop|laptop|srv|vm)[-_][0-9]+\b"
    r"|(?:\"[^\"\r\n]+\"|[\w.+!#$%&'*/=?^{}~|-]+)@(?:[\w-]+\.)+[^\W\d_][\w-]*"
    r"|(?m:^[ \t]*(?:[-*+] +)?tester [\w-]+[.!]?[ \t]*$)",
    re.I,
)
IPV4 = re.compile(r"(?<![\w.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?!\w|\.[0-9])")
IPV6 = re.compile(r"(?<![\w:])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f:.]*(?<!\.)(?![\w:])", re.I)
URL = re.compile(r"https?://[^\s<>\"'`)\]]+(?:\][^\s<>\"'`)]*)?", re.I)
EMPHASIS = re.compile(r"[*`]+|(?<=\w)_+(?=\w)")


def private_address(text):
    for pattern in (IPV4, IPV6):
        for match in pattern.finditer(text):
            try:
                address = ipaddress.ip_address(match[0])
            except ValueError:
                continue
            if address.is_loopback or address.is_link_local or address.is_private:
                return True
    for match in URL.finditer(text):
        try:
            host = urlsplit(match[0]).hostname
        except ValueError:
            continue
        if host and "." not in host.rstrip(".") and ":" not in host:
            return True
    return False


def check_public(text):
    text = unquote(unescape(text))
    require(not (PRIVATE_TEXT.search(text) or private_address(text)),
            "public notes may contain a private path, address, machine name or account")


def screen_fields(pairs):
    for key, value in pairs:
        check_public(key)
        # Each object is visited by the decoder, including values of duplicate keys.
        pending = [value]
        while pending:
            item = pending.pop()
            if isinstance(item, str):
                check_public(item)
            elif isinstance(item, list):
                pending.extend(item)
        if key == "text" and isinstance(value, list):
            # Rich text is displayed by joining runs without any added whitespace.
            runs = [run if isinstance(run, str) else run.get("text")
                    if isinstance(run, dict) else None for run in value]
            if all(isinstance(run, str) for run in runs):
                check_public("".join(runs))
    return dict(pairs)


def markdown_names(release):
    return (f"handtop-v{release}-release-notes.md", f"handtop-v{release}-test-required-notes.md")


def screen_outputs(folder, release):
    raw = read_limited(folder / DOCUMENT, MAX_DOCUMENT).decode("utf-8")
    check_public(raw)
    json.loads(raw, object_pairs_hook=screen_fields, parse_constant=reject_constant)
    for name in markdown_names(release):
        path = folder / name
        if path.exists():
            text = path.read_bytes().decode("utf-8-sig")
            check_public(text)
            check_public(EMPHASIS.sub("", text))
