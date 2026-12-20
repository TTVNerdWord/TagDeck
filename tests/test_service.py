from __future__ import annotations

import json
import os
import shutil
import zipfile
from pathlib import Path

import pytest

from tagdeck.audio import read_audio_info
from tagdeck.config import ConfigError
from tagdeck.covers import load_cover
from tagdeck.errors import ConversionError, CoverError, PreviewError, SendError
from tagdeck.service import TagDeckService

from .conftest import COVER_FIXTURES

HEADERS = ["Era", "Title", "Artist", "Features", "Length", "Notes", "OG Filename"]
TRACKS = [
    {
        "Era": "Before Boy Barbie",
        "Title": "Dream [V1]",
        "Artist": "Ken Carson",
        "Features": "",
        "Length": "10:00",
        "Notes": "",
        "OG Filename": "Ken Car$on - Dream_1",
    },
    {
        "Era": "Before Boy Barbie",
        "Title": "Dream [V2]",
        "Artist": "Ken Carson",
        "Features": "",
        "Length": "10:05",
        "Notes": "",
        "OG Filename": "Ken Car$on - Dream_2",
    },
    {
        "Era": "Before Boy Barbie",
        "Title": "All Season [V1]",
        "Artist": "Ken Carson",
        "Features": "Warhol.SS",
        "Length": "10:10",
        "Notes": "",
        "OG Filename": "",
    },
    {"Era": "X", "Title": "Twin Song", "Artist": "Ken Carson", "Features": "", "Length": "N/A", "Notes": "", "OG Filename": ""},
    {"Era": "A Great Chaos", "Title": "Twin Song", "Artist": "Ken Carson", "Features": "", "Length": "N/A", "Notes": "", "OG Filename": ""},
    {"Era": "Teen X", "Title": "Manual Target", "Artist": "Other Artist", "Features": "Guest", "Length": "N/A", "Notes": "", "OG Filename": ""},
]


@pytest.fixture
def workspace(tmp_path, make_config, write_csv, copy_audio):
    config_path = make_config()
    music = tmp_path / "music"
    csv_path = write_csv(TRACKS, headers=HEADERS)
    copy_audio("sample.mp3", "Ken Car$on - Dream_2.mp3", music)
    copy_audio("sample.flac", "All Season V1.flac", music)
    copy_audio("sample.ogg", "Twin Song.ogg", music)
    copy_audio("sample.m4a", "Completely Unrelated.m4a", music)
    copy_audio("sample.wav", "Nope.wav", music)
    data_dir = tmp_path / "data"
    service = TagDeckService(config_path, data_dir)
    service.update_settings(
        covers={
            "Before Boy Barbie": str(COVER_FIXTURES / "cover-a.jpg"),
            "Teen X": str(COVER_FIXTURES / "cover-b.png"),
        }
    )
    return {
        "service": service,
        "config": config_path,
        "music": music,
        "csv": csv_path,
        "data": data_dir,
    }


def by_name(preview):
    return {row["filename"]: row for row in preview["rows"]}


