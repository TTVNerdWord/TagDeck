# TagDeck

[Website](https://ttvnerdword.github.io/TagDeck/) · [Download v1.0.0](https://github.com/TTVNerdWord/TagDeck/releases/tag/v1.0.0) · [Tracker compatibility](docs/TRACKERS.md) · [Issues](https://github.com/TTVNerdWord/TagDeck/issues) · [Contributing](CONTRIBUTING.md)

TagDeck is a small self-contained Windows desktop app for turning public Google Sheets trackers (or local CSV exports) into clean tags on local unreleased audio. It previews every match and tag change first; files are only written after you confirm. It can also convert a folder to MP3 or M4A in one click.

![TagDeck preview](docs/screenshots/preview-light.png)

[Dark theme preview](docs/screenshots/preview-dark.png)

TagDeck 1.0 is built and tested for **nine specific community tracker layouts**, not every possible sheet. If yours fails, it may use columns or tabs TagDeck has not been taught yet — see [Tracker compatibility](docs/TRACKERS.md), then [share the public tracker](https://github.com/TTVNerdWord/TagDeck/issues/new?template=tracker_support.yml) or open a pull request. Feedback is how the supported set and the configurable rules grow.

## Run it

### Install for normal use — no Python needed

Download [TagDeck-Setup-1.0.0.exe](https://github.com/TTVNerdWord/TagDeck/releases/download/v1.0.0/TagDeck-Setup-1.0.0.exe). It installs per-user to `%LOCALAPPDATA%\Programs\TagDeck`, creates a **TagDeck** shortcut on the desktop and in the Start menu, and includes its own Python runtime and FFmpeg. Nothing else needs to be installed.

The setup is unsigned, so Windows may show a SmartScreen warning. Choose **More info → Run anyway** only if you trust the build. [TagDeck-Windows-x64.zip](https://github.com/TTVNerdWord/TagDeck/releases/download/v1.0.0/TagDeck-Windows-x64.zip) is the same self-contained app as a portable folder; run `TagDeck.exe` inside it. The source and build scripts are in this repository; generated installers and ZIPs are attached to GitHub Releases rather than committed.

### Run from source

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe run.py
```

For development, source runs use `imageio-ffmpeg` for conversion. After the environment exists, `run_tagdeck.cmd` starts the app without leaving a console window open. Source mode requires Python 3.10+ (3.12 recommended) and installs the Python packages only.

To try the bundled synthetic demo:

```powershell
demo\run_demo.cmd
```

The demo opens with its own config, covers, silent audio files, and isolated state in `demo\.appdata`. It uses the public Ken Carson Sheet. Rebuild it at any time with `python tools\build_demo.py` (requires `ffmpeg` and `pillow`). Nothing from the tracker's actual audio is included.

## What it does

- Scans a folder recursively for MP3, FLAC, M4A/MP4, OGG, Opus, WAV, and AIFF.
- Reads public Google Sheet links and local CSV/TSV files. No Google API key or sign-in is needed.
- For a plain Google Sheet link, loads the first tab plus the named tabs in `[tracker].tab_names` (starter config: **Unreleased** and **Released**). Set `tab_names = ["*"]` to try every tab Google lists and keep the tabs whose headers match. A link that already selects a `gid`/`sheet` tab loads just that tab.
- Tab names are matched without emoji or spacing, so `💿 Unreleased`, `📻Released`, and `Unreleased` all load correctly. Sheets that publish an **Art** tab expose its cover links to the **From tracker** button in Settings → Era covers.
- Supports several sheets at once for mixed-artist folders. Put one tracker per line, optionally as `Artist Name | sheet link`. The ArtistGrid button adds labelled Google Sheet links for you.
- A labelled tracker uses its label as that sheet's artist when the rows have no Artist column, so `OsamaSon | ...` tags its rows as OsamaSon instead of the global default artist. Labels like `Lil Uzi Vert [Alt #2]` use `Lil Uzi Vert` as the artist.
- Only usable portions are previewed: `OG File`, `Full`, `Cut`, and `Tagged` by default. Snippets, partials, stems, unreleased-status guesses, and other incomplete entries are hidden. Rows whose Type is `Demo` are also kept. Change `visible_portions` / `visible_types` in config.toml to adjust this.
- If one tracker cannot be loaded or its headers do not match `config.toml`, TagDeck skips that tracker and still previews the rest. The warning banner names the skipped tracker and explains why; remove that line or add a working tracker, then preview again. If only one tracker is configured, its error is shown directly because there is nothing else to preview.
- Matches in reliability order:
  1. Original filename from an OG Filename column or extractor (case, extension, and dash spacing ignored).
  2. Cleaned primary title, cleaned alternate titles, then a title or alternate title at the end of a filename that also has artist/producer words. Unbracketed `prod …` / `prod. …` credits in local filenames are ignored for this comparison (for example, `lil o - gang lame prod swishrr.mp3` matches `Gang Lame`, and `pbc uzi jotc.mp3` matches the Carti aliases `JOTC` / `Jump Out The Coupe`).
  3. Fuzzy title above the configured threshold.
  4. Track length within the configured tolerance (default ±3 seconds).
- Shows **Needs review** instead of guessing when several rows fit equally. Unresolved files stay unchecked and are skipped.
- Lets you search all loaded tracker rows for an unmatched file and assign the right one. You can also pick an alternate title shown by the tracker for the Title tag.
- Embeds covers assigned to an era. With multiple named sheets, cover keys include the artist (for example `Playboi Carti — Whole Lotta Red`) so repeated era names do not collide.
- Writes through mutagen with one canonical writer: ID3 (MP3/WAV/AIFF), Vorbis comments (FLAC/OGG/Opus), and MP4 atoms (M4A/MP4). Audio is not re-encoded and unrelated tags are preserved.
- **Convert all** writes every scanned file to `TagDeck Converted\MP3` (320 kbps) or `TagDeck Converted\M4A` (AAC 256 kbps). It strips shared wrapper folders so the output stays as shallow as possible, while keeping subfolders that separate tracks. Files already in the chosen format are copied without re-encoding. Existing standard tags and embedded cover art are carried over.
- After conversion, a prompt offers to permanently delete the **successfully converted originals**. It never offers failed files, and a second confirmation lists exactly what will be removed. Choosing **Keep originals** leaves everything untouched.
- **Edit tags & cover for this file** opens per-file overrides from the inspector. Custom tag values and a custom cover apply only to that audio file and are included in the normal preview/write flow.
- **Zip & send** creates one archive of the files in the current preview and lists online Taildrop-capable devices from the local Tailscale client. Sending queues the zip to the device you pick.
- Saves a JSON report for every write in `<data dir>\reports\`.

## Which trackers is it built for?

The 1.0 release was loaded and previewed against these nine public community sheets:

| Tracker | Core read & preview | **From tracker** cover | Known limit |
| --- | --- | --- | --- |
| Ken Carson | Tested | Works | Some eras have no matching Art row. |
| OsamaSon | Tested | Partial | Embedded Art images past roughly the first 100 public HTML rows are inaccessible; CSV has no URL for those. |
| Kanye West | Tested | Works | Released has a different layout; some eras have no Art row. |
| Destroy Lonely | Tested | No Art tab | Use **Choose…** or a per-file cover. |
| Nettspend | Tested | Works | Some eras have no matching Art row. |
| Yeat | Tested | Works | Session-name wording and version variants are matched; some eras have no Art row. |
| Che | Tested | Works | Starter config handles the stray leading letter on its era header. |
| Playboi Carti | Tested | Works | Shipped skip rules remove Released-tab statistics rows. |
| Lil Uzi Vert [Alt #2] | Tested | No Art tab | Use **Choose…** or a per-file cover. |

“Tested” means the sheet loaded, its columns mapped, and a preview was built; it does not mean every era has art or every file matches. [docs/TRACKERS.md](docs/TRACKERS.md) has the public sheet links and full notes. A different tracker, or a layout change in one of these, may need a config mapping or a new configurable rule. Please [request tracker support](https://github.com/TTVNerdWord/TagDeck/issues/new?template=tracker_support.yml) with the public link and exact warning rather than assuming the app is universal.

## Convert all files

1. Build a preview for the folder.
2. Click **Convert all** in the bottom bar and choose **MP3** or **M4A**.
3. Wait for the result list. Copies are in `<music folder>\TagDeck Converted\MP3` or `\M4A`; a single wrapper folder such as `to tagatha\to tagatha` is flattened instead of repeated in the output. The original folder is unchanged.
4. In the result popup, choose **Keep originals** or **Delete N originals…**. If you choose delete, a second popup lists the files and warns that deletion cannot be undone. Only originals with verified, non-empty copies are removed; failed conversions are kept.

Generated `TagDeck Converted` folders are skipped by later scans. Originals are never overwritten. Running the same conversion again replaces the previous generated copy. Conversion reports and deletion reports are saved alongside tagging reports in `<data dir>\reports\`.

## Per-file overrides

Select a row and choose **Edit tags & cover for this file**. Leave fields at their automatic tracker values, or change any managed tag. You can also choose a custom image or return to the automatic era cover. Saving returns an updated preview; the overrides are written only when you confirm **Write tags** like any other change. Building a fresh preview resets per-file overrides.

## Zip and Taildrop

**Zip & send** in the bottom bar packs every file in the current preview into one `.zip` under `<data dir>\exports`, then shows devices that Tailscale reports as online and Taildrop-capable. Choose a device and press **Send zip** to queue it. Tailscale must be installed, connected, and signed in on this PC; keep Tailscale open with file sharing enabled on the receiving device. Nothing is sent until you press **Send zip**.

## Default tagging layout

The default config is set so `ken lone 9.11 jus sayin.mp3` with the live tracker resolves to:

| Tag | Value |
| --- | --- |
| Title | `Jus Sayin' (feat. Destroy Lonely)` |
| Artist | `Ken Carson` |
| Album | `Unreleased` |
| Album artist | `Ken Carson` |
| Cover | The assigned cover for that era, when one is set |

The matching row was verified against the tracker's OG filename and tag layout. TagDeck does not add another editor's private comment or touch tags outside the configured rules.

## Settings

Open **Settings** in the app for the common knobs; they are saved back to `config.toml` without removing your comments or mappings.

- **Album label**: **Tracker era** (`{era}`, the era exactly as the matched tracker row shows it), `{era} Sessions`, `Unreleased`, or `{year}`. A custom `[tag_rules].album` template remains editable in the file.
- **Featured artists**:
  - **In the title** → `Song (feat. Guest One & Guest Two)` (configurable prefix/separators).
  - **In artist tag** → `Main Artist, Guest One, Guest Two` (comma-separated names).
  - **Tracker wording** → keeps the tracker's own `(feat. …)` or `(with …)` text, falling back to the title format.
- **Version tags in Title**: off by default. Versions still distinguish rows during matching, but are omitted from the Title tag unless this is on.
- **Era covers**: assign JPG/PNG images per era. Multiple artist sheets get artist-scoped keys automatically.
- **Tracker era in the song list**: the **Era** column beside each matched song shows the era read from its tracker row, separate from the value that will be written to the Album tag.
- **From tracker** on an era-cover row downloads the best matching cover from that sheet's Art tab (front/album cover, preferring used artwork). It reads embedded spreadsheet images as well as image and webpage links, and tolerates punctuation, accents, version suffixes, and session-name wording in era names. Review it, then **Save & rebuild preview** to apply it. Destroy Lonely and Lil Uzi Vert have no Art tab; for those use **Choose…**.
- Eras used by songs in the current preview are pinned under **In this preview** at the top of Settings → Era covers; the rest stay under **Other eras**.
- TagDeck creates app-managed `Music` and `Covers` folders in its data folder. New installs use the `Music` folder until you choose another one. **From tracker** downloads go to `Covers`; the top **App folder** button opens `Music`, and Settings shows the cover folder.
- If a saved cover file was moved or deleted, the preview skips it with a warning and keeps working. Reassign that era's cover in Settings.
- **Length tolerance** and **fuzzy title minimum**.
- **Clear mapped tags when the tracker cell is blank**: off by default so sparse sheets leave existing tags alone; on clears those fields.
- **Light/dark appearance** is the small icon next to Settings in the title bar and is remembered.

## Configuration

Everything artist-specific lives in `config.toml`. The default file is commented and set up for the test Ken Carson tracker.

### Trackers

```toml
[app]
source = "https://docs.google.com/spreadsheets/d/SHEET_ID/htmlview"

[tracker]
header_row = 1
delimiter = "auto"
default_artist = "Ken Carson"
tab_names = ["Unreleased", "Released"]
visible_portions = ["OG File", "Full", "Cut", "Tagged"]
visible_types = ["Demo"]
skip_rows = [
  { column = ["Era*", "f Era*", "Rel. Era*", "Rec. Era*"], pattern = '^\s*\d+\s+OG File\(s\)' },
  { column = ["Era*", "f Era*", "Rel. Era*", "Rec. Era*"], pattern = '^\s*\d+\s+Full\b' },
  { column = ["Era*", "f Era*", "Rel. Era*", "Rec. Era*"], pattern = '^\s*\d+\s+Album Track\(s\)' },
  { column = ["Era*", "f Era*", "Rel. Era*", "Rec. Era*"], pattern = '(?s)Album Track(?:\(s\))?.*\bTotal (?:Released|Unreleased)' },
]
```

- `source` is only the initial value. The **Trackers** field holds the active list; one sheet/CSV per line.
- `Artist Name | <link>` gives a sheet a label. Labels supply the default artist for that sheet when rows have no Artist column, scope covers by artist, and prefer the named artist's tracker when a local filename starts with that artist.
- `visible_portions` keeps rows with those Portion/Availability values; `visible_types` also keeps matching Type values (Demo by default). The filter runs only on tabs that actually have the mapped portion column. Set `visible_portions = []` to disable it; edit `visible_types = []` to hide demos.
- `skip_rows` removes shifted section-banner rows. The first two rules skip statistics such as `18 Full 0 Tagged ...`; the other two skip released-tab stat rows such as `21 Single\n0 Album Track\n... Total Released`, including multiline cells.
- `tab_names` applies to plain Google Sheet links. Extra tabs that do not exist are ignored; a tab that does not match the configured columns is also skipped. Edit the list for different tab names, or use `["*"]` to try every tab Google lists and keep only the ones that match.
- `[artistgrid].directory_url` is the CSV directory used by the ArtistGrid picker. Change it if the community directory moves.

Artist names, tracker names, and era names are not runtime branches in `tagdeck/`. Trackers differ through configuration: column aliases/wildcards/regex extractors, tab discovery, skip rules, filters, and templates. The starter defaults and skip heuristics still reflect the nine sheets this release was built for; see [docs/TRACKERS.md](docs/TRACKERS.md) for what to change and what is not yet general.

### Columns and title parsing

`[columns]` maps canonical fields to header names, lists of aliases, or wildcard patterns. Direct headers win over regex extractors. The test tracker puts OG filenames inside Notes, so the default config extracts them with:

```toml
original_filename = [
  { column = ["Notes*", "*Notes*"], pattern = '(?im)^\s*OG Filenames?\s*:\s*(.+?)\s*$' },
  "OG Filename",
  "Original Filename",
]
```

A real `OG Filename` column works too, without a regex.

Some community sheets put Discord/banner text before the word Notes in the header, so the second wildcard matches the Notes column anywhere in the header. Portion and Type columns are also mapped by wildcard:

```toml
portion = ["Portion*", "Available Length*", "Availability*", "Availablitity*"]
type = ["Type*", "Type", "Category"]
```

A header that starts with `Available Length` (Kanye West, Yeat), `Availability` (Nettspend), `Portion` (OsamaSon), or the tracker's `Availablitity` typo (Destroy Lonely) resolves automatically. Kanye West's Released tab has a different layout without a portion column, so no portion filter is applied to that tab.

The Che tracker has a stray leading `f` on its era header (`f Era ...`), so both `era` and `skip_rows` accept `Era*` and `f Era*`. All of these trackers are handled by the default config: Ken Carson, OsamaSon, Kanye West, Destroy Lonely, Nettspend, Yeat, Che, Playboi Carti, and Lil Uzi Vert [Alt #2].

Destroy Lonely and Yeat leave the Era column blank for most sections and put the era/project name in a section-heading row in the Name column. TagDeck now carries that heading down as the era for the following tracks (`2017-2018`, `NO STYLIST [V1]`, `If Looks Could Kill`, Yeat's `Alivë Sessions`, etc.). Stats rows such as `44 Album Track(s) 8 Single(s) ...` are skipped instead of becoming fake eras.

`[parsing]` handles messy Name cells:

- `first_line_only`, `artist_prefix`, `features_in_title`, `strip_title_symbols`
- `versions_in_title` (also a Settings toggle)

Alternate titles come from later lines of the Name cell, for example `(Hercules, whoa)` or `(Fuck With Me)`. They are excluded from credit lines such as `(prod. …)`, `(feat. …)`, and `(with …)`.

### Templates

```toml
[features]
placement = "title"          # title | artist | tracker
prefix = "feat. "
separator = ", "
last_separator = " & "
title_suffix = " ({features})"
artist_suffix = ", {names}"  # e.g. Ken Carson, Guest One, Guest Two

[tag_rules]
title = "{title}{title_features}"
artist = "{artist}{artist_features}"
album = "Unreleased"
album_artist = "{artist}"
```

Placeholders in `[tag_rules]`: `{title}`, `{artist}`, `{features}`, `{title_features}`, `{artist_features}`, `{era}`, `{album}`, `{genre}`, `{year}`, `{original_filename}`, `{length}`, `{track_number}`, `{track_total}`, `{disc_number}`, `{disc_total}`, `{comment}`, `{composer}`.

`{features}` is the formatted feature text including its prefix (`feat. …`); `{names}` in `artist_suffix` is the comma-separated feature names without the prefix.

Remove a `[tag_rules]` line to leave that standard tag completely alone. Add or edit optional mappings and templates for any artist's sheet.

### Covers

`[covers]` maps an era key to a JPG or PNG path. Relative paths resolve from `config.toml`'s folder.

```toml
[covers]
"Ken Carson — Before Boy Barbie" = "covers/before-boy-barbie.jpg"
"Before Boy Barbie" = "covers/before-boy-barbie.jpg"  # legacy bare era also works
```

When several artists have the same era name, use the scoped `Artist — Era` key. A bare-era entry is used as a fallback when no scoped one exists.

## ArtistGrid helper

ArtistGrid is used only as a directory for finding Google Sheet trackers. Click **ArtistGrid**, search artists, and press **Add**; TagDeck inserts a line like:

```text
Playboi Carti | https://docs.google.com/spreadsheets/d/SHEET_ID/htmlview
```

External trackers in the directory that are not Google Sheets are listed with **No Sheet** and disabled. ArtistGrid's own tracker API is not used; the Sheets remain the source of truth. The directory CSV is cached for 24 hours in the app data folder.

## Safety and file handling

- A preview is read-only. Clicking **Write tags** opens a confirmation with the exact file and change counts.
- Before writing, TagDeck checks that each file's size and modification time still match the preview. If the file changed, it is not written and the result explains why.
- Only configured rules and assigned covers are touched. Blank rendered fields are left alone unless **Clear mapped tags** is on.
- Each write produces a JSON report with tracker row, old/new values, success, and errors. Reports live under the user data folder, never beside your audio.
- Conversion copies all standard tags plus embedded cover art; exotic container-specific extras (for example lyrics or custom BPM frames) may not survive conversion. Choose **Keep originals** until you have checked important files.
- Deleting originals after conversion is permanent and has no undo. TagDeck only offers deletion for that conversion run after the output exists and is non-empty.
- The built-in undo for tag writes is the preview + report, not an automatic copy of audio. Keep backups of irreplaceable files.

Default data folder on Windows: `%LOCALAPPDATA%\TagDeck`. For the demo it is `demo\.appdata`. Set `TAGDECK_DATA_DIR` to isolate state, reports, and cache; pass `--config path\to\config.toml` to use another config file.

## Share a tracker, feature, or fix

TagDeck 1.0 covers what its maker could think of and test. It becomes more flexible when people describe the trackers, tag layouts, and workflows they are actually using:

- **Have another tracker?** [Request tracker support](https://github.com/TTVNerdWord/TagDeck/issues/new?template=tracker_support.yml) with its public link, tab names, and the exact warning. If a sheet used to load and now fails, that is a tracker bug too.
- **Need a rule TagDeck does not have?** [Suggest a feature](https://github.com/TTVNerdWord/TagDeck/issues/new?template=feature_request.yml) with a header-row or desired-tag example.
- **Found a bug?** [Report it](https://github.com/TTVNerdWord/TagDeck/issues/new?template=bug_report.yml) with the version, steps, and non-sensitive warning text.
- **Want to make the change?** Pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md); docs, test CSVs, config mappings, and UI fixes all help.

Please share public tracker information only: never upload audio, private spreadsheet cells, tokens, or personal paths in an issue or pull request.

## Tests

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest
```

The suite has 106 offline tests covering config edits, extra tag fields, album modes including exact tracker era, CSV/Google link normalization, wildcard tab discovery, title aliases, multi-sheet artist scoping, label-based artist fallback, portion/type filtering, Notes-header extraction, local filename credits and embedded alternate titles, Che-style headers, emoji tab names, tab merging, skipped bad trackers, artwork table parsing and era matching, missing cover files, configurable directory URL, default app folders, previews, per-file tag and cover overrides, manual rematches, title variants, zip packaging, Taildrop targets and send arguments, tag/cover round trips for all supported formats, flattened MP3/M4A conversion paths, originals deletion safety, reports, project-link allowlisting, and errors. Live checks were run against the public Ken Carson, OsamaSon, Kanye West, Destroy Lonely, Nettspend, Yeat, Che, Playboi Carti, and Lil Uzi Vert sheets. The packaged `TagDeck.exe` was also exercised end to end for preview, MP3/M4A conversion, verified deletion, and preview refresh.

## Build the Windows packages

Install Inno Setup 6, then from the project root:

```powershell
.\tools\build_windows.ps1
```

The script installs/uses the dev environment, copies the FFmpeg binary from `imageio-ffmpeg` into `assets\bin\ffmpeg.exe`, runs the tests, builds a one-folder PyInstaller app to `dist\TagDeck`, zips it, and compiles `packaging\TagDeck.iss` with Inno Setup. Outputs:

- `packages\TagDeck-Setup-1.0.0.exe` — per-user installer, desktop/Start-menu shortcuts
- `packages\TagDeck-Windows-x64.zip` — portable self-contained folder

The installer defaults the desktop-icon task to checked. Silent install: `TagDeck-Setup-1.0.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS=desktopicon`.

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
