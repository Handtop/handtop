import contextlib
from email.message import Message
import hashlib
from http.client import IncompleteRead
from io import BytesIO, StringIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from contract import DOCUMENT, MAX_IMAGE, NotesError, asset_root
from download import download, main as download_main
from privacy import markdown_names
from publish import public_download, publish
from release_notes import main

FIXTURES = Path(__file__).parent / "fixtures"
COVER = "handtop-notes-cover.png"


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.release = "0.6.0"
        self.folder = FIXTURES / f"v{self.release}"
        self.assets = {name: (self.folder / name).read_bytes() for name in (COVER, DOCUMENT)}
        self.view = {
            "tagName": f"v{self.release}", "publishedAt": "2026-12-21T01:00:00Z",
            "isPrerelease": False, "isDraft": False, "assets": [],
        }
        self.events = []
        self.gh = self.enterContext(patch("publish.subprocess.run", side_effect=self.run_gh))
        self.get = self.enterContext(patch("publish.public_download", side_effect=self.get_asset))

    def run_gh(self, argv, *, cwd, check, timeout, **kwargs):
        self.assertEqual(argv[:2], ["gh", "release"])
        self.assertEqual(argv[3:6], ["v0.6.0",
                                    "--repo", "github.com/Handtop/handtop"])
        self.assertTrue(check)
        if argv[2] == "view":
            self.events.append(("view", argv[3]))
            self.assertEqual(argv[6:], ["--json", "tagName,publishedAt,isDraft,isPrerelease,assets"])
            self.assertTrue((cwd / DOCUMENT).is_file())
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.view).encode())
        self.assertEqual(argv[2], "upload")
        name = argv[-1]
        self.assertEqual(argv[6:], ["--clobber", name])
        self.assertIn(name, self.assets)
        self.assertEqual((cwd / name).read_bytes(), self.assets[name])
        self.events.append(("upload", name))
        return subprocess.CompletedProcess(argv, 0)

    def get_asset(self, url, cap, deadline):
        name = url.removeprefix(f"{asset_root(self.release)}/")
        data = self.assets[name]
        self.assertGreaterEqual(cap, len(data))
        self.events.append(("read", name))
        return data

    def run_publish(self):
        return publish(self.folder, self.release)

    def listed_asset(self, name):
        digest = hashlib.sha256(self.assets[name]).hexdigest()
        return {"name": name, "digest": f"sha256:{digest}", "state": "uploaded"}

    def test_uploads_basenames_then_public_readback_even_with_hash_in_staging_path(self):
        with TemporaryDirectory(prefix="packages.txt#scratch") as parent:
            def make_staging(**kwargs):
                return TemporaryDirectory(dir=parent, **kwargs)

            with patch("publish.TemporaryDirectory", side_effect=make_staging):
                names = self.run_publish()
            for call in self.gh.call_args_list:
                self.assertIn("#", str(call.kwargs["cwd"]))
        self.assertEqual(names, [COVER, DOCUMENT])
        self.assertEqual(self.events, [("view", "v0.6.0"), ("upload", COVER),
                                       ("upload", DOCUMENT), ("read", COVER), ("read", DOCUMENT)])
        self.assertEqual(self.get.call_args_list[0].args[-1], self.get.call_args_list[1].args[-1])

    def test_unchanged_assets_skip_uploads_with_digest_or_bytes(self):
        self.view["assets"] = [self.listed_asset(COVER), {"name": DOCUMENT}, {"name": "packages.txt"}]
        self.run_publish()
        self.assertEqual(self.events, [("view", "v0.6.0"), ("read", DOCUMENT),
                                       ("read", COVER), ("read", DOCUMENT)])
        self.gh.assert_called_once()

    def test_changed_art_and_document_upload_in_order(self):
        self.view["assets"] = [{"name": COVER, "digest": "sha256:" + "0" * 64},
                               {"name": DOCUMENT}]
        self.get.side_effect = [b"old notes", self.assets[COVER], self.assets[DOCUMENT]]
        self.run_publish()
        self.assertEqual(self.events, [("view", "v0.6.0"), ("upload", COVER), ("upload", DOCUMENT)])
        self.assertEqual([call.args[0] for call in self.get.call_args_list],
                         [f"{asset_root(self.release)}/{name}" for name in (DOCUMENT, COVER, DOCUMENT)])

    def test_repair_broken_art_leaves_byte_identical_document(self):
        self.view["assets"] = [self.listed_asset(DOCUMENT), {"name": COVER, "state": "starter"}]
        self.run_publish()
        self.assertEqual(self.events, [("view", "v0.6.0"), ("upload", COVER), ("read", COVER),
                                       ("read", DOCUMENT)])

    def test_reject_missing_unpublished_or_nonmatching_release_before_upload(self):
        for change in ({"tagName": "v9.9.9"}, {"publishedAt": None}, {"isDraft": True},
                       {"isPrerelease": True}, {"isDraft": None}):
            self.events.clear()
            self.view.update(change)
            with self.subTest(change=change), self.assertRaisesRegex(NotesError, "published release"):
                self.run_publish()
            self.assertEqual(self.events, [("view", "v0.6.0")])
            self.view.update({"isDraft": False, "isPrerelease": False,
                              "tagName": "v0.6.0", "publishedAt": "2026-12-21T01:00:00Z"})
        self.gh.side_effect = subprocess.CalledProcessError(1, "gh")
        self.gh.reset_mock()
        with self.assertRaisesRegex(NotesError, "could not inspect release"):
            self.run_publish()
        self.gh.assert_called_once()
        self.get.assert_not_called()

    def test_private_edits_to_staged_outputs_stop_before_gh(self):
        with TemporaryDirectory() as tmp:
            self.folder = Path(tmp)
            for name, data in self.assets.items():
                (self.folder / name).write_bytes(data)
            private_doc = json.loads(self.assets[DOCUMENT])
            private_doc["future"] = {"private": "alice@例子.测试"}
            for name, data in (
                (DOCUMENT, json.dumps(private_doc, ensure_ascii=True).encode("utf-8")),
                (markdown_names(self.release)[0], b"Contact ali**ce**@exa**mple.org**"),
                (markdown_names(self.release)[1], b"From //lab-server/share/report"),
            ):
                path = self.folder / name
                path.write_bytes(data)
                with self.subTest(name=name), self.assertRaisesRegex(NotesError, "private path"):
                    self.run_publish()
                if name == DOCUMENT:
                    path.write_bytes(self.assets[DOCUMENT])
                else:
                    path.unlink()
        self.gh.assert_not_called()
        self.get.assert_not_called()

    def test_failed_art_never_uploads_document(self):
        def fail_upload(argv, **kwargs):
            if argv[2] == "upload":
                raise subprocess.CalledProcessError(1, argv)
            return self.run_gh(argv, **kwargs)

        self.gh.side_effect = fail_upload
        with self.assertRaisesRegex(NotesError, "could not upload handtop-notes-cover.png"):
            self.run_publish()
        self.assertEqual([call.args[0][2] for call in self.gh.call_args_list], ["view", "upload"])
        self.get.assert_not_called()

    def test_readback_checks_valid_but_different_copy(self):
        doc = self.assets[DOCUMENT].replace(b'"Handtop v0.6.0"', b'"HANDTOP v0.6.0"')
        self.assertNotEqual(doc, self.assets[DOCUMENT])
        self.get.side_effect = [self.assets[COVER], doc]
        with self.assertRaisesRegex(NotesError, "public copy"):
            self.run_publish()