def test_preview_matches_and_writes_selected_files(workspace):
    service = workspace["service"]
    preview = service.build_preview(str(workspace["music"]), str(workspace["csv"]))
    rows = by_name(preview)

    dream = rows["Ken Car$on - Dream_2.mp3"]
    all_season = rows["All Season V1.flac"]
    ambiguous = rows["Twin Song.ogg"]
    unrelated = rows["Completely Unrelated.m4a"]
    no_match = rows["Nope.wav"]

    assert dream["match"]["method"] == "original_filename"
    assert dream["match"]["candidates"] == []
    assert dream["display_title"] == "Dream"
    assert dream["tracker"]["title"] == "Dream [V2]"
    assert dream["display_era"] == "Before Boy Barbie Sessions"
    assert dream["cover"]["assigned"] and dream["cover"]["changed"]
    assert dream["selectable"] and dream["selected"]
    assert {change["key"] for change in dream["changes"]} == {
        "title", "artist", "album", "album_artist", "__cover__",
    }

    assert all_season["match"]["method"] == "title"
    assert all_season["display_title"] == "All Season (feat. Warhol.SS)"
    assert all_season["selectable"]

    assert ambiguous["match"]["method"] == "ambiguous"
    assert not ambiguous["selectable"]
    assert {c["row_number"] for c in ambiguous["match"]["candidates"]} == {5, 6}

    assert unrelated["match"]["method"] == "none"
    assert no_match["match"]["method"] == "none"
    assert not unrelated["selectable"] and not no_match["selectable"]

    assert preview["stats"] == {
        "scanned": 5,
        "matched": 2,
        "ready": 2,
        "up_to_date": 0,
        "review": 1,
        "unmatched": 2,
        "fields_ready": 10,
    }
    assert preview["tracker"]["row_count"] == 6
    assert "Before Boy Barbie" in preview["eras"] and "Teen X" in preview["eras"]

    old_preview_id = preview["preview_id"]
    result = service.apply(old_preview_id, [dream["id"], all_season["id"]])
    assert result["ok"] is True
    assert result["summary"] == {"selected": 2, "updated": 2, "failed": 0, "fields_written": 10}
    assert all(item["ok"] for item in result["results"])
    assert result["report_path"] and os.path.isfile(result["report_path"])
    report = json.loads(open(result["report_path"], encoding="utf-8").read())
    assert report["summary"]["updated"] == 2
    assert len(report["rows"]) == 2

    dream_info = read_audio_info(workspace["music"] / dream["filename"])
    assert dream_info.current_tags["title"] == "Dream"
    assert dream_info.current_tags["artist"] == "Ken Carson"
    assert dream_info.current_tags["album"] == "Before Boy Barbie Sessions"
    assert dream_info.current_tags["album_artist"] == "Ken Carson"
    cover_a = (COVER_FIXTURES / "cover-a.jpg").read_bytes()
    import hashlib
    assert dream_info.cover_sha256 == hashlib.sha256(cover_a).hexdigest()
    assert dream_info.cover_mime == "image/jpeg"

    all_info = read_audio_info(workspace["music"] / all_season["filename"])
    assert all_info.current_tags["title"] == "All Season (feat. Warhol.SS)"
    assert all_info.current_tags["album"] == "Before Boy Barbie Sessions"
    assert all_info.cover_sha256 == hashlib.sha256(cover_a).hexdigest()

    refreshed = result["preview"]
    refreshed_rows = by_name(refreshed)
    assert refreshed_rows[dream["filename"]]["up_to_date"]
    assert refreshed_rows[dream["filename"]]["changes"] == []
    assert not refreshed_rows[dream["filename"]]["cover"]["changed"]
    assert refreshed_rows[dream["filename"]]["cover"]["assigned"]
    assert refreshed["stats"]["ready"] == 0
    assert refreshed["stats"]["up_to_date"] == 2
    assert not refreshed_rows[dream["filename"]]["selectable"]

    with pytest.raises(PreviewError, match="out of date"):
        service.apply(old_preview_id, [dream["id"]])


