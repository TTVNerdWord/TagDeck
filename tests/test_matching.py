from __future__ import annotations

from dataclasses import replace

from tagdeck.config import load_config
from tagdeck.matching import TrackerMatcher, clean_title_for_matching, normalise_filename
from tagdeck.models import TrackerData, TrackerRow


def make_tracker(rows):
    return TrackerData(
        rows=rows,
        total_rows=len(rows),
        skipped_rows=0,
        header_row=1,
        columns={"title": "Title"},
        source="unit-test",
        resolved_source="unit-test",
        delimiter=",",
    )


def row(number, title, *, artist="Main Artist", original="", length=None, features=""):
    fields = {"title": title, "artist": artist, "original_filename": original, "features": features}
    return TrackerRow(
        row_number=number,
        title=title,
        artist=artist,
        original_filename=original,
        length_seconds=length,
        features=features,
        fields=fields,
    )


def _config(make_config, **replacements):
    config = load_config(make_config())
    return replace(config, **replacements) if replacements else config


def test_original_filename_is_first_priority(make_config):
    config = _config(make_config)
    tracker = make_tracker(
        [
            row(2, "Different Title", original="OG File_1", length=180),
            row(3, "Other Title", length=200),
        ]
    )
    result = TrackerMatcher(tracker, config).match("og file_1.mp3", 200)
    assert result.method == "original_filename"
    assert result.row.row_number == 2


def test_cleaned_title_exact_and_artist_prefix(make_config):
    config = _config(make_config)
    tracker = make_tracker(
        [
            row(2, "Ain't No Way [V2]", length=180),
            row(3, "Dream [V2]", length=180),
        ]
    )
    matcher = TrackerMatcher(tracker, config)
    result = matcher.match("02. Aint No Way (V2) (prod. Somebody).mp3", 209)
    assert result.method == "title" and result.row.row_number == 2
    result = matcher.match("Main Artist - Dream [v2].flac", 999)
    assert result.method == "title" and result.row.row_number == 3


def test_title_cleaning_canonicalises_versions_and_ignores_feature_credit_noise():
    assert clean_title_for_matching("Dream (Version 2)") == "dream v2"
    assert clean_title_for_matching("Dream [V2]") == "dream v2"
    assert clean_title_for_matching("Dream V2 (feat. Someone) (128kbps)") == "dream v2"
    assert clean_title_for_matching("01 - Rocky Road (prod. Someone)") == "rocky road"
    assert normalise_filename('Folder\\Ken_Car$on - Dream_2.MP3', [".mp3"]) == "ken car$on-dream 2"


def test_fuzzy_title_matches_a_typo(make_config):
    config = _config(make_config)
    tracker = make_tracker([row(2, "Rubberbandz Poppin", length=165)])
    result = TrackerMatcher(tracker, config).match("Rubberbandz Popin.mp3", 400)
    assert result.method == "fuzzy"
    assert result.row.row_number == 2
    assert result.score is not None and result.score >= 86


def test_version_mismatch_does_not_fuzzily_match_a_base_title(make_config):
    config = _config(make_config)
    tracker = make_tracker([row(2, "Dream [V2]", length=180)])
    result = TrackerMatcher(tracker, config).match("Dream.mp3", 999)
    assert result.method == "none"


def test_fuzzy_threshold_is_respected(make_config):
    strict = replace(_config(make_config), fuzzy_title_threshold=99.9)
    tracker = make_tracker([row(2, "Rubberbandz Poppin", length=165)])
    assert TrackerMatcher(tracker, strict).match("Rubberbandz Popin.mp3", 999).method == "none"


def test_duplicate_exact_titles_use_duration_or_need_review(make_config):
    config = _config(make_config)
    tracker = make_tracker([row(2, "Intro", length=30), row(3, "Intro", length=50)])
    matcher = TrackerMatcher(tracker, config)
    resolved = matcher.match("Intro.mp3", 50.6)
    assert resolved.method == "title" and resolved.row.row_number == 3
    review = matcher.match("Intro.mp3", None)
    assert review.method == "ambiguous"
    assert {candidate.row_number for candidate in review.candidates} == {2, 3}
    none_near = matcher.match("Intro.mp3", 90)
    assert none_near.method == "ambiguous"