class DownloadTest(unittest.TestCase):
    url = "https://github.com/example/project/releases/download/v0.6.4/handtop-notes.json"

    def response(self, status=200, raw=b"test", **headers):
        response = Mock()
        response.status = status
        response.headers = Message()
        for name, value in headers.items():
            response.headers[name.replace("_", "-")] = value
        response.read.side_effect = BytesIO(raw).read
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        return response

    def setUp(self):
        factory = self.enterContext(patch("download.build_opener"))
        self.opener = factory.return_value

    def test_no_cache_and_no_redirect_body(self):
        redirect = self.response(302, Location="https://assets.example.org/file", Content_Length="999999")
        result = self.response(Content_Length="4")
        self.opener.open.side_effect = [redirect, result]
        self.assertEqual(download(self.url, 4), b"test")
        redirect.read.assert_not_called()
        redirect.__exit__.assert_called_once()
        self.assertEqual([call.args[0].full_url for call in self.opener.open.call_args_list],
                         [self.url, "https://assets.example.org/file"])
        for call in self.opener.open.call_args_list:
            self.assertEqual(call.args[0].get_header("Cache-control"), "no-cache")
        result.read.assert_called_once_with(5)

    def test_http_status_and_exact_size(self):
        for response, cap, failure in (
            (self.response(206, Content_Length="4"), 4, "HTTP 206"),
            (self.response(Content_Length="5"), 5, "Content-Length differs"),
            (self.response(Content_Length="invalid"), 4, "invalid.*Content-Length"),
            (self.response(raw=b"five+", Content_Length="5"), 4, "exceeds its size"),
            (self.response(raw=b"five+"), 4, "exceeds its size"),
        ):
            with self.subTest(failure=failure):
                self.opener.open.return_value = response
                with self.assertRaisesRegex(NotesError, failure):
                    download(self.url, cap)

    def test_redirect_count_and_scheme_are_bounded(self):
        redirects = [self.response(302, Location=f"https://assets.example.org/{n}") for n in range(4)]
        self.opener.open.side_effect = redirects
        with self.assertRaisesRegex(NotesError, "three redirects"):
            download(self.url, 4)
        self.assertEqual(self.opener.open.call_count, 4)
        for redirect in redirects:
            redirect.read.assert_not_called()

        self.opener.open.reset_mock()
        redirect = self.response(302, Location="http://assets.example.org/cleartext")
        self.opener.open.side_effect = [redirect]
        with self.assertRaisesRegex(NotesError, "must use HTTPS"):
            download(self.url, 4)
        self.opener.open.assert_called_once()

    @patch("publish.subprocess.run")
    @patch("publish.time.monotonic", return_value=100)
    def test_deadline_limits_entire_download_process(self, monotonic, run):
        run.side_effect = subprocess.TimeoutExpired("downloader", 2.5)
        with self.assertRaisesRegex(NotesError, "deadline expired"):
            public_download(self.url, MAX_IMAGE, deadline=102.5)
        self.assertEqual(run.call_args.kwargs["timeout"], 2.5)
        run.reset_mock()
        with self.assertRaisesRegex(NotesError, "deadline expired"):
            public_download(self.url, MAX_IMAGE, deadline=99)
        run.assert_not_called()

    def test_cli_contains_http_protocol_errors(self):
        with (patch("download.sys.argv", ["download.py", self.url, "4"]),
              patch("download.download", side_effect=IncompleteRead(b"t", 3)),
              contextlib.redirect_stderr(StringIO()) as errors):
            self.assertEqual(download_main(), 1)
        self.assertIn("Public release download failed: IncompleteRead", errors.getvalue())
        with (patch("release_notes.publish", side_effect=IncompleteRead(b"t", 3)),
              contextlib.redirect_stderr(StringIO()) as errors):
            self.assertEqual(main(["publish", "--release", "0.6.4", "."]), 1)
        self.assertIn("Notes publication failed: IncompleteRead", errors.getvalue())