def test_settings_change_features_album_and_clear_behavior(workspace):
    service = workspace["service"]
    folder = str(workspace["music"])
    source = str(workspace["csv"])
    first = service.build_preview(folder, source)
    rows = by_name(first)
    service.apply(
        first["preview_id"],
        [rows["Ken Car$on - Dream_2.mp3"]["id"], rows["All Season V1.flac"]["id"]],
    )

    meta = service.update_settings(feature_placement="artist", album_mode="unreleased", clear_empty_fields=False)
    assert meta["feature_placement"] == "artist"
    assert meta["album_mode"] == "unreleased"
    second = service.build_preview(folder, source)
    second_rows = by_name(second)
    all_season = second_rows["All Season V1.flac"]
    assert all_season["selectable"]
    assert all_season["display_title"] == "All Season"
    assert all_season["display_artist"] == "Ken Carson, Warhol.SS"
    assert all_season["display_era"] == "Unreleased"
    changes = {change["key"]: change for change in all_season["changes"]}
    assert set(changes) == {"title", "artist", "album"}
    assert changes["album"]["old"] == "Before Boy Barbie Sessions"
    assert changes["album"]["new"] == "Unreleased"

    dream = second_rows["Ken Car$on - Dream_2.mp3"]
    assert {change["key"] for change in dream["changes"]} == {"album"}
    service.apply(second["preview_id"], [all_season["id"], dream["id"]])
    info = read_audio_info(workspace["music"] / "All Season V1.flac")
    assert info.current_tags["title"] == "All Season"
    assert info.current_tags["artist"] == "Ken Carson, Warhol.SS"
    assert info.current_tags["album"] == "Unreleased"
    assert info.current_tags["album_artist"] == "Ken Carson"
    # The generated cover for Before Boy Barbie remains the same assigned image.
    assert info.cover_sha256 is not None

    # Year mode with no mapped year: blank album is skipped while clear_empty is off.
    service.update_settings(album_mode="year", clear_empty_fields=False)
    third = service.build_preview(folder, source)
    all_season = by_name(third)["All Season V1.flac"]
    assert "album" not in {change["key"] for change in all_season["changes"]}
    assert all_season["up_to_date"] and not all_season["selectable"]

    service.update_settings(clear_empty_fields=True)
    fourth = service.build_preview(folder, source)
    all_season = by_name(fourth)["All Season V1.flac"]
    album_change = next(change for change in all_season["changes"] if change["key"] == "album")
    assert album_change["action"] == "clear"
    assert album_change["old"] == "Unreleased" and album_change["new"] == ""
    result = service.apply(fourth["preview_id"], [all_season["id"]])
    assert result["summary"]["updated"] == 1
    assert read_audio_info(workspace["music"] / "All Season V1.flac").current_tags["album"] == ""


def test_album_mode_can_be_the_exact_tracker_era(workspace):
    service = workspace["service"]
    folder = str(workspace["music"])
    source = str(workspace["csv"])
    meta = service.update_settings(album_mode="era")
    assert meta["album_mode"] == "era"
    assert meta["tag_rules"]["album"] == "{era}"

    preview = service.build_preview(folder, source)
    row = by_name(preview)["All Season V1.flac"]
    assert row["tracker"]["era"] == "Before Boy Barbie"
    assert row["display_era"] == row["tracker"]["era"]
    album_change = next(change for change in row["changes"] if change["key"] == "album")
    assert album_change["new"] == "Before Boy Barbie"

    applied = service.apply(preview["preview_id"], [row["id"]])
    assert applied["summary"]["updated"] == 1
    info = read_audio_info(workspace["music"] / "All Season V1.flac")
    assert info.current_tags["album"] == "Before Boy Barbie"


def test_album_label_can_be_a_typed_template(workspace):
    service = workspace["service"]
    template = "{artist} — {era}"
    meta = service.update_settings(album_template=template)
    assert meta["album_template"] == template
    assert meta["album_mode"] == "custom"
    assert meta["tag_rules"]["album"] == template

    preview = service.build_preview(str(workspace["music"]), str(workspace["csv"]))
    row = by_name(preview)["All Season V1.flac"]
    assert row["display_era"] == "Ken Carson — Before Boy Barbie"
    change = next(change for change in row["changes"] if change["key"] == "album")
    assert change["new"] == "Ken Carson — Before Boy Barbie"

    with pytest.raises(ConfigError, match="empty"):
        service.update_settings(album_template="   ")
    with pytest.raises(ConfigError, match="unknown placeholder"):
        service.update_settings(album_template="{era} {not_a_field}")
    assert service.meta()["album_template"] == template


