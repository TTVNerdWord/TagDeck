from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from tagdeck.artistgrid import parse_directory_csv, search_directory, sheet_url_from_directory_url
from tagdeck.audio import read_audio_info
from tagdeck.config import load_config
from tagdeck.errors import PreviewError, TrackerError
from tagdeck.matching import TrackerMatcher
from tagdeck.models import TrackerData, TrackerRow
from tagdeck.service import TagDeckService
from tagdeck.sources import load_trackers, parse_source_lines
from tagdeck.tracker import load_tracker

from .conftest import BASE_CONFIG, COVER_FIXTURES

HEADERS = ["Era", "Title", "Artist", "Features", "Length", "OG Filename"]
KEN_ID = "1OARID98xCqRaBr8gyQCvI3aD4jKQDGgtedyRaiP_pyo"
CARTI_ID = "1ivoRJskby8zykhH_szifY4a1HIQCTnVh6c2WfIfMbkM"


def csv_text(rows, headers=HEADERS):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=headers, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return stream.getvalue()


def multi_config(make_config):
    text = BASE_CONFIG.replace('artist_prefix = ""', 'artist_prefix = " - "').replace(
        "features_in_title = false", "features_in_title = true"
    )
    return load_config(make_config(text))


def write_multi_sheets(tmp_path, make_config, write_csv):
    ken = write_csv(
        [
            {"Era": "Ken Era", "Title": "Shared Song", "Artist": "Ken Carson", "Features": "", "Length": "10:00", "OG Filename": "ken - shared"},
            {"Era": "Ken Era", "Title": "Ken Solo", "Artist": "Ken Carson", "Features": "Guest", "Length": "10:01", "OG Filename": ""},
            {"Era": "Ken Era", "Title": "Mystery", "Artist": "Ken Carson", "Features": "", "Length": "0:04", "OG Filename": ""},
        ],
        headers=HEADERS,
        name="ken.csv",
    )
    carti = write_csv(
        [
            {"Era": "Playboi Era", "Title": "Shared Song", "Artist": "Playboi Carti", "Features": "", "Length": "10:00", "OG Filename": ""},
            {"Era": "Playboi Era", "Title": "Mystery", "Artist": "Playboi Carti", "Features": "", "Length": "0:04", "OG Filename": ""},
            {"Era": "Playboi Era", "Title": "Carti Solo\n(with Friend)", "Artist": "Playboi Carti", "Features": "", "Length": "10:02", "OG Filename": ""},
        ],
        headers=HEADERS,
        name="carti.csv",
    )
    return ken, carti


def test_artistgrid_directory_only_extracts_google_sheet_links():
    text = (
        "name,url,credit,links_work,updated,best\n"
        f'Ken Carson,{KEN_ID},"raiden, truboat",1,1,false\n'
        'External Guy,yetracker.net,"someone",1,1,true\n'
        f'Published Tracker,2PACX-abc_DEF-123,"someone",1,1,false\n'
        ",EMPTY,no name,1,1,false\n"
    )
    rows = parse_directory_csv(text)
    assert [row["name"] for row in rows] == ["Ken Carson", "External Guy", "Published Tracker"]
    assert rows[0]["sheet_url"] == f"https://docs.google.com/spreadsheets/d/{KEN_ID}/htmlview"
    assert rows[1]["sheet_url"] == ""
    assert rows[2]["sheet_url"] == "https://docs.google.com/spreadsheets/d/e/2PACX-abc_DEF-123/pubhtml"
    assert rows[0]["best"] is False and rows[1]["best"] is True
    assert sheet_url_from_directory_url(f"https://docs.google.com/spreadsheets/d/{KEN_ID}/edit").startswith(
        f"https://docs.google.com/spreadsheets/d/{KEN_ID}/gviz/tq?"
    )
    assert sheet_url_from_directory_url("artistgrid.cx/sh/abc") == ""


