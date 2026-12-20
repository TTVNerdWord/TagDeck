from __future__ import annotations

import csv
import io
from dataclasses import replace

import pytest

from tagdeck.config import ConfigError, FeatureConfig, ParsingConfig, load_config, parse_config
from tagdeck.errors import TrackerError
from tagdeck.paths import project_root
from tagdeck.tracker import (
    clean_feature_names,
    load_tracker,
    normalize_tracker_url,
    parse_length_seconds,
    parse_title_cell,
    parse_tracker_csv,
)

from .conftest import BASE_CONFIG


def test_load_tracker_retries_a_transient_timeout(monkeypatch, make_config):
    config = load_config(make_config())
    calls = []

    def fake_fetch(source, *, timeout=25.0):
        calls.append(timeout)
        if len(calls) == 1:
            raise TrackerError("The tracker took too long to respond. Check your connection and try again.")
        return "Title\nSong\n", "https://example.test/csv"

    monkeypatch.setattr("tagdeck.tracker.fetch_csv_text", fake_fetch)
    tracker = load_tracker("https://example.test/tracker", config)
    assert calls == [25.0, 50.0]
    assert [row.title for row in tracker.rows] == ["Song"]


def test_google_sheet_link_variants_become_csv_feeds():
    base = "https://docs.google.com/spreadsheets/d/ABC123"
    assert normalize_tracker_url(base + "/htmlview") == base + "/gviz/tq?tqx=out:csv"
    assert normalize_tracker_url(base + "/edit?usp=sharing#gid=123") == base + "/gviz/tq?tqx=out:csv&gid=123"
    assert normalize_tracker_url(base + "/export?format=csv&gid=55") == base + "/gviz/tq?tqx=out:csv&gid=55"
    assert normalize_tracker_url(base + "/gviz/tq?tqx=out:html&gid=7") == base + "/gviz/tq?tqx=out:csv&gid=7"
    assert normalize_tracker_url(base + "/gviz/tq?tqx=out:csv&sheet=Sheet1") == base + "/gviz/tq?tqx=out:csv&sheet=Sheet1"
    assert (
        normalize_tracker_url(base + "/pubhtml?gid=4")
        == base + "/gviz/tq?tqx=out:csv&gid=4"
    )
    published = "https://docs.google.com/spreadsheets/d/e/TOKEN/pubhtml?gid=4"
    assert normalize_tracker_url(published) == "https://docs.google.com/spreadsheets/d/e/TOKEN/pub?output=csv&gid=4"
    assert normalize_tracker_url("https://example.com/tracker.csv") == "https://example.com/tracker.csv"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("3:42", 222.0),
        ("0:43", 43.0),
        ("1:02:03", 3723.0),
        ("~2:00", 120.0),
        ("≈1:55", 115.0),
        (" 152.5 ", 152.5),
        ("180 sec", 180.0),
        ("", None),
        ("N/A", None),
        ("TBD", None),
        ("2:30+", None),
        ("2:30-3:00", None),
        ("1:75", 135.0),
    ],
)
def test_length_parsing(raw, expected):
    assert parse_length_seconds(raw) == expected


def test_title_cell_parser_keeps_version_and_extracts_credits():
    parsing = ParsingConfig(
        first_line_only=True,
        artist_prefix=" - ",
        features_in_title=True,
        strip_title_symbols=True,
    )
    title, artist, features, note = parse_title_cell(
        "⭐ Playboi Carti - I'm In This Bitch [V1]\n(with Ken Carson) (prod. Somebody)",
        parsing,
        FeatureConfig(),
    )
    assert title == "I'm In This Bitch [V1]"
    assert artist == "Playboi Carti"
    assert features == ["Ken Carson"]
    assert note == "(with Ken Carson)"


def test_title_decoration_and_empty_placeholder():
    parsing = ParsingConfig(first_line_only=True, features_in_title=False, strip_title_symbols=True)
    title, artist, _, _ = parse_title_cell("✨ Loot*\n(prod. Roark Bailey)", parsing, FeatureConfig())
    assert (title, artist) == ("Loot", "")
    title, _, _, _ = parse_title_cell("???\n(prod. skai)", parsing, FeatureConfig())
    assert title == ""


