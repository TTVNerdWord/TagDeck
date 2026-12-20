from __future__ import annotations

import pytest

from tagdeck.config import (
    ALBUM_MODE_TEMPLATES,
    ConfigError,
    load_config,
    parse_config,
    resolve_column,
    update_config_settings,
)
from tagdeck.paths import project_root

from .conftest import BASE_CONFIG, COVER_FIXTURES


def test_project_config_loads():
    config = load_config(project_root() / "config.toml")
    assert config.tag_rules["album"] == ALBUM_MODE_TEMPLATES["unreleased"]
    assert config.tag_rules["title"] == "{title}{title_features}"
    assert config.features.placement == "title"
    assert config.parsing.versions_in_title is False
    assert config.length_tolerance_seconds == 3.0
    assert "title" in config.columns and "original_filename" in config.columns
    assert "mp3" in " ".join(config.extensions)


def test_unknown_placeholder_is_a_clear_config_error():
    broken = BASE_CONFIG.replace("{title}{title_features}", "{title}{typo}")
    with pytest.raises(ConfigError, match="unknown placeholder"):
        parse_config(broken)


def test_invalid_feature_placement_and_boolean_types():
    with pytest.raises(ConfigError, match="placement"):
        parse_config(BASE_CONFIG.replace('placement = "title"', 'placement = "elsewhere"'))
    with pytest.raises(ConfigError, match="must be true or false"):
        parse_config(BASE_CONFIG.replace("clear_empty_fields = false", "clear_empty_fields = 1"))
    with pytest.raises(ConfigError, match="header_row"):
        parse_config(BASE_CONFIG.replace("header_row = 1", "header_row = 0"))


def test_column_resolution_exact_wildcard_and_extractor():
    spec = parse_config(BASE_CONFIG.replace('era = ["Era"]', 'era = ["Era*"]')).columns["era"]
    headers = ["Era 1 OG Files\n8 Full", "Name", "Notes"]
    resolved = resolve_column(headers, spec, "era")
    assert resolved is not None and resolved.index == 0
    assert resolved.pattern is None

    extract_spec = parse_config(
        BASE_CONFIG.replace(
            'original_filename = ["OG Filename"]',
            """original_filename = [
  { column = "Notes", pattern = '(?im)^\\s*OG Filename\\s*:\\s*(.+?)\\s*$' },
  "OG Filename",
]""",
        )
    ).columns["original_filename"]
    extracted = resolve_column(["Era", "Title", "Notes"], extract_spec, "original_filename")
    assert extracted is not None and extracted.index == 2 and "OG Filename" in (extracted.pattern or "")


def test_ambiguous_wildcard_is_rejected():
    config = parse_config(BASE_CONFIG.replace('era = ["Era"]', 'era = ["E*"]'))
    with pytest.raises(ConfigError, match="more than one header"):
        resolve_column(["Era A", "Era B", "Title"], config.columns["era"], "era")


def test_update_settings_preserves_file_and_updates_tagging(tmp_path, make_config):
    path = make_config(BASE_CONFIG + "\n# keep this trailing comment\n")
    cover = str(COVER_FIXTURES / "cover-a.jpg")
    parsed = update_config_settings(
        path,
        length_tolerance_seconds=4.5,
        fuzzy_title_threshold=91.0,
        clear_empty_fields=True,
        feature_placement="artist",
        album_template="Unreleased",
        covers={"Teen X": cover},
    )
    assert parsed.length_tolerance_seconds == 4.5
    assert parsed.fuzzy_title_threshold == 91.0
    assert parsed.clear_empty_fields is True
    assert parsed.features.placement == "artist"
    assert parsed.tag_rules["album"] == "Unreleased"
    assert parsed.covers == {"Teen X": cover}
    text = path.read_text(encoding="utf-8")
    assert "# Base test configuration." in text
    assert "# keep this trailing comment" in text

    # Replacing covers with an empty mapping removes previously assigned entries.
    parsed = update_config_settings(path, covers={})
    assert parsed.covers == {}
    assert "# Base test configuration." in path.read_text(encoding="utf-8")


def test_album_era_and_artistgrid_source_are_config_driven(make_config):
    path = make_config(
        BASE_CONFIG
        + '\n[artistgrid]\ndirectory_url = "https://mirror.example.test/artists.csv"\n'
    )
    config = load_config(path)
    assert ALBUM_MODE_TEMPLATES["era"] == "{era}"
    assert config.artistgrid_directory_url == "https://mirror.example.test/artists.csv"

    with pytest.raises(ConfigError, match="http"):
        parse_config(
            BASE_CONFIG
            + '\n[artistgrid]\ndirectory_url = "not-a-url"\n'
        )


def test_invalid_update_does_not_write_file(tmp_path, make_config):
    path = make_config()
    before = path.read_text(encoding="utf-8")
    with pytest.raises(ConfigError, match="unknown placeholder"):
        update_config_settings(path, album_template="{unknown}")
    assert path.read_text(encoding="utf-8") == before


def test_era_heading_ignore_patterns_are_validated():
    profile = parse_config(BASE_CONFIG.replace(
        'delimiter = "auto"',
        'delimiter = "auto"\nera_heading_ignore = ["(?i)\\\\bsessions?\\\\b"]',
    ))
    assert profile.era_heading_ignore == (r"(?i)\bsessions?\b",)
    with pytest.raises(ConfigError, match="regular expression"):
        parse_config(BASE_CONFIG.replace(
            'delimiter = "auto"',
            'delimiter = "auto"\nera_heading_ignore = ["("]',
        ))