def test_versions_in_title_are_optional(workspace):
    service = workspace["service"]
    folder = str(workspace["music"])
    source = str(workspace["csv"])
    default_preview = service.build_preview(folder, source)
    original_rows = by_name(default_preview)
    assert original_rows["Ken Car$on - Dream_2.mp3"]["display_title"] == "Dream"
    assert original_rows["Ken Car$on - Dream_2.mp3"]["tracker"]["title"] == "Dream [V2]"
    assert original_rows["All Season V1.flac"]["display_title"] == "All Season (feat. Warhol.SS)"

    meta = service.update_settings(versions_in_title=True)
    assert meta["versions_in_title"] is True
    with_versions = service.build_preview(folder, source)
    rows = by_name(with_versions)
    assert rows["Ken Car$on - Dream_2.mp3"]["display_title"] == "Dream [V2]"
    assert rows["All Season V1.flac"]["display_title"] == "All Season [V1] (feat. Warhol.SS)"
    assert rows["Ken Car$on - Dream_2.mp3"]["match"]["method"] == "original_filename"

    meta = service.update_settings(versions_in_title=False)
    assert meta["versions_in_title"] is False
    assert by_name(service.build_preview(folder, source))["Ken Car$on - Dream_2.mp3"]["display_title"] == "Dream"


def test_manual_search_and_assignment_skip_or_override(workspace):
    service = workspace["service"]
    preview = service.build_preview(str(workspace["music"]), str(workspace["csv"]))
    preview_id = preview["preview_id"]
    rows = by_name(preview)
    unrelated = rows["Completely Unrelated.m4a"]
    ambiguous = rows["Twin Song.ogg"]

    assert service.search_tracker(preview_id, "") == []
    found = service.search_tracker(preview_id, "dream_2")
    assert found and found[0]["row_number"] == 3 and found[0]["title"] == "Dream [V2]"
    found = service.search_tracker(preview_id, "manual target")
    assert found and found[0]["row_number"] == 7 and found[0]["artist"] == "Other Artist"
    found = service.search_tracker(preview_id, "Guest Teen X")
    assert found and any(item["row_number"] == 7 for item in found)
    with pytest.raises(PreviewError):
        service.search_tracker("not-the-id", "dream")

    manual = service.manual_match(preview_id, unrelated["id"], 7)
    manual_rows = by_name(manual)
    chosen = manual_rows[unrelated["id"]]
    assert chosen["match"]["method"] == "manual"
    assert chosen["selectable"] and chosen["selected"]
    assert chosen["display_title"] == "Manual Target (feat. Guest)"
    assert chosen["display_artist"] == "Other Artist"
    assert chosen["display_era"] == "Teen X Sessions"
    assert chosen["cover"]["filename"] == "cover-b.png"
    assert chosen["tracker"]["row_number"] == 7
    assert manual["stats"]["ready"] == 3 and manual["stats"]["unmatched"] == 1

    # Manual choices survive the preview refresh after writing.
    result = service.apply(manual["preview_id"], [chosen["id"]])
    assert result["summary"]["updated"] == 1
    refreshed = by_name(result["preview"])[chosen["id"]]
    assert refreshed["match"]["method"] == "manual"
    assert refreshed["up_to_date"]
    info = read_audio_info(workspace["music"] / unrelated["filename"])
    assert info.current_tags["title"] == "Manual Target (feat. Guest)"
    assert info.current_tags["artist"] == "Other Artist"
    assert info.current_tags["album"] == "Teen X Sessions"
    from tagdeck.covers import load_cover
    assert info.cover_sha256 == load_cover(COVER_FIXTURES / "cover-b.png").sha256

    # Clearing the override returns the file to automatic matching, which fails.
    restored = service.manual_match(result["preview"]["preview_id"], chosen["id"], None)
    restored_row = by_name(restored)[chosen["id"]]
    assert restored_row["match"]["method"] == "none"
    assert not restored_row["selectable"]

    # An ambiguous row can be resolved by hand, then restored.
    preview2 = service.build_preview(str(workspace["music"]), str(workspace["csv"]))
    row2 = by_name(preview2)[ambiguous["filename"]]
    assert row2["match"]["method"] == "ambiguous"
    assigned = service.manual_match(preview2["preview_id"], row2["id"], 6)
    assigned_row = by_name(assigned)[row2["id"]]
    assert assigned_row["match"]["method"] == "manual"
    assert assigned_row["tracker"]["title"] == "Twin Song" and assigned_row["tracker"]["era"] == "A Great Chaos"
    assert assigned_row["display_era"] == "A Great Chaos Sessions"
    assert assigned_row["selectable"]
    again = service.manual_match(assigned["preview_id"], row2["id"], None)
    assert by_name(again)[row2["id"]]["match"]["method"] == "ambiguous"

    with pytest.raises(PreviewError, match="not available"):
        service.manual_match(again["preview_id"], row2["id"], 99999)
    with pytest.raises(PreviewError, match="not part"):
        service.manual_match(again["preview_id"], "no-such-file.mp3", 2)


