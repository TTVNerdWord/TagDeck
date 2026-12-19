from __future__ import annotations

import shutil

import pytest

from tagdeck.audio import read_audio_info, scan_audio_files, write_tags
from tagdeck.covers import load_cover
from tagdeck.errors import AudioError, CoverError

from .conftest import AUDIO_FIXTURES, COVER_FIXTURES

FORMATS = ["mp3", "flac", "m4a", "ogg", "opus", "wav", "aiff"]

ALL_VALUES = {
    "title": "Test Title (feat. Guest & Friend)",
    "artist": "Main Artist",
    "album": "Test Sessions",
    "album_artist": "Main Artist",
    "genre": "Electronic",
    "year": "2026",
    "track_number": "3",
    "track_total": "12",
    "disc_number": "1",
    "disc_total": "2",
    "comment": "A test comment",
    "composer": "A Writer",
}


@pytest.mark.parametrize("extension", FORMATS)
def test_read_write_and_replace_tags_and_cover_in_every_format(tmp_path, extension):
    target = tmp_path / f"sample.{extension}"
    shutil.copyfile(AUDIO_FIXTURES / f"sample.{extension}", target)
    jpg = load_cover(COVER_FIXTURES / "cover-a.jpg")
    png = load_cover(COVER_FIXTURES / "cover-b.png")

    before = read_audio_info(target)
    assert before.duration_seconds is not None and 3.8 < before.duration_seconds < 4.3
    assert before.cover_sha256 is None

    write_tags(target, ALL_VALUES, cover=jpg)
    info = read_audio_info(target)
    for key, value in ALL_VALUES.items():
        assert info.current_tags[key] == value, f"{extension}: {key}"
    assert info.cover_sha256 == jpg.sha256
    assert info.cover_mime == "image/jpeg"

    partial = {
        "title": "A New Title",
        "album": "",
        "track_number": "7",
        "track_total": "9",
        "disc_number": "2",
        "comment": "Updated comment",
    }
    write_tags(target, partial, cover=png)
    info = read_audio_info(target)
    assert info.current_tags["title"] == "A New Title"
    assert info.current_tags["album"] == ""
    assert info.current_tags["track_number"] == "7" and info.current_tags["track_total"] == "9"
    assert info.current_tags["disc_number"] == "2" and info.current_tags["disc_total"] == "2"
    assert info.current_tags["comment"] == "Updated comment"
    # Fields not present in this write are untouched.
    assert info.current_tags["artist"] == "Main Artist"
    assert info.current_tags["genre"] == "Electronic"
    assert info.current_tags["year"] == "2026"
    assert info.current_tags["composer"] == "A Writer"
    assert info.cover_sha256 == png.sha256 and info.cover_mime == "image/png"

    write_tags(target, {"artist": "", "genre": ""})
    info = read_audio_info(target)
    assert info.current_tags["artist"] == "" and info.current_tags["genre"] == ""
    assert info.current_tags["title"] == "A New Title"
    assert info.cover_sha256 == png.sha256


def test_cover_only_write_does_not_add_text_tags(tmp_path):
    target = tmp_path / "cover-only.mp3"
    shutil.copyfile(AUDIO_FIXTURES / "sample.mp3", target)
    cover = load_cover(COVER_FIXTURES / "cover-a.jpg")
    write_tags(target, {}, cover=cover)
    info = read_audio_info(target)
    assert info.cover_sha256 == cover.sha256
    assert all(value == "" for value in info.current_tags.values())


def test_invalid_track_number_does_not_write_the_file(tmp_path):
    target = tmp_path / "bad-track.mp3"
    shutil.copyfile(AUDIO_FIXTURES / "sample.mp3", target)
    before = target.read_bytes()
    with pytest.raises(AudioError, match="Track number"):
        write_tags(target, {"title": "Should Not Stick", "track_number": "not-a-number"})
    assert target.read_bytes() == before


def test_unreadable_audio_raises_audio_error(tmp_path):
    fake = tmp_path / "fake.mp3"
    fake.write_text("this is not audio", encoding="utf-8")
    with pytest.raises(AudioError):
        read_audio_info(fake)


def test_cover_validation_rejects_missing_and_non_image(tmp_path):
    with pytest.raises(CoverError, match="not found"):
        load_cover(tmp_path / "missing.jpg")
    text = tmp_path / "not-an-image.png"
    text.write_text("nope", encoding="utf-8")
    with pytest.raises(CoverError, match="JPG or PNG"):
        load_cover(text)


def test_scan_is_recursive_filtered_and_sorted(tmp_path):
    music = tmp_path / "music"
    (music / "B").mkdir(parents=True)
    (music / "A").mkdir()
    for relative in ["B/two.mp3", "A/three.FLAC", "A/one.txt", "zero.mp3", "._hidden.mp3"]:
        path = music / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    root, files = scan_audio_files(music, (".mp3", ".flac"))
    assert root == music.resolve()
    assert [path.relative_to(root).as_posix() for path in files] == ["zero.mp3", "A/three.FLAC", "B/two.mp3"]
    with pytest.raises(AudioError, match="not a folder"):
        scan_audio_files(music / "zero.mp3", (".mp3",))
