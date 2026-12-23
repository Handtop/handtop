import configparser
import importlib.util
import json
from pathlib import Path

import pytest


TOP = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_upstreams", TOP / "tools/check-upstreams.py")
upstream = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upstream)


@pytest.fixture
def repo(tmp_path):
    upstream.git(tmp_path, "init", "-q", "-b", "main")
    upstream.git(tmp_path, "config", "user.email", "fixture@example.invalid")
    upstream.git(tmp_path, "config", "user.name", "Fixture")
    upstream.git(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / "patches").mkdir()
    return tmp_path


def commit(repo, message, **files):
    for name, content in files.items():
        (repo / name).write_text(content)
    upstream.git(repo, "add", ".")
    upstream.git(repo, "commit", "-qm", message)
    return upstream.git(repo, "rev-parse", "HEAD")


def test_unrelated_changes_and_directory_check(repo):
    pin = commit(repo, "pin", **{"patches/carried.patch": "base"})
    head = commit(repo, "unrelated", **{"patches/other.patch": "new", "carried.patch": "elsewhere"})
    args = [str(repo), "main", "patches/", "PIN"]

    assert upstream.check_git_path(args, {"PIN": pin}, {"files": "carried.patch"})[:3] == (
        pin[:12], pin[:12], False)
    assert upstream.check_git_path(args, {"PIN": pin}, {})[:3] == (pin[:12], head[:12], True)


def test_counts_commits_once_and_waives_latest_matching_commit(repo):
    pin = commit(repo, "pin", **{"patches/one[1].patch": "base", "patches/two.patch": "base"})
    commit(repo, "two tracked files in one commit", **{"patches/one[1].patch": "edit", "patches/two.patch": "edit"})
    (repo / "patches/two.patch").rename(repo / "patches/renamed.patch")
    changed = commit(repo, "rename a tracked file")
    commit(repo, "newer unrelated commit", **{"patches/one1.patch": "untracked"})
    conf = configparser.ConfigParser(interpolation=None)
    conf.read_dict({"cedrus": {
        "check": f"git-path {repo.as_uri()} main patches/ PIN",
        "files": "one[1].patch\ntwo.patch",
        "waive": f"{changed[:12]} | 2026-01-01 | reviewed",
    }})
    row, = upstream.run(conf, {"PIN": pin})
    assert row[:4] == ("cedrus", pin[:12], changed[:12], "waived")
    assert "2 of 3 commits" in row[4]
    assert "Waived 2026-01-01: reviewed" in row[4]
    assert upstream.report([row])[1] is False

    conf["cedrus"]["waive"] = f"{pin[:12]} | 2026-01-01 | stale"
    row, = upstream.run(conf, {"PIN": pin})
    assert row[3] == "behind"
    assert upstream.report([row])[1] is True


def test_checks_side_branch_even_when_merge_tree_matches_pin(repo):
    pin = commit(repo, "pin", **{"patches/carried.patch": "base"})
    upstream.git(repo, "switch", "-q", "-c", "side")
    commit(repo, "temporary patch change", **{"patches/carried.patch": "changed"})
    reverted = commit(repo, "restore patch", **{"patches/carried.patch": "base"})
    upstream.git(repo, "switch", "-q", "main")
    upstream.git(repo, "merge", "--no-ff", "-qm", "merge side", "side")

    row = upstream.check_git_path([str(repo), "main", "patches", "PIN"], {"PIN": pin},
                                  {"files": "carried.patch"})
    assert row[:3] == (pin[:12], reverted[:12], True)
    assert "2 of 3 commits" in row[3]


def test_unrelated_merge_from_before_the_pin_does_not_report_drift(repo):
    commit(repo, "before pin", **{"patches/carried.patch": "old"})
    upstream.git(repo, "branch", "side")
    pin = commit(repo, "pin", **{"patches/carried.patch": "pinned"})
    upstream.git(repo, "switch", "-q", "side")
    commit(repo, "unrelated side change", **{"other": "new"})
    upstream.git(repo, "switch", "-q", "main")
    upstream.git(repo, "merge", "--no-ff", "-qm", "merge side", "side")

    row = upstream.check_git_path([str(repo), "main", "patches", "PIN"], {"PIN": pin},
                                  {"files": "carried.patch"})
    assert row[:3] == (pin[:12], pin[:12], False)
    assert "2 commits on main since the pin, none touch" in row[3]