def test_file_changed_after_preview_is_not_written(workspace):
    service = workspace["service"]
    preview = service.build_preview(str(workspace["music"]), str(workspace["csv"]))
    dream = by_name(preview)["Ken Car$on - Dream_2.mp3"]
    target = workspace["music"] / dream["filename"]
    original_bytes = target.read_bytes()
    stat = target.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))

    result = service.apply(preview["preview_id"], [dream["id"]])
    assert result["summary"] == {"selected": 1, "updated": 0, "failed": 1, "fields_written": 0}
    assert result["results"][0]["ok"] is False
    assert "changed since this preview" in result["results"][0]["error"]
    assert target.read_bytes() == original_bytes
    # The failed row is still in the rebuilt preview, ready to retry.
    refreshed = by_name(result["preview"])[dream["filename"]]
    assert refreshed["selectable"] and refreshed["match"]["method"] == "original_filename"


def test_unreadable_audio_is_skipped_with_warning(workspace):
    broken = workspace["music"] / "broken.mp3"
    broken.write_text("not really audio", encoding="utf-8")
    preview = workspace["service"].build_preview(str(workspace["music"]), str(workspace["csv"]))
    assert preview["stats"]["scanned"] == 5
    assert "broken.mp3" not in by_name(preview)
    assert any("Skipped broken.mp3" in warning for warning in preview["warnings"])


def test_missing_saved_cover_is_skipped_with_warning(workspace):
    copied_cover = workspace["music"].parent / "move-me.jpg"
    shutil.copyfile(COVER_FIXTURES / "cover-a.jpg", copied_cover)
    workspace["service"].update_settings(covers={"Before Boy Barbie": str(copied_cover)})
    copied_cover.unlink()

    preview = workspace["service"].build_preview(str(workspace["music"]), str(workspace["csv"]))

    assert preview["rows"]
    assert any("Cover skipped for era 'Before Boy Barbie'" in warning for warning in preview["warnings"])
    dream = by_name(preview)["Ken Car$on - Dream_2.mp3"]
    assert dream["cover"]["assigned"] is False and dream["selectable"]


def test_state_and_config_errors(workspace):
    service = workspace["service"]
    valid_config_text = workspace["config"].read_text(encoding="utf-8")
    preview = service.build_preview(str(workspace["music"]), str(workspace["csv"]))
    assert preview["rows"]
    second = TagDeckService(workspace["config"], workspace["data"])
    boot = second.bootstrap()
    assert boot["ok"] is True
    assert boot["folder"] == str(workspace["music"].resolve())
    assert boot["auto_preview"] is True
    assert "Before Boy Barbie" in boot["eras"] and "Teen X" in boot["eras"]

    with pytest.raises(ConfigError, match="Length tolerance"):
        service.update_settings(length_tolerance_seconds=100)
    with pytest.raises(ConfigError, match="Fuzzy title"):
        service.update_settings(fuzzy_title_threshold=-1)
    with pytest.raises(ConfigError, match="Album mode"):
        service.update_settings(album_mode="custom")
    with pytest.raises(ConfigError, match="Cover for era"):
        service.update_settings(covers={"Before Boy Barbie": str(COVER_FIXTURES / "missing.jpg")})

    workspace["config"].write_text("[broken", encoding="utf-8")
    with pytest.raises(ConfigError):
        service.reload_config()
    assert service.bootstrap()["ok"] is False
    workspace["config"].write_text(valid_config_text, encoding="utf-8")
    service.reload_config()
    assert service.bootstrap()["ok"] is True


