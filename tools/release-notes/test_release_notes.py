import copy
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
import json
from pathlib import Path
import random
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import warnings

from PIL import Image, PngImagePlugin

from changelog import app_sections, inline, parse_blocks, read_release
from contract import DOCUMENT, Document, MAX_IMAGE, NotesError, asset_root, validate, validate_image
from fixtures.invalid_cases import CASES, RELEASE, materialize
from generate import TOP, check_public, encode_image, generate
from preview import preview
from publish import publish

FIXTURES = Path(__file__).parent / "fixtures"
SUMMARIES = {
    "0.6.0": [
        'Handtop starts running on other handhelds: the RG35XX SP, RG40XX V and RG CubeXX get their first images, waiting for testers. Plus the Reporter app, and a Christmas theme with snow.',
        'New: other handhelds, "Test required"', 'Every part of the desktop follows the real screen size',
        'New: Reporter', 'New theme: Christmas Eve', 'Christmas snow', 'FFmpeg 7.1.6', 'Fixes', 'Known limits',
    ],
    "0.6.1": [
        'Fixes and small additions: games find the controller even when started in desktop mode, Moonlight sees the handheld as one controller, a Date & time app with timezones, and rotation for an...',
        'Games see the controller when started in desktop mode', 'Moonlight sees the handheld as one controller',
        'New: Date & time', 'Display: rotate the external monitor', 'Fixes', 'Known limits',
    ],
    "0.6.2": [
        'Bluetooth headphones get sound, wallpapers fit every screen, home folders with things to try, Doom, and clearer screens while an update installs.',
        'Bluetooth headphones and speakers play sound', 'Wallpapers fit each screen', 'New: home folders',
        'Things to try, on new images', 'New: Doom', 'Update: clearer screens while installing', 'Fixes',
        'Security updates from Debian, in the images and the update', 'Test required models', 'Known limits',
    ],
    "0.6.3": [
        "After installing, open Update and check again for the latest release. Updates now come from Handtop's own address, and the Display app changes nothing until you apply it.",
        'Updates come from apt.handtop.org', 'Debian security updates for passwd and wpasupplicant',
        'Known limit — edited sources and a held keyring can keep a card on the old archive',
        'Moving from v0.4.0 or v0.4.1', 'Display app: nothing changes until you apply it', 'Fixes',
        'Downloads', 'Handtop moved to the Handtop organization on GitHub', 'Test required models',
    ],
    "0.6.4": ['Update details can show formatted text and pictures.', 'Illustrated notes', 'Known limits'],
}


class ChangelogTest(unittest.TestCase):
    def test_historical_releases_and_signed_summary(self):
        spec = spec_from_file_location("package_builder", TOP / "build/pkg/build-platform-debs.py")
        builder = module_from_spec(spec)
        spec.loader.exec_module(builder)
        for release, expected in SUMMARIES.items():
            with self.subTest(release=release):
                path = FIXTURES / "rich-changelog.md" if release == RELEASE else TOP / "CHANGELOG.md"
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", ResourceWarning)
                    self.assertEqual(builder.release_notes(path, release), expected)
                summary, changes = read_release(path, release)
                if release == "0.6.1":
                    self.assertTrue(summary.startswith(expected[0].removesuffix("...")))
                    self.assertTrue(summary.endswith("external monitor."))
                else:
                    self.assertEqual(summary, expected[0])
                sections, issues = app_sections(changes, {}, release)
                self.assertTrue(issues)
                self.assertTrue(sections)
                self.assertEqual(changes[-1].heading, "For builders")
                self.assertNotIn("For builders", repr(sections))

    def test_rich_changelog(self):
        summary, changes = read_release(FIXTURES / "rich-changelog.md", RELEASE)
        sections, issues = app_sections(changes, {}, RELEASE)
        blocks = sections[0]["blocks"]
        self.assertEqual([b["type"] for b in blocks],
                         ["paragraph", "heading", "paragraph", "list", "toggle"])
        self.assertEqual(blocks[1]["text"], "On the offer page")
        self.assertIn({"text": "both", "bold": True, "italic": True}, blocks[0]["text"])
        self.assertIn({"text": "italic", "italic": True}, blocks[0]["text"])
        self.assertIn({"text": "code<&*>", "code": True}, blocks[0]["text"])
        self.assertIn("A & B < C * D", blocks[0]["text"][-1])
        self.assertIn({"text": "Update guide",
                       "link": "https://github.com/Handtop/handtop/blob/v0.6.4/docs/apps/update.md"},
                      blocks[2]["text"])
        self.assertIn({"text": "the project", "link": "https://handtop.org/"}, blocks[2]["text"])
        self.assertIn({"text": "style", "bold": True}, blocks[3]["items"][0]["items"][0]["text"])
        self.assertEqual([b["type"] for b in blocks[4]["blocks"]], ["paragraph", "heading", "list"])
        self.assertEqual(issues[0]["text"][0], {"text": "Offline", "italic": True})
        Document(dict(schema=1, release=RELEASE, title="Handtop", summary=summary,
                      sections=sections, known_issues=issues), RELEASE)

    def test_unsupported_syntax(self):
        for lines, message in [
            (["<script>word</script>"], "raw HTML"),
            (["- first", "  - second", "    - third"], "two levels"),
            (["<details><summary>One</summary>", "<details><summary>Two</summary>",
              "text", "</details>", "</details>"], "toggle inside"),
            (["<details>"], "start a details block"),
            (["<details><summary>One</summary>", "text"], "missing"),
            (["![external](https://example.com/pic.png)"], "artwork"),
        ]:
            with self.subTest(lines=lines), self.assertRaisesRegex(NotesError, message):
                parse_blocks(lines, RELEASE)
        for url in ("http://example.com/", "javascript:alert", "//example.com", "../private.txt"):
            with self.subTest(url=url), self.assertRaisesRegex(NotesError, "https"):
                inline(f"[link]({url})", RELEASE)

    def test_privacy_checks(self):
        for value in (r"C:\Users\test\pic.png", "/home/example/pic.png", "https://host.local",
                      "http://192.168.123.8/", "contact@example.test", "file://local/path"):
            with self.subTest(value=value), self.assertRaises(NotesError):
                check_public(value)


