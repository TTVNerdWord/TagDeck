# TagDeck

TagDeck is a self-contained Windows desktop app that turns public Google Sheets trackers or local CSV exports into tags on local audio. It previews every match and tag change before writing, and can convert a folder to MP3 or M4A.

**Website:** <https://ttvnerdword.github.io/TagDeck/>  
**Download:** [TagDeck-Setup-1.0.0.exe](https://github.com/TTVNerdWord/TagDeck/releases/download/v1.0.0/TagDeck-Setup-1.0.0.exe)  
**Releases:** <https://github.com/TTVNerdWord/TagDeck/releases>  
**Tracker compatibility:** [docs/TRACKERS.md](docs/TRACKERS.md)

![TagDeck preview in the light theme](docs/screenshots/preview-light.png)

[Dark theme preview](docs/screenshots/preview-dark.png)

TagDeck 1.0 is built and tested for **nine specific community tracker layouts**, not every possible sheet. If yours fails, it may use columns or tabs TagDeck has not been taught yet. See [Tracker compatibility](docs/TRACKERS.md), then [share the public tracker](https://github.com/TTVNerdWord/TagDeck/issues/new?template=tracker_support.yml).

## Install

1. Download and run [TagDeck-Setup-1.0.0.exe](https://github.com/TTVNerdWord/TagDeck/releases/download/v1.0.0/TagDeck-Setup-1.0.0.exe). It installs per-user to `%LOCALAPPDATA%\Programs\TagDeck`, adds a **TagDeck** shortcut to the desktop and Start menu, and includes its own Python runtime and FFmpeg. No other install is needed.
2. The installer is unsigned, so Windows may show a SmartScreen warning. Choose **More info → Run anyway** only if you trust the build.
3. Prefer a portable copy? [TagDeck-Windows-x64.zip](https://github.com/TTVNerdWord/TagDeck/releases/download/v1.0.0/TagDeck-Windows-x64.zip) is the same app as a folder; run `TagDeck.exe` inside it.

## Use

1. Choose a music folder and add a public Google Sheets link or a local CSV/TSV export under **Trackers**.
2. Click **Preview**. Review the matched rows, tag values, covers, and planned changes. Unresolved files stay unchecked and nothing is written yet.
3. Optionally choose era covers, edit a single file's tags or cover, or search for a different tracker row.
4. Click **Write tags** and confirm the exact file and change counts.
5. Use **Convert all** for MP3 or M4A copies, or **Zip & send** to package the current preview and send it with Taildrop.

The demo opens with its own config, covers, silent audio, and isolated state:

```powershell
demo\run_demo.cmd
```

## Features

- Scans a folder recursively for MP3, FLAC, M4A/MP4, OGG, Opus, WAV, and AIFF.
- Reads public Google Sheets without an API key or sign-in. A plain sheet link loads the first tab plus `[tracker].tab_names`; `["*"]` tries every discoverable tab and keeps the tabs whose headers match. Tab names are matched without emoji or spacing.
- Supports several sheets at once, optionally labelled as `Artist Name | sheet link`. Labels supply the default artist when rows have no Artist column and scope era covers by artist.
- Matches in reliability order: original filename, cleaned title or alternate title, fuzzy title, then track length. Ambiguous rows show **Needs review** instead of guessing.
- Assigns era covers from an **Art** tab's public image links or a chosen file. **Edit tags & cover for this file** adds preview-only overrides for one file.
- **Convert all** writes copies to `TagDeck Converted\MP3` (320 kbps) or `TagDeck Converted\M4A` (AAC 256 kbps). Files are offered for deletion only after a verified, non-empty copy exists; choosing **Keep originals** leaves everything untouched.
- **Zip & send** creates one archive of the files in the current preview and lists online Taildrop-capable devices from the local Tailscale client.
- Saves a JSON report for every write, conversion, and deletion under `<data dir>\reports\`.

## Supported trackers

| Tracker | Load & preview | From tracker cover | Known limit |
| --- | --- | --- | --- |
| Ken Carson | Tested | Works | Some eras have no matching Art row. |
| OsamaSon | Tested | Partial | Embedded Art images past roughly the first 100 public HTML rows are inaccessible. |
| Kanye West | Tested | Works | Released uses a different layout; some eras have no Art row. |
| Destroy Lonely | Tested | No Art tab | Use **Choose…** or a per-file cover. |
| Nettspend | Tested | Works | Some eras have no matching Art row. |
| Yeat | Tested | Works | Session-name and version variants are matched. |
| Che | Tested | Works | The starter config handles a stray leading letter on its era header. |
| Playboi Carti | Tested | Works | Shipped skip rules remove Released-tab statistics rows. |
| Lil Uzi Vert [Alt #2] | Tested | No Art tab | Use **Choose…** or a per-file cover. |

“Tested” means the sheet loaded, its columns mapped, and a preview was built. It does not mean every era has art or every file matches. The public sheet links and full notes are in [docs/TRACKERS.md](docs/TRACKERS.md).

## Configuration

Everything artist- or tracker-specific lives in `config.toml`; the starter file is commented and set up for the Ken Carson tracker. Open **Settings** in the app to change the common options without rewriting the rest of the file: album label, featured-artist placement, version tags, era covers, length tolerance, fuzzy threshold, clearing blank fields, and light/dark appearance.

```toml
[tag_rules]
album = "{era}"

[tracker]
tab_names = ["*"]

[artistgrid]
directory_url = "https://your-mirror.example/artists.csv"
```

- `[columns]` maps canonical fields to header names, aliases, wildcards, or regex extractors.
- `[tracker]` controls tab discovery, portion/type filters, and skip rules for banner or statistics rows.
- `[parsing]`, `[features]`, and `[tag_rules]` control title cleanup, credits, and written tags. Remove a `[tag_rules]` line to leave that tag untouched.
- `[covers]` maps an era key to a JPG or PNG. Use `Artist — Era` when artists share era names.
- `[artistgrid].directory_url` changes the community directory CSV used by the picker. The Sheets remain the source of truth.

See [docs/TRACKERS.md](docs/TRACKERS.md) for what is configurable, the tested layouts, and what to include in a tracker report.

## Safety and file handling

- A preview is read-only. **Write tags** asks for confirmation with the exact file and change counts.
- Before writing, TagDeck checks each file's size and modification time against the preview. Files that changed are skipped with an explanation.
- Only configured tag rules and assigned covers are touched. Blank rendered fields are left alone unless **Clear mapped tags** is enabled.
- Tag writes keep the preview and JSON report as their undo trail rather than making an automatic copy of the audio. Keep backups of irreplaceable files.
- Conversion copies standard tags and embedded cover art. Exotic container-specific extras may not survive conversion; check important files before deleting originals. Deletion is permanent.

The default data folder on Windows is `%LOCALAPPDATA%\TagDeck`. Set `TAGDECK_DATA_DIR` to isolate state, reports, and cache, or pass `--config path\to\config.toml` to use another config file.

## Development

Source runs require Python 3.10+ (3.12 recommended).

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe run.py
```

`run_tagdeck.cmd` starts the app without leaving a console window open. Rebuild the synthetic demo with `python tools\build_demo.py`; it requires `ffmpeg` and `pillow`.

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest
node --check tagdeck\ui\app.js
```

The offline suite covers config edits, extra tag fields, album modes, CSV/Google link normalization, wildcard tab discovery, title aliases, multi-sheet scoping, filtering, Notes-header extraction, embedded alt titles, Che-style headers, emoji tab names, skipped bad trackers, artwork matching, previews, overrides, manual rematches, zip packaging, Taildrop targets, tag/cover round trips for all supported formats, conversion paths, original-deletion safety, reports, and errors.

To build the Windows packages, install Inno Setup 6 and run:

```powershell
.\tools\build_windows.ps1
```

The script creates `packages\TagDeck-Setup-1.0.0.exe` and `packages\TagDeck-Windows-x64.zip` after running the tests. Generated packages are local build output and are published on GitHub Releases, not committed.

## Project layout

```text
run.py / run_tagdeck.cmd    launch entry points
tagdeck/
  app.py, api.py            pywebview window and JS bridge
  config.py, formatting.py  TOML schema and tag templates
  tracker.py, sources.py    Sheets/CSV loading, tab merging, multi-sheet combine
  artistgrid.py             directory search only
  matching.py               filename/title/alias/duration matching
  audio.py, covers.py       mutagen read/write and cover validation
  conversion.py             bundled-FFmpeg MP3/M4A conversion
  service.py                previews, apply guards, reports, settings
  ui/                       HTML, CSS, JS
config.toml                 editable defaults
assets/                     icon
demo/                       synthetic demo with its own config
tests/                      offline test suite and fixtures
tools/                      icon/demo/build helpers
packaging/                  PyInstaller metadata and Inno Setup script
docs/                       screenshots, compatibility notes, static GitHub Pages site
packages/                   local build output only (ignored by Git; releases live on GitHub)
```

## Contributing

Tracker reports, feature ideas, bug reports, docs fixes, config mappings, tests, and code changes are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request. Share public tracker information only: never upload audio, private spreadsheet cells, tokens, or personal paths.

## License

MIT. See [LICENSE](LICENSE).