def test_preview_can_report_empty_folder_and_no_match_warning(workspace):
    empty = workspace["music"] / "empty"
    empty.mkdir()
    preview = workspace["service"].build_preview(str(empty), str(workspace["csv"]))
    assert preview["rows"] == []
    assert preview["stats"]["scanned"] == 0
    assert preview["warnings"] and "No supported audio files" in preview["warnings"][0]


def test_theme_is_persisted_in_state(tmp_path, make_config):
    config = make_config()
    service = TagDeckService(config, tmp_path / "data")
    assert service.bootstrap()["theme"] == "light"
    service.set_theme("dark")
    reopened = TagDeckService(config, tmp_path / "data")
    assert reopened.bootstrap()["theme"] == "dark"
    assert reopened.set_theme("light") == "light"
    with pytest.raises(ConfigError, match="Theme"):
        reopened.set_theme("sepia")


def test_app_folders_are_created_without_prefilling_the_folder_bar(tmp_path, make_config):
    config = make_config()
    service = TagDeckService(config, tmp_path / "data")
    boot = service.bootstrap()

    music_dir = tmp_path / "data" / "Music"
    covers_dir = tmp_path / "data" / "Covers"
    assert music_dir.is_dir() and covers_dir.is_dir()
    assert boot["folder"] == ""
    assert boot["app_folders"] == {"music": str(music_dir), "covers": str(covers_dir)}
    assert boot["auto_preview"] is False
    assert service.meta()["music_dir"] == str(music_dir)
    assert service.meta()["covers_dir"] == str(covers_dir)


def test_manual_matches_are_remembered_for_the_app_session(workspace):
    service = workspace["service"]
    folder = str(workspace["music"])
    source = str(workspace["csv"])
    preview = service.build_preview(folder, source)
    target = by_name(preview)["Completely Unrelated.m4a"]
    assert target["match"]["method"] == "none"

    assigned = service.manual_match(preview["preview_id"], target["id"], 7)
    assert by_name(assigned)[target["id"]]["match"]["method"] == "manual"

    # A Settings save and a fresh Preview rebuild keep the hand-picked row.
    service.update_settings(album_mode="era")
    rebuilt_preview = service.build_preview(folder, source)
    rebuilt = by_name(rebuilt_preview)
    assert rebuilt[target["id"]]["match"]["method"] == "manual"
    assert rebuilt[target["id"]]["tracker"]["row_number"] == 7

    # The memory belongs to this running app process, not the next launch.
    restarted = TagDeckService(workspace["config"], workspace["data"])
    fresh = by_name(restarted.build_preview(folder, source))
    assert fresh[target["id"]]["match"]["method"] == "none"

    # Restoring automatic matching also sticks across later rebuilds.
    restored = service.manual_match(rebuilt_preview["preview_id"], target["id"], None)
    assert by_name(restored)[target["id"]]["match"]["method"] == "none"
    again = by_name(service.build_preview(folder, source))
    assert again[target["id"]]["match"]["method"] == "none"


def test_tracker_rows_are_cached_in_memory_across_settings_rebuilds(workspace, monkeypatch):
    import tagdeck.service as service_module

    service = workspace["service"]
    real_loader = service_module.load_trackers
    calls = []

    def counted_loader(source_text, config):
        calls.append(source_text)
        return real_loader(source_text, config)

    monkeypatch.setattr(service_module, "load_trackers", counted_loader)
    folder = str(workspace["music"])
    source = str(workspace["csv"])
    first = service.build_preview(folder, source)
    assert len(calls) == 1

    service.update_settings(
        album_mode="era",
        length_tolerance_seconds=5,
        fuzzy_title_threshold=91,
        clear_empty_fields=True,
        covers={"Before Boy Barbie": str(COVER_FIXTURES / "cover-b.png")},
    )
    second = service.build_preview(folder, source)
    assert len(calls) == 1
    assert second["tracker"]["row_count"] == first["tracker"]["row_count"]
    assert by_name(second)["Ken Car$on - Dream_2.mp3"]["display_era"] == "Before Boy Barbie"