def test_edit_introduced_in_a_merge_is_counted(repo):
    pin = commit(repo, "pin", **{"patches/carried.patch": "base"})
    upstream.git(repo, "switch", "-q", "-c", "side")
    commit(repo, "unrelated side change", **{"other": "new"})
    upstream.git(repo, "switch", "-q", "main")
    upstream.git(repo, "merge", "--no-ff", "--no-commit", "side")
    merge = commit(repo, "merge with a patch edit", **{"patches/carried.patch": "merged"})
    commit(repo, "unrelated later change", **{"other": "more"})

    row = upstream.check_git_path([str(repo), "main", "patches", "PIN"], {"PIN": pin},
                                  {"files": "carried.patch"})
    assert row[:3] == (pin[:12], merge[:12], True)
    assert "1 of 3 commits" in row[3]


def test_missing_pin_still_reports_drift(repo):
    head = commit(repo, "branch start", **{"patches/carried.patch": "base"})
    missing = "0" * 40
    row = upstream.check_git_path([str(repo), "main", "patches", "PIN"], {"PIN": missing},
                                  {"files": "carried.patch"})
    assert row[:3] == (missing[:12], head[:12], True)
    assert "pinned commit not found" in row[3]


PINS = {"GO_VERSION": "1.27.5", "NWG_DRAWER_VERSION": "v0.7.5"}
SCAN_CONFIG = {"config": {"protocol_version": "v1.0.0", "scan_mode": "source",
                          "scan_level": "symbol", "go_version": "go1.27.5"}}


def test_scan_reports_reachability_and_deduplicates_findings(tmp_path):
    output = tmp_path / "findings.json"
    module = {"module": "stdlib", "version": "v1.27.5"}
    messages = [
        SCAN_CONFIG,
        {"osv": {"id": "GO-2000-0001"}},
        {"finding": {"osv": "GO-2000-0001", "trace": [module], "fixed_version": "v1.27.6"}},
        {"finding": {"osv": "GO-2000-0001", "trace": [{**module, "function": "Example"}],
                     "fixed_version": "v1.27.6"}},
        {"finding": {"osv": "GO-2000-0002", "trace": [{"module": "example.invalid/lib", "version": "v1.0.0"}]}},
        {"osv": {"id": "GO-2000-0003"}},
    ]
    output.write_text("\n".join(json.dumps(message, indent=2) for message in messages))

    text, bad = upstream.report(upstream.govulncheck_rows(output, PINS))
    assert bad
    assert text.count("[GO-2000-0001]") == 1
    assert "| nwg-drawer / stdlib | " in text
    assert "[GO-2000-0001](https://pkg.go.dev/vuln/GO-2000-0001), reachable symbol." in text
    assert "| nwg-drawer / example.invalid/lib | " in text
    assert "[GO-2000-0002](https://pkg.go.dev/vuln/GO-2000-0002), no reachable symbol found." in text
    assert "GO-2000-0003" not in text


def test_scan_reports_clean_only_for_valid_stream(tmp_path):
    output = tmp_path / "findings.json"
    assert upstream.govulncheck_rows(output, PINS)[0][3] == "check failed"

    output.write_text(json.dumps(SCAN_CONFIG) + "\n{")
    assert upstream.govulncheck_rows(output, PINS)[0][3] == "check failed"

    output.write_text(json.dumps(SCAN_CONFIG))
    assert upstream.govulncheck_rows(output, {**PINS, "GO_VERSION": "1.28.0"})[0][3] == "check failed"
    assert upstream.govulncheck_rows(output, PINS)[0][3] == "ok"