def test_feature_cleanup_splits_and_deduplicates():
    assert clean_feature_names("(feat. Reese LAFLARE & Destroy Lonely)", FeatureConfig()) == [
        "Reese LAFLARE",
        "Destroy Lonely",
    ]
    assert clean_feature_names("with SheLovesMeechie", FeatureConfig()) == ["SheLovesMeechie"]
    assert clean_feature_names("A, B & A", FeatureConfig()) == ["A", "B"]
    assert clean_feature_names("", FeatureConfig()) == []


def test_messy_tracker_headers_wildcards_and_inline_features():
    config = load_config(project_root() / "config.toml")
    headers = [
        "Era 1 OG File(s)\n8 Full\n0 Tagged",
        "Name Snippets will be replaced soon! Before Boy Barbie",
        "Notes\nNEW DISCORD LINK",
        "Track Length ",
        "File Date",
    ]
    rows = [
        ["Before Boy Barbie", "✨ Dream [V2]\n(prod. TM88 & MP808)", "OG Filename: Ken Car$on - Dream_2\nVersion notes", "1:53", ""],
        ["2 OG File(s)\n3 Full\n0 Tagged", "Boy Barbie", "Section overview, not a track.", "", ""],
        ["", "", "OG FILES & DEMOS", "", ""],
        ["Before Boy Barbie", "Rubberbandz Poppin\n(with SheLovesMeechie) (prod. TM88)", "", "2:45", ""],
        ["X", "Playboi Carti - I'm In This Bitch [V1]\n(prod. Ken Carson & Lil 88)", "", "N/A", ""],
        ["X", "???\n(prod. skai)", "", "N/A", ""],
    ]
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(headers)
    writer.writerows(rows)
    tracker = parse_tracker_csv(stream.getvalue(), source="unit-test", resolved_source="unit-test", config=config)
    assert tracker.total_rows == 6
    assert tracker.skipped_rows == 3
    assert len(tracker.rows) == 3
    dream, rubber, carti = tracker.rows
    assert dream.row_number == 2
    assert dream.original_filename == "Ken Car$on - Dream_2"
    assert dream.length_seconds == 113.0
    assert dream.feature_note == ""
    assert rubber.title == "Rubberbandz Poppin"
    assert rubber.features == "SheLovesMeechie"
    assert rubber.feature_note == "(with SheLovesMeechie)"
    assert carti.title == "I'm In This Bitch [V1]"
    assert carti.artist == "Playboi Carti"
    assert tracker.columns["title"].startswith("Name Snippets")


def test_skip_rows_can_remove_shifted_section_banners():
    config = load_config(project_root() / "config.toml")
    headers = ["Era 1 OG File(s)", "Name Snippets", "Notes", "Track Length"]
    rows = [
        ["Before Boy Barbie", "Dream [V1]", "", "1:53"],
        ["2 OG File(s)\n3 Full\n0 Tagged", "Boy Barbie", "This is an era description.", ""],
        ["Boy Barbie", "Money Run\n(feat. BBYFACE KOBE)", "", "1:26"],
        ["21 Single\n0 Album Track\n3 Feature\n0 Other\n24 Total Released", "Released stats", "", ""],
    ]
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(headers)
    writer.writerows(rows)
    tracker = parse_tracker_csv(stream.getvalue(), source="unit", resolved_source="unit", config=config)
    assert [row.title for row in tracker.rows] == ["Dream [V1]", "Money Run"]
    assert {row.era for row in tracker.rows} == {"Before Boy Barbie", "Boy Barbie"}
    assert tracker.total_rows == 4 and tracker.skipped_rows == 2