def test_matched_file_without_a_cover_is_not_up_to_date(workspace):
    service = workspace["service"]
    folder = str(workspace["music"])
    source = str(workspace["csv"])
    service.update_settings(covers={})
    preview = service.build_preview(folder, source)
    target = by_name(preview)["Ken Car$on - Dream_2.mp3"]
    assert target["cover"]["assigned"] is False and target["cover"]["embedded"] is False
    assert target["selectable"]

    written = service.apply(preview["preview_id"], [target["id"]])
    assert written["summary"]["updated"] == 1
    assert read_audio_info(workspace["music"] / target["filename"]).cover_sha256 is None
    refreshed = by_name(written["preview"])[target["id"]]
    assert refreshed["changes"] == []
    assert refreshed["cover"]["embedded"] is False
    assert refreshed["up_to_date"] is False and refreshed["selectable"] is False
    assert written["preview"]["stats"]["up_to_date"] == 0

    cover_path = str(COVER_FIXTURES / "cover-b.png")
    with_cover = service.set_row_overrides(written["preview"]["preview_id"], target["id"], {}, cover_path)
    pending = by_name(with_cover)[target["id"]]
    assert pending["cover"]["assigned"] and pending["cover"]["changed"]
    written_cover = service.apply(with_cover["preview_id"], [target["id"]])
    assert written_cover["summary"]["updated"] == 1
    assert read_audio_info(workspace["music"] / target["filename"]).cover_sha256 is not None
    done = by_name(written_cover["preview"])[target["id"]]
    assert done["up_to_date"] and not done["selectable"]


def test_zip_preview_packs_all_preview_files_and_rejects_other_paths(workspace):
    service = workspace["service"]
    preview = service.build_preview(str(workspace["music"]), str(workspace["csv"]))

    packaged = service.zip_preview(preview["preview_id"])

    archive = Path(packaged["zip_path"])
    assert archive.is_file() and packaged["count"] == len(preview["rows"])
    with zipfile.ZipFile(archive) as bundle:
        names = set(bundle.namelist())
        assert names == {row["relative_path"].replace("\\", "/") for row in preview["rows"]}
        assert bundle.read("Ken Car$on - Dream_2.mp3") == (workspace["music"] / "Ken Car$on - Dream_2.mp3").read_bytes()
    with pytest.raises(SendError, match="created by TagDeck"):
        service.send_zip(workspace["csv"], "iphone-11")


def test_zip_preview_packs_only_the_selected_files(workspace):
    service = workspace["service"]
    preview = service.build_preview(str(workspace["music"]), str(workspace["csv"]))
    rows = by_name(preview)
    picked = [rows["Twin Song.ogg"], rows["Nope.wav"]]
    assert not picked[0]["selectable"] and not picked[1]["selectable"]

    packaged = service.zip_preview(preview["preview_id"], [row["id"] for row in picked])

    assert packaged["count"] == 2
    with zipfile.ZipFile(packaged["zip_path"]) as bundle:
        assert set(bundle.namelist()) == {row["relative_path"] for row in picked}
        assert bundle.read("Nope.wav") == (workspace["music"] / "Nope.wav").read_bytes()
    with pytest.raises(SendError, match="Select at least one"):
        service.zip_preview(preview["preview_id"], [])
    with pytest.raises(SendError, match="not part of the current preview"):
        service.zip_preview(preview["preview_id"], [picked[0]["id"], "missing.mp3"])


