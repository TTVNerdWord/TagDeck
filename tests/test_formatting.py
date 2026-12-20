from __future__ import annotations

from dataclasses import replace

from tagdeck.config import load_config
from tagdeck.formatting import render_tag_values, strip_version_markers, year_from_era
from tagdeck.models import TrackerRow
from tagdeck.paths import project_root

from .conftest import BASE_CONFIG
from tagdeck.config import parse_config


def make_row(title, *, features="", feature_note="", era="A Great Chaos"):
    return TrackerRow(
        row_number=241,
        title=title,
        artist="Ken Carson",
        features=features,
        era=era,
        feature_note=feature_note,
        feature_names=features.split(" & ") if features else [],
        fields={
            "title": title,
            "artist": "Ken Carson",
            "features": features,
            "era": era,
        },
    )


def test_version_marker_stripping_keeps_real_title_text():
    assert strip_version_markers("Dream [V2]") == "Dream"
    assert strip_version_markers("Dream (Version 2)") == "Dream"
    assert strip_version_markers("Rock N Roll (Remix) [V1-V3]") == "Rock N Roll (Remix)"
    assert strip_version_markers("AQUAFINA V2") == "AQUAFINA"
    assert strip_version_markers("Where TF + Fighting Demons [V5]") == "Where TF + Fighting Demons"
    assert strip_version_markers("Rock N Roll Remix") == "Rock N Roll Remix"


def test_default_config_matches_the_reference_tag_layout():
    config = load_config(project_root() / "config.toml")
    row = make_row("Jus Sayin'", features="Destroy Lonely", feature_note="(with Destroy Lonely)")
    values = render_tag_values(row, config)
    assert values == {
        "title": "Jus Sayin' (feat. Destroy Lonely)",
        "artist": "Ken Carson",
        "album": "Unreleased",
        "album_artist": "Ken Carson",
    }


def test_versions_are_omitted_by_default_and_kept_when_enabled():
    config = load_config(project_root() / "config.toml")
    row = make_row("Dream [V2]", features="Guest", feature_note="(with Guest)")
    assert render_tag_values(row, config)["title"] == "Dream (feat. Guest)"
    with_versions = replace(config, parsing=replace(config.parsing, versions_in_title=True))
    assert render_tag_values(row, with_versions)["title"] == "Dream [V2] (feat. Guest)"


def test_tracker_wording_mode_preserves_with_or_feat_text():
    config = parse_config(
        BASE_CONFIG.replace('placement = "title"', 'placement = "tracker"')
    )
    with_note = make_row("Rubberbandz Poppin", features="SheLovesMeechie", feature_note="(with SheLovesMeechie)")
    values = render_tag_values(with_note, config)
    assert values["title"] == "Rubberbandz Poppin (with SheLovesMeechie)"
    # A features-only tracker (no inline wording) falls back to the configured suffix.
    no_note = make_row("Song", features="Guest", feature_note="")
    assert render_tag_values(no_note, config)["title"] == "Song (feat. Guest)"


def test_artist_feature_placement_leaves_title_plain():
    config = parse_config(
        BASE_CONFIG.replace('placement = "title"', 'placement = "artist"').replace(
            'album = "{era} Sessions"', 'album = "Unreleased"'
        )
    )
    row = make_row("Jus Sayin'", features="Destroy Lonely", feature_note="(with Destroy Lonely)")
    values = render_tag_values(row, config)
    assert values["title"] == "Jus Sayin'"
    assert values["artist"] == "Ken Carson, Destroy Lonely"
    assert values["album_artist"] == "Ken Carson"
    assert values["album"] == "Unreleased"

    many = make_row("Song", features="Guest One & Guest Two & Guest Three")
    assert render_tag_values(many, config)["artist"] == "Ken Carson, Guest One, Guest Two, Guest Three"


def test_year_is_filled_from_the_era_when_no_year_rule_exists():
    config = parse_config(BASE_CONFIG)
    row = make_row("Song", era="DONDA 2 (2025)")
    assert render_tag_values(row, config)["year"] == "2025"

    explicit = make_row("Song", era="2017-2018")
    assert year_from_era(explicit.era) == "2017"
    assert render_tag_values(explicit, config)["year"] == "2017"
    assert "year" not in render_tag_values(make_row("Song", era="A Great Chaos"), config)

    mapped = make_row("Song", era="2017")
    mapped.fields["year"] = "1999"
    assert render_tag_values(mapped, config)["year"] == "1999"