def test_artistgrid_search_prefers_sheet_backed_entries_and_keeps_external_ones(monkeypatch):
    fake = [
        {"name": "Playboi Carti", "url": CARTI_ID, "sheet_url": f"https://docs.google.com/spreadsheets/d/{CARTI_ID}/htmlview", "link": "x", "credit": "credit", "best": False},
        {"name": "Playboi Carti [Alt]", "url": "alt-site.net", "sheet_url": "", "link": "y", "credit": "credit", "best": True},
        {"name": "Ken Carson", "url": KEN_ID, "sheet_url": f"https://docs.google.com/spreadsheets/d/{KEN_ID}/htmlview", "link": "z", "credit": "other", "best": True},
    ]
    monkeypatch.setattr(
        "tagdeck.artistgrid.fetch_directory",
        lambda data_dir=None, **kwargs: fake,
    )
    rows = search_directory("playboi carti", data_dir=None)
    assert [row["name"] for row in rows] == ["Playboi Carti", "Playboi Carti [Alt]"]
    assert rows[0]["sheet_url"] and not rows[1]["sheet_url"]
    assert [row["name"] for row in search_directory("", data_dir=None)] == [
        "Ken Carson", "Playboi Carti", "Playboi Carti [Alt]"
    ]


def test_parse_source_lines_keeps_order_deduplicates_and_allows_labels():
    specs = parse_source_lines("Ken Carson | https://example.test/ken\n\nhttps://example.test/carti\nhttps://example.test/ken\n# note\n")
    assert [(spec.label, spec.raw) for spec in specs] == [
        ("Ken Carson", "https://example.test/ken"),
        ("", "https://example.test/carti"),
    ]
    assert parse_source_lines("  \n# nothing\n") == []


def test_combined_sheets_use_artist_prefix_to_pick_the_right_tracker(tmp_path, make_config, write_csv):
    config = multi_config(make_config)
    ken, carti = write_multi_sheets(tmp_path, make_config, write_csv)
    tracker = load_trackers(f"Ken Carson | {ken}\nPlayboi Carti | {carti}", config)
    assert [info["label"] for info in tracker.tracker_infos] == ["Ken Carson", "Playboi Carti"]
    assert len(tracker.rows) == 6
    assert [row.row_number for row in tracker.rows] == list(range(1, 7))
    assert [row.tracker_row for row in tracker.rows] == [2, 3, 4, 2, 3, 4]
    assert {row.tracker_label for row in tracker.rows} == {"Ken Carson", "Playboi Carti"}

    matcher = TrackerMatcher(tracker, config)
    by_artist = matcher.match("Playboi Carti - Shared Song.mp3", 600)
    assert by_artist.method == "title" and by_artist.row.tracker_label == "Playboi Carti"
    by_artist_ken = matcher.match("Ken Carson - Shared Song.mp3", 600)
    assert by_artist_ken.row.tracker_label == "Ken Carson"

    no_artist = matcher.match("Shared Song.mp3", 600)
    assert no_artist.method == "ambiguous"
    assert {candidate.tracker_label for candidate in no_artist.candidates} == {"Ken Carson", "Playboi Carti"}

    length_by_artist = matcher.match("Playboi Carti - Unrelated Clip.ogg", 4.0)
    assert length_by_artist.method == "length" and length_by_artist.row.tracker_label == "Playboi Carti"
    length_no_artist = matcher.match("Unrelated Clip.ogg", 4.0)
    assert length_no_artist.method == "ambiguous"
    assert {c.tracker_label for c in length_no_artist.candidates} == {"Ken Carson", "Playboi Carti"}

    solo = next(row for row in tracker.rows if row.title == "Carti Solo")
    assert solo.features == "Friend" and solo.feature_note == "(with Friend)"


