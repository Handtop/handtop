# Release notes

Write the changes in `CHANGELOG.md`. The tools use that version's section for the GitHub
release page and the Update details. The package build still extracts the signed
`Handtop-Changes` summary from that section. Put essential upgrade instructions and security
notices where someone reading the summary will see them.

## Write the CHANGELOG section

After `## vX.Y.Z`, write a one-line plain summary and leave a blank line. Add a top-level
bullet per change. Its bold lead becomes the app section heading. The rest becomes the first
paragraph. A bullet without a bold lead appears under “Changes.” Text before the first bullet
appears under “Highlights.”

```markdown
## v0.6.4
Update can show pictures and details about the release.

- **Illustrated release notes.** Open **Release notes** for more about the update.

  ### While checking for updates

  - The offer shows the cover, when available.
    - Screenshots appear in the details.

  <details><summary>Where the details come from</summary>

  See the [Update guide](docs/apps/update.md).

  </details>

- **Known limits.**
  - The signed summary stays available offline.

- **For builders:** generate both pages before publication.
```

Indent continuation paragraphs, `###` subheadings, lists and entire details blocks by two
spaces to keep them within a change. Indent a sub-list by two more spaces. Lists can have
two levels inside a section. Put `<details><summary>Title</summary>` and `</details>` on their
own lines. Use blank lines around the Markdown inside a toggle so GitHub renders it.

Use `**bold**`, `*italic*`, backticks for inline code and `[text](https://example.org)`.
Put each link at the end of its paragraph or list item, with no surrounding parentheses or
trailing punctuation: Update before v0.6.5 shows each link as its own button after the text.
Repository-relative links point to the file at the release tag. Escape literal Markdown
punctuation with a backslash when needed. Other raw HTML, fenced code, block quotes, ordered
lists, nested toggles and deeper lists produce errors. Text outside the supported inline
styles is displayed as text in Update.

“Known limit,” “Known limits” and “Known issues” bullets go under Known issues. Their body can
contain paragraphs and lists. “For builders” appears only on GitHub.

Use at most 400 characters for the summary, 80 for the title, 100 per heading or toggle title
and 120 for image alt text. A paragraph or list item can contain up to 1,000 characters and 40
runs. URLs are limited to 300 characters. The app document can hold 24 sections, 40 blocks
per section, 20 blocks per toggle, 30 items per list, 12 known issues and 30,000 text
characters, with a 64 KiB JSON limit. Limit violations fail generation before replacing output.

## Add artwork and release evidence

Save an optional `notes.toml`. Paths are relative to the TOML file. A screenshot's `item` matches
the section heading, using the bold lead without trailing punctuation. Use `alt` for a short
public description.

```toml
# Replace these examples with the release's recorded results.
tested = ["RG35XX H DDR4: update, rollback and second update passed."]
test_required_tested = ["The virtual test passed for all release models."]
test_required_focus = ["RG35XX SP: check sleep and wake with the lid."]

[cover]
file = "cover.png"
alt = "The Handtop desktop on an RG35XX H"

[[screenshots]]
item = "Illustrated release notes"
file = "update-details.png"
alt = "Update showing the details for this release"
```

Omit any test results for which there is no evidence. Model status comes from the table in
`ports/README.md`. The Test required page links to each model's report and lists its image
checksums.


Review all public copy and image pixels. Remove private paths, hostnames, names and other
personal data. The generator rejects common private path, address and email patterns.
It discards source filenames and re-encodes the pixels without metadata. It keeps PNG unless
it would exceed 1 MiB, then uses high-quality JPEG. Artwork fits within 1280×720 without
enlargement. A release can have a cover and up to eight screenshots, totaling at most 6 MiB.
Omit the artwork for text-only notes.

## Generate and preview

Use Python 3.11 or newer. Artwork encoding and validation use Pillow. Text-only notes require
only the standard library. The images folder holds the `.img.xz` files, their `.sha256` sidecars,
and `packages.txt` or the versioned manifest. The generator reads the sidecars for the tables.
The private publication script verifies the full image hashes.

From the release checkout on the maintainer's PC:

```powershell
python -m pip install Pillow
python tools/release-notes/release_notes.py generate --release 0.6.4 --images ../release/v0.6.4 --notes ../release/v0.6.4/notes.toml work/release-notes/v0.6.4
python tools/release-notes/release_notes.py preview --release 0.6.4 work/release-notes/v0.6.4
```

Omit `--notes` when there is no supplemental input. Open `update-preview.html` and the GitHub
Markdown files in the output folder. The HTML preview is a stand-in while the Update reader is
being merged. It shows the cover, sections, rich text, link hosts, lists and collapsed toggles.
With the reader available, use `HANDTOP_UPDATE_FAKE` and `HANDTOP_NOTES_DIR` to point a fake
offer at the generated folder. The offer's release must match the document.

Update shows the signed summary right away. On the offer, the matching details and cover appear
when available. Update also uses the installed release's notes after installation and on the
main page. If the details cannot load, the app keeps the signed summary. Notes are display-only.
Update uses its own metadata for package selection, downloads, approval and installation.

## Publish and read back

After Stable is live, use `handtop-vX.Y.Z-release-notes.md` and
`handtop-vX.Y.Z-test-required-notes.md` as the private release script's notes files.
The existing script publishes the regular images, sidecars and package manifest. Once the
supported GitHub release is public, call:

```powershell
python tools/release-notes/release_notes.py publish --release 0.6.4 work/release-notes/v0.6.4
if ($LASTEXITCODE -ne 0) { Write-Warning "Release notes upload or read-back failed. Fix the notes error and rerun." }
```

The command screens the staged JSON and the generated Markdown for private details. It checks
that the exact tag is already publicly released on `github.com/Handtop/handtop`, then compares
the existing notes assets using their SHA-256 digests or downloaded bytes. It uploads changed
images first and a changed `handtop-notes.json` last.

An unchanged rerun leaves all assets untouched. A changed rerun can briefly interrupt the notes
while GitHub replaces files. Update keeps the signed summary or drops an unavailable image.
Run one publisher at a time for a given release.

The command reads back every notes asset from its public release URL and checks the bytes and
the schema. It requests cache revalidation and reports a failure if the downloads cannot be
verified within the deadline. A pass prints the release and the count of verified files.

Notes assets belong to the supported release. A failure never blocks APT or publication of the
disk image assets. Check a local or downloaded notes set with:

```powershell
python tools/release-notes/release_notes.py validate --release 0.6.4 work/release-notes/v0.6.4
```
