# Tracker compatibility

TagDeck 1.0.0 is built for the nine community Google Sheets below. The layouts were loaded and previewed against the live sheets during development. It is **not a universal tracker parser**: a different sheet, or a changed header/tab in one of these sheets, can fail until its column mapping or settings are updated.

## Built and tested for

| Tracker | Sheet | Load and preview | **From tracker** cover | Known limit |
| --- | --- | --- | --- | --- |
| Ken Carson | [Sheet](https://docs.google.com/spreadsheets/d/1OARID98xCqRaBr8gyQCvI3aD4jKQDGgtedyRaiP_pyo/htmlview) | Tested | Works | Some eras have no matching Art row. |
| OsamaSon | [Sheet](https://docs.google.com/spreadsheets/d/1qbJpawdwnw7IUkZ4FfU3oOF17griNjL59X5z6YFiFlY/htmlview) | Tested | Partial | Public HTML exposes embedded Art images only in roughly the first 100 rows; CSV has no image URL for the rest. |
| Kanye West | [Sheet](https://docs.google.com/spreadsheets/d/12nGHPPh5dVTfLuBLVQYzC3QgPxKfvp-jgCoNccvEasM/htmlview) | Tested | Works | Some eras have no matching Art row; Released uses a different column layout. |
| Destroy Lonely | [Sheet](https://docs.google.com/spreadsheets/d/1J16EyxHqZD4m0VZ6g6SoY_1GC21TU7P2kk9FeteSKvE/htmlview) | Tested | Unavailable | The sheet has no Art tab. Use **Choose…** or a per-file cover override. |
| Nettspend | [Sheet](https://docs.google.com/spreadsheets/d/16eHcEAYyogbgJ855YNtGpT0zRywZIVvGU-wm3PD_B_c/htmlview) | Tested | Works | Some eras have no matching Art row. |
| Yeat | [Sheet](https://docs.google.com/spreadsheets/d/1FUzAZyTCgFTVxQ--qbCAS2bUk4dsAw6ASxwjURPHbyI/htmlview) | Tested | Works | Timeline subheadings such as “May Sessions” are excluded from eras; some eras have no matching Art row. |
| Che | [Sheet](https://docs.google.com/spreadsheets/d/12xUUfE7amSKb7S3dNc4AHbRdViOdRU_KwSkASOANqv0/htmlview) | Tested | Works | Some eras have no matching Art row. |
| Playboi Carti | [Sheet](https://docs.google.com/spreadsheets/d/1ivoRJskby8zykhH_szifY4a1HIQCTnVh6c2WfIfMbkM/htmlview) | Tested | Works | Released-tab statistics rows need the shipped `skip_rows` rules. |
| Lil Uzi Vert [Alt #2] | [Sheet](https://docs.google.com/spreadsheets/d/19jsHFFWjAvUGeGTWq6zFgtfJQBuHipmgZ0BoVhmo6pg/htmlview) | Tested | Unavailable | The sheet has no Art tab. Use **Choose…** or a per-file cover override. |

“Load and preview” means TagDeck read the sheet's tabs, mapped the expected columns, and built a preview. It does not promise that every era has cover art, that every local file has a match, or that a community editor will never change the layout.

## What is configurable

Tracker names, artist names, era names, column headers, tab names, and tag formats are data, not branching code. The runtime Python has no “if Ken Carson” or artist-specific exceptions. Artist- and tracker-specific handling lives in `config.toml` (and in tests documenting the sheets that were checked).

- `[columns]` maps canonical fields to one or more exact header names, wildcard header patterns, or regex extractors.
- `[tracker].tab_names` chooses the extra tabs for a plain Sheet link. Set it to `["*"]` to try every tab Google lists and keep the tabs whose headers match. A link with `gid=` or `sheet=` loads only that tab.
- `[tracker].skip_rows` removes section banners and statistics rows in the configured era columns.
- `[tracker].era_heading_ignore` takes regex patterns for subsection headings that are not eras. The default ignores recording-session timeline labels and `Beginning of …` subheadings, so tracks keep the last real era heading. Set it to `[]` to disable this.
- `[tracker].visible_portions`, `visible_types`, `[parsing]`, `[features]`, and `[tag_rules]` control filtering, title cleanup, credits, and tags.
- `[artistgrid].directory_url` changes the community directory CSV used by the picker.
- Settings changes `length_tolerance_seconds`, `fuzzy_title_threshold`, `clear_empty_fields`, feature placement, the typed Album template, version markers, and era covers without rewriting the rest of the file.

Some defaults still carry assumptions from the sheets this release was built for: the starter `config.toml` uses the Ken Carson sheet, and its default `visible_portions`, `skip_rows`, and tab names reflect those nine layouts. Change the defaults for your tracker. If you need a new layout, a mapping or a small configurable rule is preferred over adding artist-specific code.

## If a tracker fails

1. Confirm the Sheet is public (“Anyone with the link” as Viewer) and that TagDeck was given the link for the tab you expect.
2. Open the warning in TagDeck. It names the skipped tracker and the column mapping that did not match.
3. Adjust `config.toml` from **Settings → Open config file**, or add an explicit tab link/CSV.
4. If it still fails, [open a tracker support issue](https://github.com/TTVNerdWord/TagDeck/issues/new?template=tracker_support.yml) with the public link, the exact error, and the tab/header names. The project is small and cannot cover every community layout at launch; reports are how that set grows.

Never upload audio, private spreadsheet contents, tokens, or personal paths in an issue. Public tracker links and header text are enough to start.