def test_filename_artist_scope_beats_an_exact_title_in_another_artists_sheet(tmp_path, make_config, write_csv):
    config = multi_config(make_config)
    ken = write_csv(
        [{"Era": "Ken Era", "Title": "Collab Track [V1]", "Artist": "Ken Carson", "Features": "", "Length": "2:00", "OG Filename": ""}],
        headers=HEADERS, name="scope-ken.csv",
    )
    carti = write_csv(
        [{"Era": "Carti Era", "Title": "Collab Track [V2]", "Artist": "Playboi Carti", "Features": "", "Length": "2:05", "OG Filename": ""}],
        headers=HEADERS, name="scope-carti.csv",
    )
    both = load_trackers(f"Ken Carson | {ken}\nPlayboi Carti | {carti}", config)
    matcher = TrackerMatcher(both, config)
    scoped = matcher.match("Playboi Carti - Collab Track V1.mp3", 999)
    assert scoped.method == "fuzzy"
    assert scoped.row.tracker_label == "Playboi Carti" and scoped.row.title == "Collab Track [V2]"

    # With only Ken's tracker loaded, the filename artist does not scope anything.
    only_ken = TrackerMatcher(load_trackers(f"Ken Carson | {ken}", config), config)
    fallback = only_ken.match("Playboi Carti - Collab Track V1.mp3", 999)
    assert fallback.method == "title" and fallback.row.tracker_label == "Ken Carson"


def test_multi_sheet_preview_manual_pick_and_apply(tmp_path, make_config, write_csv, copy_audio):
    config_path = make_config(
        BASE_CONFIG.replace('artist_prefix = ""', 'artist_prefix = " - "').replace(
            "features_in_title = false", "features_in_title = true"
        )
    )
    ken, carti = write_multi_sheets(tmp_path, make_config, write_csv)
    music = tmp_path / "music"
    copy_audio("sample.mp3", "Playboi Carti - Shared Song.mp3", music)
    copy_audio("sample.ogg", "Playboi Carti - Unrelated Clip.ogg", music)
    copy_audio("sample.m4a", "Shared Song.m4a", music)
    source = f"Ken Carson | {ken}\nPlayboi Carti | {carti}"

    service = TagDeckService(config_path, tmp_path / "data")
    service.update_settings(
        covers={
            "Ken Carson — Ken Era": str(COVER_FIXTURES / "cover-a.jpg"),
            "Playboi Carti — Playboi Era": str(COVER_FIXTURES / "cover-b.png"),
        }
    )
    preview = service.build_preview(str(music), source)
    rows = {row["filename"]: row for row in preview["rows"]}
    assert [info["label"] for info in preview["tracker"]["trackers"]] == ["Ken Carson", "Playboi Carti"]
    assert {scope["key"] for scope in preview["cover_scopes"]} == {
        "Ken Carson — Ken Era",
        "Playboi Carti — Playboi Era",
    }
    ambiguous = rows["Shared Song.m4a"]
    assert ambiguous["match"]["method"] == "ambiguous"
    assert {c["tracker_label"] for c in ambiguous["match"]["candidates"]} == {"Ken Carson", "Playboi Carti"}

    carti_row = rows["Playboi Carti - Shared Song.mp3"]
    assert carti_row["selectable"] and carti_row["display_artist"] == "Playboi Carti"
    assert carti_row["display_era"] == "Playboi Era Sessions"
    assert carti_row["cover"]["filename"] == "cover-b.png"
    assert carti_row["tracker"]["tracker_label"] == "Playboi Carti"

    clip = rows["Playboi Carti - Unrelated Clip.ogg"]
    assert clip["match"]["method"] == "length" and clip["display_title"] == "Mystery"
    assert clip["cover"]["filename"] == "cover-b.png"

    result = service.apply(preview["preview_id"], [carti_row["id"], clip["id"]])
    assert result["summary"]["updated"] == 2
    info = read_audio_info(music / carti_row["filename"])
    assert info.current_tags["artist"] == "Playboi Carti"
    assert info.current_tags["title"] == "Shared Song"
    assert info.current_tags["album"] == "Playboi Era Sessions"
    clip_info = read_audio_info(music / clip["filename"])
    assert clip_info.current_tags["artist"] == "Playboi Carti"
    assert clip_info.current_tags["album"] == "Playboi Era Sessions"

    current = result["preview"]
    found = service.search_tracker(current["preview_id"], "Shared Song")
    assert {item["tracker_label"] for item in found} == {"Ken Carson", "Playboi Carti"}
    ken_candidate = next(item for item in found if item["tracker_label"] == "Ken Carson")
    assigned = service.manual_match(current["preview_id"], ambiguous["id"], ken_candidate["row_number"])
    assigned_row = next(row for row in assigned["rows"] if row["id"] == ambiguous["id"])
    assert assigned_row["match"]["method"] == "manual"
    assert assigned_row["tracker"]["tracker_label"] == "Ken Carson"
    assert assigned_row["display_artist"] == "Ken Carson"
    assert assigned_row["cover"]["filename"] == "cover-a.jpg"
    applied = service.apply(assigned["preview_id"], [ambiguous["id"]])
    assert applied["summary"]["updated"] == 1
    m4a_info = read_audio_info(music / ambiguous["filename"])
    assert m4a_info.current_tags["artist"] == "Ken Carson"
    assert m4a_info.current_tags["album"] == "Ken Era Sessions"

    boot = TagDeckService(config_path, tmp_path / "data").bootstrap()
    assert boot["ok"] and boot["source"].splitlines() == [f"Ken Carson | {ken}", f"Playboi Carti | {carti}"]
    assert {scope["key"] for scope in boot["cover_scopes"]} == {
        "Ken Carson — Ken Era",
        "Playboi Carti — Playboi Era",
    }


