from __future__ import annotations

from tagdeck.artwork import _cover_candidates, _cover_filename, _era_match_rank, _parse_art_table


ART_HTML = """
<table class="waffle no-grid grid-minimized">
  <thead><tr><th></th><th>A</th><th>B</th><th>C</th><th>D</th><th>E</th><th>F</th><th>G</th></tr></thead>
  <tbody>
    <tr><th>1</th><td>Era</td><td>Name</td><td>Notes</td><td>Image</td><td>Type</td><td>Used?</td><td>Link</td></tr>
    <tr><th>2</th><td>X</td><td>Poster</td><td></td><td><img src="https://docs.google.com/sheets-images-rt/POSTER=w300-h300"/></td><td>Poster</td><td>Used</td><td></td></tr>
    <tr><th>3</th><td>X</td><td>Cover</td><td></td><td><img src="https://docs.google.com/sheets-images-rt/COVER=w349-h350"/></td><td>Album Cover</td><td>Yes</td><td>Download</td></tr>
    <tr><th>4</th><td>early life crisis. [V2]</td><td>Song</td><td></td><td><img src="https://docs.google.com/sheets-images-rt/EARLY=w349-h350"/></td><td>Single Art</td><td>Used</td><td></td></tr>
    <tr><th>5</th><td>BULLY</td><td>Album</td><td></td><td></td><td>Album Cover</td><td>Used</td><td>https://example.test/bully.jpg</td></tr>
  </tbody>
</table>
"""


def test_art_table_keeps_embedded_images_text_and_links():
    headers, rows = _parse_art_table(ART_HTML)
    assert headers == ["Era", "Name", "Notes", "Image", "Type", "Used?", "Link"]
    assert len(rows) == 4
    assert rows[0][0]["text"] == "X"
    assert rows[0][3]["images"] == ["https://docs.google.com/sheets-images-rt/POSTER=w300-h300"]
    assert rows[3][6]["text"] == "https://example.test/bully.jpg"


def test_cover_candidates_prefer_used_album_art_and_normalise_era_spellings():
    headers, rows = _parse_art_table(ART_HTML)
    x_urls = _cover_candidates(headers, rows, "X")
    assert x_urls[0] == "https://docs.google.com/sheets-images-rt/COVER=s0"
    assert "POSTER" not in x_urls[0]
    assert _cover_candidates(headers, rows, "early life crisis [V2]") == [
        "https://docs.google.com/sheets-images-rt/EARLY=s0"
    ]
    assert _cover_candidates(headers, rows, "BULLY [V1]") == ["https://example.test/bully.jpg"]
    assert _era_match_rank("Before Boy Barbie", "before boy barbie") == 3
    assert _era_match_rank("Turbo Grafx 16", "TurboGrafx16") == 2


def test_downloaded_cover_is_named_after_the_era():
    assert _cover_filename("Before Boy Barbie", ".jpg") == "Before Boy Barbie.jpg"
    assert _cover_filename("LOVE LASTS FOREVER [V2]", ".png") == "LOVE LASTS FOREVER [V2].png"
    assert _cover_filename("4L: [V1]?", ".jpg") == "4L [V1].jpg"
    assert _cover_filename("CON", ".png") == "_CON.png"
    assert _cover_filename(" .. ", ".jpg") == "Cover.jpg"