def test_fuzzy_tie_uses_duration_only_when_it_isolates_one(make_config):
    config = _config(make_config)
    tracker = make_tracker([row(2, "Song Alpha", length=30), row(3, "Song Alphi", length=80)])
    matcher = TrackerMatcher(tracker, config)
    resolved = matcher.match("Song Alpho.mp3", 80.2)
    assert resolved.method == "fuzzy" and resolved.row.row_number == 3
    tie = matcher.match("Song Alpho.mp3", None)
    assert tie.method == "ambiguous"
    assert len(tie.candidates) == 2
    tie_with_duration = matcher.match("Song Alpho.mp3", 55)
    assert tie_with_duration.method == "ambiguous"


def test_length_is_the_last_fallback_with_tolerance(make_config):
    config = _config(make_config)
    tracker = make_tracker([row(2, "Foo", length=100), row(3, "Bar", length=50)])
    matcher = TrackerMatcher(tracker, config)
    result = matcher.match("Completely Unrelated.mp3", 51)
    assert result.method == "length" and result.row.row_number == 3
    assert matcher.match("Completely Unrelated.mp3", 102.9).row.row_number == 2
    assert matcher.match("Completely Unrelated.mp3", 103.1).method == "none"

    narrow = replace(_config(make_config), length_tolerance_seconds=0.5)
    assert TrackerMatcher(tracker, narrow).match("Completely Unrelated.mp3", 103).method == "none"


def test_length_fallback_ambiguity_and_missing_lengths(make_config):
    config = _config(make_config)
    tracker = make_tracker([row(2, "Foo", length=50), row(3, "Bar", length=49.5), row(4, "No Length")])
    matcher = TrackerMatcher(tracker, config)
    result = matcher.match("Mystery.mp3", 50)
    assert result.method == "ambiguous"
    assert {candidate.row_number for candidate in result.candidates} == {2, 3}
    assert matcher.match("Mystery.mp3", None).method == "none"
    assert matcher.match("Mystery.mp3", 500).method == "none"


def test_duplicate_original_filenames_need_review_unless_duration_helps(make_config):
    config = _config(make_config)
    tracker = make_tracker(
        [
            row(2, "One", original="same name", length=40),
            row(3, "Two", original="same name", length=60),
        ]
    )
    matcher = TrackerMatcher(tracker, config)
    assert matcher.match("Same Name.flac", None).method == "ambiguous"
    resolved = matcher.match("Same Name.flac", 60.3)
    assert resolved.method == "original_filename" and resolved.row.row_number == 3


def test_local_filename_producer_credit_and_embedded_alt_title(make_config):
    config = _config(make_config)
    gang = row(2, "Gang Lame", artist="OsamaSon", original="gang lame", length=114)
    coupe = replace(
        row(3, "Coupe", artist="Playboi Carti", length=203),
        aliases=["Jump Out The Coupe", "Make That Bitch Go", "JOTC"],
    )
    matcher = TrackerMatcher(make_tracker([gang, coupe]), config)

    result = matcher.match("lil o - gang lame prod swishrr.mp3", 115)
    assert result.method == "title" and result.row.title == "Gang Lame"
    assert matcher.match("CHE__FOR_NOTHING_PROD_JAYTRENCH__GINSENG.mp3", 99).method == "none"

    result = matcher.match("pbc uzi jotc.mp3", 203)
    assert result.method == "alias" and result.row.title == "Coupe"
    assert result.row.artist == "Playboi Carti" and "JOTC" in result.detail and result.score == 100.0


def test_weak_single_word_suffix_does_not_claim_an_ambiguous_match(make_config):
    config = _config(make_config)
    rows = [
        replace(row(2, "Bag", length=266), aliases=["Back"]),
        replace(row(3, "Back", length=None), aliases=["Back"]),
    ]
    result = TrackerMatcher(make_tracker(rows), config).match("THOUGHT_BACK.mp3", 194)
    assert result.row is None
    assert result.method == "none"