def test_plain_google_sheet_link_loads_main_and_released_tabs(make_config, monkeypatch):
    config = load_config(make_config())
    primary = csv_text([
        {"Era": "Unreleased Era", "Title": "Unreleased Song", "Artist": "Artist", "Length": "2:00", "OG Filename": ""},
    ])
    released = csv_text([
        {"Era": "Released Era", "Title": "Released Song", "Artist": "Artist", "Length": "3:00", "OG Filename": "og released"},
    ])
    calls = []

    def fake_fetch(url, *, timeout=25.0):
        calls.append(url)
        if "gid=222" in url or "sheet=Released" in url:
            return released, url
        if "gid=333" in url:
            return csv_text([{"Other": "ignored"}], headers=["Other"]), url
        return primary, url

    monkeypatch.setattr(
        "tagdeck.tracker._discover_sheet_tabs",
        lambda source, *, timeout=25.0: [("Unreleased", "111"), ("Released", "222"), ("Art", "333")],
    )
    monkeypatch.setattr("tagdeck.tracker.fetch_csv_text", fake_fetch)
    url = f"https://docs.google.com/spreadsheets/d/{KEN_ID}/htmlview"
    tracker = load_tracker(url, config)
    assert [row.title for row in tracker.rows] == ["Unreleased Song", "Released Song"]
    assert [row.row_number for row in tracker.rows] == [1, 2]
    assert [row.tracker_row for row in tracker.rows] == [2, 2]
    assert tracker.tabs == ["Unreleased", "Released"]
    assert any("gid=222" in call for call in calls)
    cover_scopes = TagDeckService._cover_scopes_from_tracker(tracker, config)
    by_era = {scope["era"]: scope for scope in cover_scopes}
    assert by_era["Unreleased Era"]["key"] == "Unreleased Era"
    assert by_era["Released Era"]["key"] == "Released Era"

    # An explicit sheet/gid link is respected and does not fan out to other tabs.
    calls.clear()
    explicit = load_tracker(url + "?gid=123", config)
    assert [row.title for row in explicit.rows] == ["Unreleased Song"]
    assert len(calls) == 1

    # "*" opts into every discovered tab, skipping tabs with an incompatible layout.
    calls.clear()
    all_tabs = load_config(make_config(BASE_CONFIG.replace(
        'delimiter = "auto"',
        'delimiter = "auto"\ntab_names = ["*"]',
    )))
    wildcard = load_tracker(url, all_tabs)
    assert [row.title for row in wildcard.rows] == ["Unreleased Song", "Released Song"]
    assert wildcard.tabs == ["Unreleased", "Released"]
    assert any("gid=333" in call for call in calls)

    # If tab discovery fails, named tabs still fall back to sheet= links.
    monkeypatch.setattr("tagdeck.tracker._discover_sheet_tabs", lambda source, *, timeout=25.0: [])
    calls.clear()
    fallback = load_tracker(url, config)
    assert [row.title for row in fallback.rows] == ["Unreleased Song", "Released Song"]
    assert any("sheet=Released" in call for call in calls)


