## What changed

Describe what a user sees differently and why.

## Related issue

Link the issue or tracker report, if any.

## Verification

- [ ] `.venv\Scripts\python.exe -m pytest -o addopts='' -q`
- [ ] `node --check tagdeck\ui\app.js`
- [ ] I checked any tracker or UI change against the described steps.

## Flexibility and privacy

- [ ] Tracker/artist behavior is in configuration where possible, without adding artist-specific branches to `tagdeck/`.
- [ ] Tests cover the changed behavior, including an offline tracker-row case when relevant.
- [ ] Docs or the website were updated if users will see a new feature, tracker, or limit.
- [ ] No audio, private spreadsheet cells, personal paths, secrets, generated builds, or local notes are included.

## Notes for reviewers

Screenshots, public tracker links, or remaining limits. Do not include private information here either.
