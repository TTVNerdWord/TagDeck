from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tagdeck.audio import CONVERTED_DIR_NAME, read_audio_info, scan_audio_files, write_tags
from tagdeck.conversion import convert_folder, find_ffmpeg
from tagdeck.covers import load_cover
from tagdeck.errors import ConversionError

from .conftest import AUDIO_FIXTURES, COVER_FIXTURES

EXTENSIONS = (".mp3", ".flac", ".m4a", ".ogg", ".opus", ".wav", ".aiff")
TAGS = {
    "title": "Converted Song (feat. Guest)",
    "artist": "Artist One",
    "album": "Unreleased",
    "album_artist": "Artist One",
    "genre": "Pop",
    "year": "2026",
    "track_number": "2",
    "track_total": "9",
    "comment": "keep me",
    "composer": "Writer",
}


def test_find_ffmpeg_and_scan_skip_constant():
    ffmpeg = find_ffmpeg()
    assert Path(ffmpeg).is_file()
    assert CONVERTED_DIR_NAME == "TagDeck Converted"


def test_convert_all_to_mp3_preserves_tags_cover_and_originals(tmp_path, copy_audio):
    music = tmp_path / "music"
    cover = load_cover(COVER_FIXTURES / "cover-a.jpg")
    flac = copy_audio("sample.flac", "song.flac", music)
    write_tags(flac, TAGS, cover=cover)
    copy_audio("sample.mp3", "already.mp3", music)
    same_flac = copy_audio("sample.flac", "same.flac", music)
    write_tags(same_flac, {"title": "Same FLAC"})
    same_wav = copy_audio("sample.wav", "same.wav", music)
    write_tags(same_wav, {"title": "Same WAV"})
    broken = music / "broken.ogg"
    broken.write_text("not audio", encoding="utf-8")
    original_bytes = flac.read_bytes()

    events = []
    result = convert_folder(
        music, "mp3", EXTENSIONS, progress=lambda done, total, relative, status: events.append((done, total, relative, status))
    )
    assert result["target"] == "mp3" and result["quality"] == "320 kbps"
    assert result["summary"] == {"total": 5, "converted": 3, "copied": 1, "failed": 1}
    assert len(events) == 5
    output = Path(result["output_dir"])
    assert output == music.resolve() / "TagDeck Converted" / "MP3"
    assert (output / "song.mp3").is_file()
    assert (output / "already.mp3").is_file()
    assert (output / "same.mp3").is_file() and (output / "same (2).mp3").is_file()
    assert not (output / "broken.mp3").exists()
    by_relative = {item["relative_path"]: item for item in result["results"]}
    assert by_relative["broken.ogg"]["status"] == "failed" and by_relative["broken.ogg"]["error"]
    assert by_relative["already.mp3"]["status"] == "copied"

    converted = read_audio_info(output / "song.mp3")
    for key, value in TAGS.items():
        assert converted.current_tags[key] == value
    assert converted.cover_sha256 == cover.sha256 and converted.cover_mime == cover.mime
    assert converted.kind == "id3"
    assert 3.8 < converted.duration_seconds < 4.4
    assert (output / "already.mp3").read_bytes() == (music / "already.mp3").read_bytes()
    assert "Same FLAC" in read_audio_info(output / "same.mp3").current_tags["title"]
    assert "Same WAV" in read_audio_info(output / "same (2).mp3").current_tags["title"]
    # Originals are untouched.
    assert flac.read_bytes() == original_bytes
    assert broken.is_file()
    # Re-scanning the folder must not treat generated copies as library tracks.
    _, scanned = scan_audio_files(music, EXTENSIONS)
    assert all(CONVERTED_DIR_NAME not in path.parts for path in scanned)


def test_convert_to_m4a_and_rerun_overwrites_same_output(tmp_path, copy_audio):
    music = tmp_path / "music"
    cover = load_cover(COVER_FIXTURES / "cover-b.png")
    source = copy_audio("sample.flac", "track.flac", music)
    write_tags(source, TAGS, cover=cover)
    first = convert_folder(music, "m4a", EXTENSIONS)
    assert first["summary"] == {"total": 1, "converted": 1, "copied": 0, "failed": 0}
    output = Path(first["results"][0]["output_path"])
    info = read_audio_info(output)
    assert info.kind == "mp4"
    for key, value in TAGS.items():
        assert info.current_tags[key] == value
    assert info.cover_sha256 == cover.sha256 and info.cover_mime == cover.mime
    assert 3.7 < info.duration_seconds < 4.5
    assert first["quality"] == "AAC 256 kbps"

    second = convert_folder(music, "m4a", EXTENSIONS)
    assert Path(second["results"][0]["output_path"]) == output
    assert sorted(p.name for p in output.parent.iterdir()) == ["track.m4a"]


def test_convert_rejects_bad_target_and_empty_folder(tmp_path):
    with pytest.raises(ConversionError, match="Choose MP3 or M4A"):
        convert_folder(tmp_path, "ogg", EXTENSIONS)
    with pytest.raises(ConversionError, match="No supported audio files"):
        convert_folder(tmp_path, "mp3", EXTENSIONS)


def test_convert_drops_redundant_wrapper_folder_from_output(tmp_path, copy_audio):
    music = tmp_path / "to tagatha"
    wrapper = music / "to tagatha"
    copy_audio("sample.flac", "song.flac", wrapper)
    copy_audio("sample.mp3", "already.mp3", wrapper)
    nested = wrapper / "disc two"
    nested.mkdir()
    copy_audio("sample.m4a", "other.m4a", nested)

    result = convert_folder(music, "mp3", EXTENSIONS)

    output = Path(result["output_dir"])
    assert output == music.resolve() / "TagDeck Converted" / "MP3"
    assert (output / "song.mp3").is_file()
    assert (output / "already.mp3").is_file()
    assert (output / "disc two" / "other.mp3").is_file()
    assert not (output / "to tagatha").exists()
    assert {item["output_relative_path"] for item in result["results"]} == {
        "TagDeck Converted/MP3/song.mp3",
        "TagDeck Converted/MP3/already.mp3",
        "TagDeck Converted/MP3/disc two/other.mp3",
    }


def test_convert_from_an_existing_output_uses_its_format_folders(tmp_path, copy_audio):
    music = tmp_path / "music"
    source = copy_audio("sample.flac", "song.flac", music)
    mp3_output = Path(convert_folder(music, "mp3", EXTENSIONS)["output_dir"])
    converted_mp3 = mp3_output / "song.mp3"

    m4a = convert_folder(mp3_output, "m4a", EXTENSIONS)

    assert Path(m4a["output_dir"]) == music.resolve() / "TagDeck Converted" / "M4A"
    assert Path(m4a["results"][0]["output_path"]) == music.resolve() / "TagDeck Converted" / "M4A" / "song.m4a"
    assert converted_mp3.is_file() and source.is_file()

    with pytest.raises(ConversionError, match="already in TagDeck's MP3 output folder"):
        convert_folder(mp3_output, "mp3", EXTENSIONS)