def test_emoji_tab_names_normalise_for_matching():
    from tagdeck.tracker import _tab_name_key

    assert _tab_name_key("💿 Unreleased") == _tab_name_key("Unreleased")
    assert _tab_name_key("📻Released") == _tab_name_key("Released")
    assert _tab_name_key("🖼️ Art") == "art"


def test_cover_scopes_keep_one_entry_per_era_across_tracker_tabs(make_config):
    config = load_config(make_config())
    rows = [
        TrackerRow(row_number=1, title="Leak A", artist="Yeat", era="4L", tracker_label="Yeat"),
        TrackerRow(row_number=2, title="Official A", artist="Yeat", era="4L", tracker_label="Yeat"),
        TrackerRow(row_number=3, title="Leak B", artist="Yeat", era="4L", tracker_label="Yeat"),
    ]
    tracker = TrackerData(
        rows=rows, total_rows=3, skipped_rows=0, header_row=1, columns={},
        source="unit-test", resolved_source="unit-test", delimiter=",",
    )
    scopes = TagDeckService._cover_scopes_from_tracker(tracker, config)
    assert scopes == [{"key": "Yeat — 4L", "tracker_label": "Yeat", "era": "4L", "artist": "Yeat"}]
    assert "source_tab" not in rows[0].summary()


def test_tab_helpers_do_not_treat_explicit_tabs_as_plain_sheets():
    from tagdeck.tracker import _is_plain_google_sheet, _sheet_tab_csv_url

    url = f"https://docs.google.com/spreadsheets/d/{KEN_ID}/htmlview"
    assert _is_plain_google_sheet(url)
    assert not _is_plain_google_sheet(url + "#gid=123")
    assert not _is_plain_google_sheet(url + "?sheet=Unreleased")
    assert not _is_plain_google_sheet("https://docs.google.com/spreadsheets/d/e/2PACX-x/pubhtml")
    assert "sheet=Released" in _sheet_tab_csv_url(url, "Released")
    assert "gid=" not in _sheet_tab_csv_url(url + "?gid=55", "Released")


def test_alias_extraction_matching_search_and_title_variant(tmp_path, make_config, write_csv, copy_audio):
    config_path = make_config(
        BASE_CONFIG.replace('artist_prefix = ""', 'artist_prefix = " - "').replace(
            "features_in_title = false", "features_in_title = true"
        )
    )
    tracker_csv = write_csv(
        [
            {
                "Era": "Ken Era",
                "Title": "Dream [V2]\n(prod. TM88)\n(Hercules, whoa)",
                "Artist": "Ken Carson",
                "Features": "",
                "Length": "1:53",
                "OG Filename": "ken - dream 2",
            },
            {
                "Era": "Ken Era",
                "Title": "Hercules",
                "Artist": "Ken Carson",
                "Features": "",
                "Length": "9:00",
                "OG Filename": "",
            },
        ],
        headers=HEADERS,
        name="aliases.csv",
    )
    music = tmp_path / "music"
    copy_audio("sample.mp3", "Hercules.mp3", music)       # primary title wins over alt title
    copy_audio("sample.flac", "Whoa.flac", music)          # exact alternate title
    copy_audio("sample.ogg", "Dream V2.ogg", music)        # primary title, can switch tag title
    service = TagDeckService(config_path, tmp_path / "data")
    preview = service.build_preview(str(music), str(tracker_csv))
    rows = {row["filename"]: row for row in preview["rows"]}

    assert rows["Dream V2.ogg"]["tracker"]["title"] == "Dream [V2]"
    assert rows["Dream V2.ogg"]["tracker"]["aliases"] == ["Hercules", "whoa"]
    assert rows["Dream V2.ogg"]["display_title"] == "Dream"
    assert rows["Hercules.mp3"]["tracker"]["title"] == "Hercules"
    assert rows["Hercules.mp3"]["tracker"]["row_number"] == 3
    assert rows["Whoa.flac"]["match"]["method"] == "alias"
    assert rows["Whoa.flac"]["tracker"]["title"] == "Dream [V2]"

    search = service.search_tracker(preview["preview_id"], "hercules")
    assert any(item["title"] == "Dream [V2]" and "Hercules" in item["aliases"] for item in search)

    dream_row = rows["Dream V2.ogg"]
    changed = service.set_title_variant(preview["preview_id"], dream_row["id"], "Hercules")
    chosen = next(row for row in changed["rows"] if row["id"] == dream_row["id"])
    assert chosen["display_title"] == "Hercules"
    assert chosen["tracker"]["title_variant"] == "Hercules"
    title_change = next(change for change in chosen["changes"] if change["key"] == "title")
    assert title_change["new"] == "Hercules"
    assert chosen["selectable"]

    result = service.apply(changed["preview_id"], [chosen["id"]])
    assert result["summary"]["updated"] == 1
    info = read_audio_info(music / dream_row["filename"])
    assert info.current_tags["title"] == "Hercules"
    refreshed = next(row for row in result["preview"]["rows"] if row["id"] == dream_row["id"])
    assert refreshed["tracker"]["title_variant"] == "Hercules"
    assert not refreshed["up_to_date"] and not refreshed["cover"]["assigned"]
    assert refreshed["display_title"] == "Hercules"

    restored = service.set_title_variant(result["preview"]["preview_id"], dream_row["id"], None)
    restored_row = next(row for row in restored["rows"] if row["id"] == dream_row["id"])
    assert restored_row["display_title"] == "Dream"
    assert restored_row["tracker"]["title_variant"] == ""
    with pytest.raises(PreviewError, match="not available"):
        service.set_title_variant(restored["preview_id"], dream_row["id"], "Not an alias")


