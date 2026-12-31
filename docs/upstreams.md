# Pinned upstreams and the weekly drift check

Most of Handtop comes from Debian, and apt keeps it updated. A few pieces don't: we build or download them ourselves at a pinned version (FFmpeg with the V4L2 request patches, the VA-API driver, ROCKNIX's kernel and firmware, our kernel modules, the cedrus VP9 series, Go, nwg-drawer). **Nothing updates those by itself, and nothing told us when they fell behind.** The codebase audit of 2026-10-30 found exactly that: our FFmpeg was about 390 upstream commits behind Debian's, two CVE fixes among them, while dpkg still showed Debian's version (finding H01, fixed by moving to the release Debian ships, see [video-decode.md](video-decode.md)).

So every such piece is listed in **`build/upstreams.conf`**, and **`tools/check-upstreams.py`** compares each pin with its upstream: weekly in GitHub Actions (`.github/workflows/upstreams.yml`) and whenever you run it by hand.

## The list: `build/upstreams.conf`

One section per piece, with:

| Key | Meaning |
|---|---|
| `what` | What it is and which build step uses it |
| `pin` | The variables that pin it: as `build/config.sh` sees them (it reads the platform's file, `build/platforms/<soc>.sh`, where ROCKNIX's and the kernel toolchain's pins are), or `path:VAR` for another file |
| `shadows` | The Debian package it replaces, if any (our FFmpeg replaces Debian's `libav*`: same names, higher version, pinned above Debian's by `handtop-keyring`) |
| `check` | How the check finds the newest upstream, one per line (below) |
| `files` | Optional for `git-path`. Whitespace-separated upstream filenames relative to the checked directory |
| `constraint` | What limits updating it (ABI, must match ROCKNIX's kernel, ...) |
| `delivery` | How a fix reaches handhelds: as an update (the package named) through Apps → Update, or only with a new image (the boot layer) |
| `waive` | `<upstream version> \| <date> \| <reason>`: an update we know about and deliberately don't take |

Kinds of check:

| Check | Behind when |
|---|---|
| `arm-gnu <VAR>` | Arm has published a newer GNU toolchain than VAR (`X.Y.relN`). Arm has no release list that is easy to read, so the check asks whether the download file exists for the next names (this major and the next, minors 1–4, rel1–3). Fails if our own version's file is gone, so a change of Arm's URLs doesn't go unnoticed |
| `debian-security <package> <VAR>` | Debian's newest version of the package (security tracker, `trixie` and `trixie-security`) differs from `debian_seen`, or its upstream release is newer than ours. Also reports how many CVEs are open in Debian too (nothing to take yet) |
| `git-branch <url> <branch> <VAR>` | The branch head is no longer the pinned commit |
| `git-newer-branches <url> <branch> <VAR>` | A newer branch exists **for our FFmpeg release line** (major.minor of VAR); branches for other lines (n8.x: another libav ABI) are only mentioned |
| `git-head <url> <VAR>` | The default branch has moved past the pinned commit |
| `git-path <url> <branch> <path> <VAR>` | A commit on the branch after the pinned one touches `path`. For a piece taken from one folder of a busy repo (a patch series), where `git-head` would report "behind" almost every week. Fetches the branch's history without file contents (LibreELEC.tv: about 50 MB, a few seconds). A `files` list restricts the count to commits touching any of those exact files. A merge counts when it changes a watched file relative to every parent. Also behind when the pinned commit is no longer on the branch |
| `git-tags <url> <regex> <VAR>` | A newer release tag (by version order) exists |
| `go <VAR>` | A newer patch release of the same Go minor exists (those carry security fixes); a newer minor is only mentioned |
| `follows <section>` | Not checked on its own: updated together with that section (our kernel modules follow ROCKNIX) |
| `none <reason>` | Not checked (Chromium updates its extensions itself) |

Not in the list, because apt updates them: Debian packages, **Tailscale** and **Moonlight** (both from their vendors' own apt repos). Moonlight bundles its own FFmpeg, which only its upstream can fix.

## Running it

```
tools/check-upstreams.py [--report report.md]
```

The drift check needs Python 3, git and network access. It prints a Markdown table. Exit status 0 means everything is current or waived. Exit status 1 means drift, a Go finding, or a failed check. Exit status 2 indicates invalid usage or an unknown check in `upstreams.conf`.

## The weekly issue

`.github/workflows/upstreams.yml` runs the drift check and the Go scan on Mondays. To run them on demand, use Actions → Upstream drift → Run workflow. Drift, scan findings, and failed checks keep **one issue, "Upstream drift"**, open. The workflow replaces its description with the report and comments when the report changes. When both checks pass, it posts the report and closes the issue.

## Checking nwg-drawer for Go vulnerabilities

The weekly workflow uses the build's `NWG_DRAWER_VERSION` and `GO_VERSION` from `build/config.sh`,
and pins govulncheck separately. It scans `./...` in source mode with cgo and the GTK 3,
gtk-layer-shell and GObject Introspection development headers on Ubuntu x86_64.
The issue lists the affected module, its version, the advisory ID, and whether
the scan found a reachable symbol. It also shows the fixed version when known.
[govulncheck documentation on source analysis](https://pkg.go.dev/golang.org/x/vuln/cmd/govulncheck).

For a `stdlib` finding, rebuild nwg-drawer with a Go release that fixes the advisory.
For a dependency finding, look for a nwg-drawer tag that includes the fix.
Follow the usual update steps below and deliver the rebuild in `handtop-desktop`.
Review reachable findings first. For a finding with no reachable symbol,
check whether the advisory applies to the shipped build, especially if it
depends on the target architecture. The version waiver rules below still
apply to pin drift. Scan findings stay in the report while govulncheck reports them.

A failed scan keeps the issue open. Use the workflow log to check the Go
and GTK setup or a failure to reach the upstream source or vulnerability database.

## Handling a "behind" line

1. **Look at what changed upstream** (release notes, the commits, Debian's changelog).
2. Then one of:
   - **Update:** bump the pin where it is defined (`build/config.sh`, `build/platforms/<soc>.sh`, or the file named in `pin`), follow the piece's own update notes (FFmpeg: [video-decode.md](video-decode.md), "Updating FFmpeg"; ROCKNIX: every module in `build/06b`–`06e` is rebuilt against the new kernel, see [kernel.md](kernel.md)), build, test on the device as the PR rules require, and say in the CHANGELOG when it carries security fixes. For FFmpeg also update `debian_seen` to the Debian version you compared with.
   - **Waive:** write `waive = <the upstream version from the report> | <date> | <why>` in the piece's section. The line then shows as waived until upstream moves again.
3. A **check failed** line means the check itself broke (network, a renamed branch, a repo gone): fix the entry, don't waive it.

## Re-syncing the LibreELEC patches

The `files` list in `[libreelec-cedrus]` uses the upstream basename of each patch carried
from LibreELEC. The local 0418 and 0438 patches use different names after
rebasing. Handtop's 0901 patch has no upstream path. Update the list when
re-syncing the series. [Patch origins and rebases](../build/kernel/libreelec/README.md).

## Adding a piece

Anything new that the build downloads or builds outside apt gets a section in `build/upstreams.conf` in the same PR (AGENTS.md), with a `check` that can find its upstream. Run `tools/check-upstreams.py` once to see that the new line works.

## Delivery to handhelds

Since v0.5.0 these pieces ship as packages from Handtop's apt repository, so a fix reaches a card through Apps → Update:

- **FFmpeg:** our build under Debian's own package names with a higher version (`<Debian version>+handtop<rev>`), pinned above Debian's by `handtop-keyring` (Debian's own FFmpeg at −1), rebuilt whenever this check reports a new Debian version ([video-decode.md](video-decode.md), "Updating FFmpeg").
- **The VA-API driver:** `handtop-video`. **nwg-drawer** and **mpris-proxy:** `handtop-desktop`.
- **Kernel modules:** `handtop-modules-h700-<kernel>`, for the kernel the card runs ([kernel.md](kernel.md)).
- **The boot layer** (ROCKNIX's kernel, U-Boot, device trees, firmware) stays reflash-only: a release that needs a new image says so in the Update app, and the card still gets Debian's updates.