class ContractTest(unittest.TestCase):
    def test_valid_fixtures(self):
        for folder, release, count in (("v0.6.0", "0.6.0", 1), ("v0.6.2", "0.6.2", 0),
                                       ("rich", RELEASE, 1)):
            with self.subTest(folder=folder):
                _, images = validate(FIXTURES / folder, release)
                self.assertEqual(len(images), count)

    def test_invalid_fixtures(self):
        with TemporaryDirectory() as tmp:
            for name, error in CASES.items():
                with self.subTest(case=name):
                    folder = Path(tmp) / name
                    materialize(folder, name)
                    with self.assertRaisesRegex((OSError, NotesError), error):
                        validate(folder, RELEASE)

    def test_string_limits_and_forward_compatibility(self):
        original, _ = validate(FIXTURES / "rich", RELEASE)
        accepted = copy.deepcopy(original)
        accepted["future_key"] = {"note": "ignored"}
        accepted["sections"][0]["blocks"].append({"type": "future-block", "html": "<unused>"})
        Document(accepted, RELEASE)
        for section, key, value in [
            ("top", "summary", "é" * 401), ("top", "title", "x" * 81),
            ("section", "heading", "x" * 101), ("block", "text", ["*" * 1001]),
            ("block", "text", ["a"] * 41),
            ("block", "text", [{"text": "x", "link": "https://example.com/" + "x" * 300}]),
        ]:
            with self.subTest(key=key, section=section):
                data = copy.deepcopy(original)
                node = {"top": data, "section": data["sections"][0],
                        "block": data["sections"][0]["blocks"][0]}[section]
                node[key] = value
                with self.assertRaises(NotesError):
                    Document(data, RELEASE)

    def test_metadata_and_resize(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.png"
            pnginfo = PngImagePlugin.PngInfo()
            pnginfo.add_text("Comment", "private source metadata")
            Image.new("RGB", (2560, 1440), "navy").save(source, pnginfo=pnginfo)
            raw, extension, size = encode_image(source)
            self.assertEqual((extension, size), ("png", (1280, 720)))
            self.assertEqual((raw, extension, size), encode_image(source))
            with Image.open(BytesIO(raw)) as result:
                self.assertEqual(result.info, {})
            entry = dict(bytes=source.stat().st_size, width=2560, height=1440,
                         sha256=hashlib.sha256(source.read_bytes()).hexdigest())
            with self.assertRaisesRegex(NotesError, "metadata"):
                validate_image(source, entry)

    def test_large_png_reencodes_as_jpeg(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "noise.png"
            random_bytes = random.Random(27).randbytes(1280 * 720 * 3)
            Image.frombytes("RGB", (1280, 720), random_bytes).save(source)
            self.assertGreater(source.stat().st_size, MAX_IMAGE)
            raw, extension, size = encode_image(source)
            self.assertEqual(extension, "jpg")
            self.assertLessEqual(len(raw), MAX_IMAGE)
            out = Path(tmp) / "handtop-notes-1.jpg"
            out.write_bytes(raw)
            validate_image(out, dict(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
                                     width=size[0], height=size[1]))

    def test_preview_escapes_and_collapses(self):
        with TemporaryDirectory() as tmp:
            output = Path(tmp)
            (output / DOCUMENT).write_bytes((FIXTURES / "rich" / DOCUMENT).read_bytes())
            (output / "handtop-notes-1.png").write_bytes(
                (FIXTURES / "rich/handtop-notes-1.png").read_bytes())
            html = preview(output, RELEASE).read_text(encoding="utf-8")
            self.assertIn("A &amp; B &lt; C * D", html)
            self.assertIn("<details><summary>", html)
            self.assertIn("Update guide (github.com)", html)


class GenerateTest(unittest.TestCase):
    def test_release_end_to_end_and_rerun_without_artwork(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            output = folder / "generated"
            release = RELEASE
            for model in ("rg35xx-h", "rg35xx-sp", "rg40xx-v", "rgcubexx"):
                for ram in ("", "-DDR3"):
                    name = f"handtop-20261221-v{release}-{model}{ram}.img.xz"
                    (folder / name).touch()
                    (folder / f"{name}.sha256").write_text(f'{"0" * 64}  {name}\n', encoding="utf-8")
            (folder / "packages.txt").write_text(f'handtop {release} all {"0" * 64}\n', encoding="utf-8")
            screen = folder / "private-source-name.png"
            Image.new("RGB", (12, 12), "black").save(screen)
            config = folder / "notes.toml"
            config.write_text('tested = ["RG35XX H: update and rollback passed."]\n'
                              '[cover]\nfile = "private-source-name.png"\nalt = "A handheld"\n'
                              '[[screenshots]]\nfile = "private-source-name.png"\n'
                              'item = "Illustrated notes"\nalt = "Desktop"\n', encoding="utf-8")
            inputs = (release, FIXTURES / "rich-changelog.md", TOP / "ports/README.md", folder)
            primary = generate(*inputs, config, output)
            data, images = validate(output, release)
            self.assertEqual(set(images), {"handtop-notes-cover.png", "handtop-notes-1.png"})
            body = primary.read_text(encoding="utf-8")
            self.assertIn("RG35XX H: update and rollback passed.", body)
            self.assertIn("For builders", body)
            self.assertNotIn("For builders", repr(data))
            self.assertNotIn("private-source-name", body)
            self.assertIn(f"{asset_root(release)}/handtop-notes-1.png", body)
            self.assertIn("\n  Desktop\n", body)
            test_page = (output / f"handtop-v{release}-test-required-notes.md").read_text(encoding="utf-8")
            self.assertIn("rg35xx-sp-DDR3.img.xz", test_page)
            self.assertIn("Features confirmed", test_page)
            self.assertNotIn("rg35xx-h.img.xz", test_page)
            self.assertNotIn("handtop-notes-", test_page)
            generate(*inputs, None, output)
            self.assertEqual(validate(output, release)[1], {})
            self.assertFalse(any(output.glob("handtop-notes-*.png")))
            self.assertNotIn("**Tested:**", primary.read_text(encoding="utf-8"))
            saved = (output / DOCUMENT).read_bytes()
            changelog = folder / "CHANGELOG.md"
            changelog.write_text(f"## v{RELEASE}\n" + "x" * 401 + "\n\n- **Feature.** Detail.\n",
                                 encoding="utf-8")
            with self.assertRaisesRegex(NotesError, "400 characters"):
                generate(release, changelog, inputs[2], folder, None, output)
            self.assertEqual((output / DOCUMENT).read_bytes(), saved)


class PublishTest(unittest.TestCase):
    @patch("publish.public_download")
    @patch("publish.subprocess.run")
    def test_uploads_then_public_readback(self, gh, download):
        folder = FIXTURES / "v0.6.0"
        events = []

        def upload(argv, **kwargs):
            name = Path(argv[-1]).name
            events.append(("upload", name))
            self.assertEqual(argv[:-1], ["gh", "release", "upload", "v0.6.0",
                                         "--repo", "Handtop/handtop", "--clobber"])
            self.assertTrue(kwargs["check"])
            self.assertEqual(Path(argv[-1]).read_bytes(), (folder / name).read_bytes())

        def get(url, cap):
            name = url.removeprefix(f"{asset_root('0.6.0')}/")
            events.append(("read", name))
            data = (folder / name).read_bytes()
            self.assertEqual(cap, len(data))
            return data

        gh.side_effect, download.side_effect = upload, get
        names = publish(folder, "0.6.0")
        self.assertEqual(names, ["handtop-notes-cover.png", DOCUMENT])
        self.assertEqual(events, [(step, name) for step in ("upload", "read") for name in names])

    @patch("publish.public_download")
    @patch("publish.subprocess.run")
    def test_failed_art_never_uploads_document(self, gh, download):
        gh.side_effect = subprocess.CalledProcessError(1, "gh")
        with self.assertRaisesRegex(NotesError, "could not upload handtop-notes-cover.png"):
            publish(FIXTURES / "v0.6.0", "0.6.0")
        gh.assert_called_once()
        download.assert_not_called()

    @patch("publish.public_download")
    @patch("publish.subprocess.run")
    def test_readback_checks_valid_but_different_copy(self, gh, download):
        folder = FIXTURES / "v0.6.2"
        raw = (folder / DOCUMENT).read_bytes()
        download.return_value = raw.replace(b"Bluetooth", b"BLUETOOTH")
        with self.assertRaisesRegex(NotesError, "public copy"):
            publish(folder, "0.6.2")