def test_fuzzy_alias_matching_mentions_the_alternate_title(make_config):
    config = load_config(make_config())
    from tagdeck.models import TrackerData, TrackerRow
    row_obj = TrackerRow(
        row_number=1, title="Dream [V2]", artist="Ken", era="Era", aliases=["Hercules, whoa"],
        length_seconds=180, tracker_label="Ken",
    )
    tracker = TrackerData(rows=[row_obj], total_rows=1, skipped_rows=0, header_row=1, columns={}, source="x", resolved_source="x", delimiter=",")
    matcher = TrackerMatcher(tracker, config)
    exact = matcher.match("Hercules whoa.mp3", 999)
    assert exact.method == "alias" and exact.label == "Alt title"
    fuzzy = matcher.match("Herculez whoa.mp3", 999)
    assert fuzzy.method == "fuzzy" and "alternate title" in fuzzy.detail


def test_bad_tracker_is_skipped_and_remaining_trackers_still_preview(tmp_path, make_config, write_csv, copy_audio):
    config_path = make_config()
    config = load_config(config_path)
    good = write_csv(
        [{"Era": "Ken Era", "Title": "Good Song", "Artist": "Ken Carson", "Features": "", "Length": "0:04", "OG Filename": ""}],
        headers=HEADERS,
        name="good-ken.csv",
    )
    bad = tmp_path / "uzi-og-list.csv"
    bad.write_text('"Uzi One.mp3"\n"Uzi Two.mp3"\n"Uzi Three.mp3"\n', encoding="utf-8")
    bad2 = tmp_path / "uzi-og-list-2.csv"
    bad2.write_text('"Uzi Four.mp3"\n', encoding="utf-8")
    music = tmp_path / "music"
    copy_audio("sample.wav", "Good Song.wav", music)

    with pytest.raises(TrackerError, match="single-column list"):
        load_trackers(f"Lil Uzi Vert | {bad}", config)

    source = f"Ken Carson | {good}\nLil Uzi Vert | {bad}"
    tracker = load_trackers(source, config)
    assert tracker.label == "1 tracker" and len(tracker.rows) == 1
    assert tracker.issues == [
        {
            "label": "Lil Uzi Vert",
            "source": str(bad),
            "message": (
                "No column matched [columns].title. This tab is a single-column list "
                "(such as an OG-filename list), not a full tracker. Remove it or choose a full tracker sheet."
            ),
        }
    ]
    assert all(row.tracker_label == "Ken Carson" for row in tracker.rows)

    service = TagDeckService(config_path, tmp_path / "data")
    preview = service.build_preview(str(music), source)
    assert len(preview["rows"]) == 1
    assert preview["rows"][0]["display_title"] == "Good Song"
    assert preview["warnings"][0].startswith("Tracker skipped — Lil Uzi Vert: ")
    assert "single-column list" in preview["warnings"][0]
    assert preview["tracker"]["issues"] == tracker.issues
    assert [item["label"] for item in preview["tracker"]["trackers"]] == ["Ken Carson"]

    with pytest.raises(TrackerError, match="None of the trackers could be loaded"):
        load_trackers(f"Lil Uzi Vert | {bad}\nLil Uzi Vert | {bad2}", config)


