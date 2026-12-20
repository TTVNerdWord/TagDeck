# Contributing to TagDeck

TagDeck is shaped by the trackers and workflows people bring to it. Bug reports, tracker layout requests, feature ideas, documentation fixes, and pull requests are welcome. You do not need to be a Python expert to help: a clear report with a public sheet and the exact error can add a new tracker layout.

## Share a tracker or an idea

- [Request tracker support](https://github.com/TTVNerdWord/TagDeck/issues/new?template=tracker_support.yml) if TagDeck cannot read your sheet. Include the public link, tab names, and any header row that differs. Do not send audio or private sheet data.
- [Report a bug](https://github.com/TTVNerdWord/TagDeck/issues/new?template=bug_report.yml). Include the TagDeck version, Windows version, steps to reproduce, and the warning text or a screenshot of the non-sensitive part of the window.
- [Suggest a feature](https://github.com/TTVNerdWord/TagDeck/issues/new?template=feature_request.yml) if your tagging layout needs another tag, matching rule, or workflow. Explain the desired result and a small example.
- Open a pull request for a fix, documentation update, test, or new configurable behavior.

Please do not post copyrighted audio, personal paths, account details, or private tracker cells. Public links and header text are enough for most tracker reports.

## Development setup

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe run.py
.venv\Scripts\python.exe -m pytest -o addopts='' -q
node --check tagdeck\ui\app.js
```

Python 3.10+ is supported for source runs; Windows 11 with Python 3.12 is the release build environment.

## Pull request checklist

- Keep tracker and artist behavior in `config.toml`, not in artist-name branches in `tagdeck/`. Add a configurable alias, mapping, filter, template placeholder, or rule when possible.
- Include tests for behavior changes. Existing tests are offline; live Sheet checks are useful but not required for CI.
- Run the tests and the JavaScript syntax check above.
- Keep the change focused and explain what a user will see differently. For a new tracker layout, include which public sheet and tab you checked and any remaining gap.
- Do not commit `.venv/`, `build/`, `dist/`, `packages/`, generated caches, personal paths, private notes, secrets, or audio.

## Where things live

- `tagdeck/config.py`: TOML schema, defaults, validation, and settings updates.
- `tagdeck/tracker.py`: Sheet/CSV loading, tab discovery, column resolution, title/era parsing.
- `tagdeck/matching.py`: filename/title/duration matching.
- `tagdeck/service.py`: previews, per-file overrides, writes, reports, conversion, sending.
- `tagdeck/artwork.py`: Art-tab reading and era cover matching.
- `tagdeck/ui/`: HTML, CSS, and the pywebview JavaScript bridge client.
- `config.toml`: the starter tracker layout and commented knobs.
- `tests/`: offline regression coverage.
- `docs/`: compatibility notes, screenshots, and the static website published by GitHub Pages.

## Adding or changing a tracker layout

1. Start with the public Google Sheet link. Prefer column aliases/wildcards in `[columns]` and the existing parsing/template options.
2. Use `tab_names = ["*"]` to test all discoverable tabs whose headers match, or a specific `gid=`/`sheet=` link for one tab.
3. Add narrow `skip_rows` rules only for non-track banner/statistics rows in mapped columns. Avoid broad regexes that could hide real songs.
4. Add an offline test with a small representative CSV, and note the live sheet in `docs/TRACKERS.md` only after checking it.
5. If a genuinely new field or rule is needed, make it configurable rather than special-casing an artist. Update the schema, docs, and tests together.

## Website

The website is plain HTML/CSS in `docs/` and is published from the `main` branch's `/docs` folder by GitHub Pages. Update `docs/index.html` and `docs/site.css` when a release adds user-visible features or tracker coverage. Shared layout, type, navigation, buttons, and footer structure live in `docs/theme.css`, which is kept identical to the workspace layout template. TagDeck's palette and product components live in `docs/site.css`, loaded after the theme. Keep downloads linked to GitHub Releases rather than committing built packages.

By contributing, you agree that your contributions are licensed under the project's MIT License.