def test_per_file_tag_and_cover_overrides_are_planned_and_written(workspace):
    service = workspace["service"]
    preview = service.build_preview(str(workspace["music"]), str(workspace["csv"]))
    row = by_name(preview)["Ken Car$on - Dream_2.mp3"]
    cover_path = str(COVER_FIXTURES / "cover-b.png")

    edited = service.set_row_overrides(
        preview["preview_id"],
        row["id"],
        {"title": "My Custom Title"},
        cover_path,
    )
    custom = by_name(edited)[row["id"]]
    assert custom["new_tags"]["title"] == "My Custom Title"
    assert custom["overrides"]["tags"] == ["title"]
    assert custom["overrides"]["cover"] is True
    assert custom["cover"]["filename"] == "cover-b.png" and custom["cover"]["overridden"] is True
    assert custom["selectable"] and custom["match"]["method"] == "original_filename"
    changes = {change["key"]: change for change in custom["changes"]}
    assert changes["title"]["new"] == "My Custom Title"
    assert changes["__cover__"]["new"] == "cover-b.png"

    applied = service.apply(edited["preview_id"], [row["id"]])
    assert applied["summary"]["updated"] == 1
    info = read_audio_info(workspace["music"] / row["filename"])
    assert info.current_tags["title"] == "My Custom Title"
    assert info.cover_sha256 == load_cover(cover_path).sha256

    refreshed = by_name(applied["preview"])[row["id"]]
    assert refreshed["overrides"]["tags"] == ["title"]
    assert refreshed["overrides"]["cover"] is True

    cleared = service.set_row_overrides(applied["preview"]["preview_id"], row["id"], {"title": ""}, None)
    cleared_row = by_name(cleared)[row["id"]]
    assert next(change for change in cleared_row["changes"] if change["key"] == "title")["action"] == "clear"

    restored = service.set_row_overrides(cleared["preview_id"], row["id"], {}, "")
    normal = by_name(restored)[row["id"]]
    assert normal["overrides"] == {"tags": [], "cover": False, "cover_path": ""}
    assert normal["cover"]["filename"] == "cover-a.jpg" and normal["cover"]["overridden"] is False


def test_convert_refuses_stale_preview_and_deletes_only_verified_successes(workspace):
    service = workspace["service"]
    music = workspace["music"]
    broken = music / "broken.ogg"
    broken.write_text("not audio", encoding="utf-8")
    preview = service.build_preview(str(music), str(workspace["csv"]))
    with pytest.raises(PreviewError, match="out of date"):
        service.convert_all("old-preview-id", "mp3")
    with pytest.raises(ConversionError, match="Choose MP3 or M4A"):
        service.convert_all(preview["preview_id"], "ogg")

    result = service.convert_all(preview["preview_id"], "m4a")
    assert result["summary"] == {"total": 6, "converted": 4, "copied": 1, "failed": 1}
    assert result["job_id"] and result["can_delete_originals"] is True
    assert result["report_path"] and Path(result["report_path"]).is_file()
    output_dir = Path(result["output_dir"])
    assert output_dir.is_dir() and len(list(output_dir.glob("*.m4a"))) == 5
    assert all((music / name).is_file() for name in ["Ken Car$on - Dream_2.mp3", "All Season V1.flac", "Twin Song.ogg"])
    assert broken.is_file()

    with pytest.raises(ConversionError, match="no longer available"):
        service.delete_conversion_originals("wrong-job-id")
    deleted = service.delete_conversion_originals(result["job_id"])
    assert sorted(deleted["deleted"]) == sorted(
        [
            "Ken Car$on - Dream_2.mp3",
            "All Season V1.flac",
            "Twin Song.ogg",
            "Completely Unrelated.m4a",
            "Nope.wav",
        ]
    )
    assert deleted["remaining_originals"] == 0 and deleted["failed"] == []
    assert deleted["report_path"] and Path(deleted["report_path"]).is_file()
    assert not (music / "Ken Car$on - Dream_2.mp3").exists()
    assert broken.is_file()  # failed conversions are never deleted
    assert len(list(output_dir.glob("*.m4a"))) == 5

    # Generated copies are skipped on the next scan; only the failed original remains.
    again = service.build_preview(str(music), str(workspace["csv"]))
    assert again["rows"] == []
    assert any("broken.ogg" in warning for warning in again["warnings"])