def test_stats_banner_rows_in_alt_uzi_style_sheets_are_skipped(make_config, write_csv):
    text = BASE_CONFIG.replace(
        'default_artist = "Main Artist"',
        'default_artist = "Main Artist"\nskip_rows = [\n'
        '  { column = "Era", pattern = \'^\\s*\\d+\\s+OG File\\(s\\)\' },\n'
        '  { column = "Era", pattern = \'^\\s*\\d+\\s+Full\\b\' },\n'
        ']',
    )
    config = load_config(make_config(text))
    csv_path = write_csv(
        [
            {"Era": "18 Full 0 Tagged 2 Partial 2 Snippet 0 Unavailable", "Title": "The Real Uzi", "Artist": "Lil Uzi Vert", "Features": "", "Length": "", "OG Filename": ""},
            {"Era": "Luv Is Rage", "Title": "Top", "Artist": "Lil Uzi Vert", "Features": "", "Length": "3:56", "OG Filename": ""},
        ],
        headers=HEADERS,
        name="uzi-alt2.csv",
    )
    tracker = load_tracker(str(csv_path), config)
    assert [row.title for row in tracker.rows] == ["Top"]
    assert tracker.rows[0].era == "Luv Is Rage"
    assert tracker.skipped_rows == 1


def test_tracker_label_becomes_default_artist_when_sheet_has_no_artist_column(tmp_path, make_config, write_csv):
    config = multi_config(make_config)
    sheet = write_csv(
        [
            {"Era": "2024", "Title": "Cant go", "Length": "1:38"},
            {"Era": "2024", "Title": "Pusha T - Diet Coke", "Length": "3:00"},
        ],
        headers=["Era", "Title", "Length"],
        name="osama-no-artist.csv",
    )
    osama = load_trackers(f"OsamaSon | {sheet}", config)
    assert [row.artist for row in osama.rows] == ["OsamaSon", "Pusha T"]
    assert osama.rows[1].artist == "Pusha T" and osama.rows[0].artist != config.default_artist
    uzi = load_trackers(f"Lil Uzi Vert [Alt #2] | {sheet}", config)
    assert uzi.rows[0].artist == "Lil Uzi Vert"


def test_portion_filter_keeps_full_cut_tagged_and_demos(tmp_path, make_config, write_csv):
    text = BASE_CONFIG.replace(
        'length = ["Length"]',
        'length = ["Length"]\nportion = ["Portion"]\ntype = ["Type"]',
    )
    config = load_config(make_config(text))
    sheet = write_csv(
        [
            {"Era": "Era", "Title": "Original", "Length": "1:00", "Portion": "OG File", "Type": "OG"},
            {"Era": "Era", "Title": "Full Song", "Length": "1:00", "Portion": "Full", "Type": "Throwaway"},
            {"Era": "Era", "Title": "Cut Song", "Length": "1:00", "Portion": "Cut", "Type": "Throwaway"},
            {"Era": "Era", "Title": "Tagged Song", "Length": "1:00", "Portion": "Tagged", "Type": "Throwaway"},
            {"Era": "Era", "Title": "Demo Song", "Length": "1:00", "Portion": "Snippet", "Type": "Demo"},
            {"Era": "Era", "Title": "Untyped Demo", "Length": "1:00", "Portion": "Confirmed", "Type": "Demo"},
            {"Era": "Era", "Title": "Snippet", "Length": "1:00", "Portion": "Snippet", "Type": "Throwaway"},
            {"Era": "Era", "Title": "Partial", "Length": "1:00", "Portion": "Partial", "Type": "OG"},
            {"Era": "Era", "Title": "Stem", "Length": "1:00", "Portion": "Stem Bounce", "Type": "OG"},
            {"Era": "Era", "Title": "Rumored", "Length": "1:00", "Portion": "Rumored", "Type": "Throwaway"},
            {"Era": "Era", "Title": "Blank Portion", "Length": "1:00", "Portion": "", "Type": "OG"},
        ],
        headers=["Era", "Title", "Length", "Portion", "Type"],
        name="portions.csv",
    )
    tracker = load_tracker(str(sheet), config)
    assert [row.title for row in tracker.rows] == [
        "Original", "Full Song", "Cut Song", "Tagged Song", "Demo Song", "Untyped Demo"
    ]
    assert tracker.skipped_rows == 5

    unfiltered_dir = tmp_path / "unfiltered"
    unfiltered_dir.mkdir()
    disabled = load_config(make_config(
        text.replace('default_artist = "Main Artist"', 'default_artist = "Main Artist"\nvisible_portions = []'),
        directory=unfiltered_dir,
    ))
    assert len(load_tracker(str(sheet), disabled).rows) == 11


