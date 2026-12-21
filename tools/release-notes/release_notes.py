"""Generate, validate, preview or publish Handtop release notes."""

import argparse
from http.client import HTTPException
from pathlib import Path
import sys

from contract import validate
from generate import TOP, generate
from preview import preview
from publish import publish


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("generate", "validate", "preview", "publish"):
        command = commands.add_parser(name)
        command.add_argument("--release", required=True, help="version without the v prefix")
        command.add_argument("folder", type=Path, help="generated notes folder")
        if name == "generate":
            command.add_argument("--changelog", type=Path, default=TOP / "CHANGELOG.md")
            command.add_argument("--ports", type=Path, default=TOP / "ports/README.md")
            command.add_argument("--images", type=Path, required=True)
            command.add_argument("--notes", type=Path, help="optional notes.toml")
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            args.folder.parent.mkdir(parents=True, exist_ok=True)
            print(generate(args.release, args.changelog, args.ports, args.images, args.notes, args.folder))
        elif args.command == "validate":
            _, images = validate(args.folder, args.release)
            print(f"Valid release notes for v{args.release} ({len(images)} images).")
        elif args.command == "preview":
            print(f"Update details preview (HTML stand-in): {preview(args.folder, args.release)}")
            print(f"GitHub Markdown: {args.folder / f'handtop-v{args.release}-release-notes.md'}")
        else:
            names = publish(args.folder, args.release)
            print(f"Verified v{args.release} notes through the public download URLs ({len(names)} files).")
    except (OSError, ValueError, HTTPException) as exc:
        prefix = "Notes publication failed" if args.command == "publish" else f"Notes {args.command} failed"
        print(f"{prefix}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