def test_session_headings_do_not_replace_the_current_real_era(tmp_path, write_csv):
    config = load_config(project_root() / "config.toml")
    headers = ["Era 1 OG File(s)", "Name", "Notes", "Track Length", "Available Length", "Type"]
    sheet = write_csv(
        [
            {"Era 1 OG File(s)": "Start Era", "Name": "First Song", "Notes": "OG Filename: first song", "Track Length": "2:00", "Available Length": "OG File", "Type": "Throwaway"},
            {"Era 1 OG File(s)": "", "Name": "4L with us\n(4L [V1])\n℗ 2021", "Notes": "(Late February 2021) (Recording begins)", "Track Length": "", "Available Length": "", "Type": ""},
            {"Era 1 OG File(s)": "", "Name": "Second Song", "Notes": "OG Filename: second song", "Track Length": "2:10", "Available Length": "OG File", "Type": "Throwaway"},
            {"Era 1 OG File(s)": "", "Name": "May Sessions", "Notes": "(May 1, 2021) (Beginning of May)", "Track Length": "", "Available Length": "", "Type": ""},
            {"Era 1 OG File(s)": "", "Name": "Third Song", "Notes": "OG Filename: third song", "Track Length": "2:20", "Available Length": "OG File", "Type": "Throwaway"},
            {"Era 1 OG File(s)": "", "Name": "Up 2 Më [V1]\n℗ 2021", "Notes": "(May 16, 2021) (Recording begins)", "Track Length": "", "Available Length": "", "Type": ""},
            {"Era 1 OG File(s)": "", "Name": "Beginning of DANGEROUS SUMMER", "Notes": "(May 24, 2025) (Teaser)", "Track Length": "", "Available Length": "", "Type": ""},
            {"Era 1 OG File(s)": "", "Name": "Fourth Song", "Notes": "OG Filename: fourth song", "Track Length": "2:30", "Available Length": "OG File", "Type": "Throwaway"},
        ],
        headers=headers,
        name="session-headings.csv",
    )
    tracker = parse_tracker_csv(
        sheet.read_text(encoding="utf-8"),
        source=str(sheet),
        resolved_source=str(sheet),
        config=config,
    )
    by_title = {row.title: row for row in tracker.rows}
    assert set(by_title) == {"First Song", "Second Song", "Third Song", "Fourth Song"}
    assert by_title["First Song"].era == "Start Era"
    assert by_title["Second Song"].era == "4L with us"
    assert by_title["Third Song"].era == "4L with us"
    assert by_title["Fourth Song"].era == "Up 2 Më [V1]"

    # The ignore list is configurable for trackers that use a different style.
    without_ignores = replace(config, era_heading_ignore=())
    raw = parse_tracker_csv(
        sheet.read_text(encoding="utf-8"),
        source=str(sheet),
        resolved_source=str(sheet),
        config=without_ignores,
    )
    assert "May Sessions" in {row.era for row in raw.rows}


def test_missing_title_column_explains_mapping_problem(tmp_path):
    config = parse_config(BASE_CONFIG)
    bad_config = replace(config, columns={"title": config.columns["title"]})
    with pytest.raises(TrackerError, match="columns.*title"):
        parse_tracker_csv(
            "Era,Name,Length\nX,Song,2:00\n",
            source="x",
            resolved_source="x",
            config=bad_config,
        )


def test_local_csv_loader_accepts_utf8_bom(tmp_path, make_config, write_csv):
    from tagdeck.tracker import load_tracker

    path = write_csv(
        [{"Era": "Era One", "Title": "Song One", "Artist": "Artist One", "Features": "", "Length": "2:03", "Notes": ""}],
        headers=["Era", "Title", "Artist", "Features", "Length", "Notes"],
        name="local tracker.csv",
    )
    raw = path.read_bytes()
    path.write_bytes(b"\xef\xbb\xbf" + raw)
    tracker = load_tracker(str(path), load_config(make_config()))
    assert len(tracker.rows) == 1 and tracker.rows[0].length_seconds == 123.0


def test_extractor_must_be_valid_regex():
    broken = BASE_CONFIG.replace('original_filename = ["OG Filename"]', 'original_filename = [{ column = "Notes", pattern = "(" }]')
    with pytest.raises(ConfigError, match="regular expression"):
        parse_config(broken)
