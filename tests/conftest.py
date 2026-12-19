from __future__ import annotations

import csv
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
AUDIO_FIXTURES = ROOT / "tests" / "fixtures" / "audio"
COVER_FIXTURES = ROOT / "tests" / "fixtures" / "covers"

BASE_CONFIG = """\
# Base test configuration.
[app]
source = ""

[tracker]
header_row = 1
delimiter = "auto"
default_artist = "Main Artist"

[columns]
era = ["Era"]
title = ["Title"]
artist = ["Artist"]
original_filename = ["OG Filename"]
length = ["Length"]
features = ["Features"]

[parsing]
first_line_only = true
artist_prefix = ""
features_in_title = false
strip_title_symbols = true

[features]
placement = "title"
prefix = "feat. "
separator = ", "
last_separator = " & "
title_suffix = " ({features})"
artist_suffix = ", {names}"

[tag_rules]
title = "{title}{title_features}"
artist = "{artist}{artist_features}"
album = "{era} Sessions"
album_artist = "{artist}"

[matching]
length_tolerance_seconds = 3.0
fuzzy_title_threshold = 86.0

[tags]
clear_empty_fields = false
"""


@pytest.fixture
def make_config(tmp_path):
    def _make(text: str | None = None, *, directory: Path | None = None) -> Path:
        target = (directory or tmp_path) / "config.toml"
        target.write_text(text if text is not None else BASE_CONFIG, encoding="utf-8")
        return target

    return _make


@pytest.fixture
def write_csv(tmp_path):
    def _write(rows, *, headers=None, name: str = "tracker.csv") -> Path:
        target = tmp_path / name
        fieldnames = headers or ["Era", "Title", "Artist", "Features", "Length", "Notes"]
        with target.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
        return target

    return _write


@pytest.fixture
def copy_audio(tmp_path):
    def _copy(fixture_name: str, destination_name: str, folder: Path | None = None) -> Path:
        folder = folder or (tmp_path / "music")
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / destination_name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(AUDIO_FIXTURES / fixture_name, target)
        return target

    return _copy