def test_notes_header_with_banner_prefix_still_extracts_og_filename(tmp_path, write_csv):
    project_config = Path(__file__).resolve().parent.parent / "config.toml"
    config = load_config(project_config)
    sheet = write_csv(
        [
            {
                "Era": "PradaUMari",
                "Name": "Cant go",
                "Notes (May 20, 2003)": "OG Filename: cant go 3knoah\nLeaked in a mass leak.",
                "Track Length": "1:38",
                "Portion": "OG File",
                "Type": "OG",
            }
        ],
        headers=["Era", "Name", "Notes (May 20, 2003)", "Track Length", "Portion", "Type"],
        name="prefixed-notes.csv",
    )
    tracker = load_tracker(str(sheet), config)
    assert tracker.rows[0].original_filename == "cant go 3knoah"
    assert tracker.rows[0].fields["portion"] == "OG File"


def test_che_era_header_with_leading_f_and_prefixed_notes_headers(tmp_path, write_csv):
    project_config = Path(__file__).resolve().parent.parent / "config.toml"
    config = load_config(project_config)
    sheet = write_csv(
        [
            {
                "f Era 3 OG File(s)": "cheRomani+",
                "Name cheRomani+ OG Files": "agenda",
                "Join the 'Che Hub' Discord server. Notes (?? ??, 2020)": "OG Filename: agenda\nLeaked early.",
                "Track Length": "1:39",
                "Leak Date bio": "",
                "Available Length": "Full",
                "Quality": "Lossless",
            },
            {
                "f Era 3 OG File(s)": "14 Full 0 Tagged 0 Snippet 2 Unavailable",
                "Name cheRomani+ OG Files": "Banner",
                "Join the 'Che Hub' Discord server. Notes (?? ??, 2020)": "",
                "Track Length": "",
                "Leak Date bio": "",
                "Available Length": "Full",
                "Quality": "",
            },
            {
                "f Era 3 OG File(s)": "cheRomani+",
                "Name cheRomani+ OG Files": "Snippet Song",
                "Join the 'Che Hub' Discord server. Notes (?? ??, 2020)": "",
                "Track Length": "1:20",
                "Leak Date bio": "",
                "Available Length": "Snippet",
                "Quality": "High Quality",
            },
        ],
        headers=[
            "f Era 3 OG File(s)",
            "Name cheRomani+ OG Files",
            "Join the 'Che Hub' Discord server. Notes (?? ??, 2020)",
            "Track Length",
            "Leak Date bio",
            "Available Length",
            "Quality",
        ],
        name="che.csv",
    )
    tracker = load_trackers(f"Che | {sheet}", config)
    assert len(tracker.rows) == 1 and tracker.issues == []
    row_obj = tracker.rows[0]
    assert row_obj.title == "agenda" and row_obj.artist == "Che"
    assert row_obj.era == "cheRomani+" and row_obj.original_filename == "agenda"
