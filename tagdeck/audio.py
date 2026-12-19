"""Read audio durations and read/write standard tags through mutagen."""

from __future__ import annotations

import base64
import hashlib
import io
import math
import os
import re
from pathlib import Path
from typing import Any, Mapping

from mutagen import File as MutagenFile
from mutagen.aiff import AIFF
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, COMM, TALB, TCOM, TCON, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK, TYER, ID3
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

from .config import TAG_KEYS
from .covers import CoverImage
from .errors import AudioError
from .models import AudioFileInfo

CONVERTED_DIR_NAME = "TagDeck Converted"

_ID3_FIELDS = {
    "title": ("TIT2", TIT2),
    "artist": ("TPE1", TPE1),
    "album": ("TALB", TALB),
    "album_artist": ("TPE2", TPE2),
    "genre": ("TCON", TCON),
    "composer": ("TCOM", TCOM),
}
_MP4_FIELDS = {
    "title": "\xa9nam",
    "artist": "\xa9ART",
    "album": "\xa9alb",
    "album_artist": "aART",
    "genre": "\xa9gen",
    "year": "\xa9day",
    "comment": "\xa9cmt",
    "composer": "\xa9wrt",
}
_VORBIS_FIELDS = {
    "title": "title",
    "artist": "artist",
    "album": "album",
    "album_artist": "albumartist",
    "genre": "genre",
    "year": "date",
    "track_number": "tracknumber",
    "track_total": "tracktotal",
    "disc_number": "discnumber",
    "disc_total": "disctotal",
    "comment": "comment",
    "composer": "composer",
}


def _kind(audio: Any) -> str:
    if isinstance(audio, MP4):
        return "mp4"
    if isinstance(audio, (FLAC, OggVorbis, OggOpus)):
        return "vorbis"
    if isinstance(audio, (MP3, WAVE, AIFF)):
        return "id3"
    raise AudioError("Unsupported audio container. TagDeck supports MP3, FLAC, M4A/MP4, OGG, Opus, WAV, and AIFF.")


def _split_pair(value: str) -> tuple[str, str]:
    text = value.strip()
    if "/" in text:
        left, right = text.split("/", 1)
        return left.strip(), right.strip()
    return text, ""


def _frame_text(tags: ID3, key: str) -> str:
    frame = tags.get(key)
    if frame is None or not getattr(frame, "text", None):
        return ""
    return str(frame.text[0]).strip()


def _existing_id3(tags: ID3 | None) -> dict[str, str]:
    result = {key: "" for key in TAG_KEYS}
    if tags is None:
        return result
    for field, (frame_id, _) in _ID3_FIELDS.items():
        result[field] = _frame_text(tags, frame_id)
    result["year"] = _frame_text(tags, "TDRC") or _frame_text(tags, "TYER")
    track_number, track_total = _split_pair(_frame_text(tags, "TRCK"))
    disc_number, disc_total = _split_pair(_frame_text(tags, "TPOS"))
    result["track_number"], result["track_total"] = track_number, track_total
    result["disc_number"], result["disc_total"] = disc_number, disc_total
    comments = list(tags.getall("COMM"))
    for frame in comments:
        if getattr(frame, "desc", "") == "":
            if getattr(frame, "text", None):
                result["comment"] = "\n".join(str(item) for item in frame.text).strip()
            break
    return result


def _mp4_text(tags: Any, key: str) -> str:
    values = tags.get(key)
    if not values:
        return ""
    first = values[0]
    return str(first).strip() if isinstance(first, str) else ""


def _existing_mp4(tags: Any) -> dict[str, str]:
    result = {key: "" for key in TAG_KEYS}
    if tags is None:
        return result
    for field, atom in _MP4_FIELDS.items():
        result[field] = _mp4_text(tags, atom)
    track = tags.get("trkn")
    if track:
        number, total = track[0]
        result["track_number"] = str(number) if int(number) > 0 else ""
        result["track_total"] = str(total) if int(total) > 0 else ""
    disc = tags.get("disk")
    if disc:
        number, total = disc[0]
        result["disc_number"] = str(number) if int(number) > 0 else ""
        result["disc_total"] = str(total) if int(total) > 0 else ""
    return result


def _vorbis_first(tags: Any, key: str) -> str:
    values = tags.get(key)
    if not values:
        return ""
    return str(values[0]).strip()


def _existing_vorbis(tags: Any) -> dict[str, str]:
    result = {key: "" for key in TAG_KEYS}
    if tags is None:
        return result
    for field, key in _VORBIS_FIELDS.items():
        result[field] = _vorbis_first(tags, key)
    if not result["year"]:
        result["year"] = _vorbis_first(tags, "year")
    if not result["album_artist"]:
        result["album_artist"] = _vorbis_first(tags, "album artist")
    track_number, embedded_total = _split_pair(result["track_number"])
    result["track_number"] = track_number
    if not result["track_total"]:
        result["track_total"] = embedded_total
    disc_number, embedded_disc_total = _split_pair(result["disc_number"])
    result["disc_number"] = disc_number
    if not result["disc_total"]:
        result["disc_total"] = embedded_disc_total
    return result


def _read_existing(audio: Any, kind: str) -> dict[str, str]:
    tags = getattr(audio, "tags", None)
    if kind == "id3":
        return _existing_id3(tags)
    if kind == "mp4":
        return _existing_mp4(tags)
    return _existing_vorbis(tags)


def _cover_digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _cover_payload(audio: Any, kind: str) -> tuple[bytes, str] | None:
    tags = getattr(audio, "tags", None)
    if kind == "id3":
        frames = list(tags.getall("APIC")) if tags is not None else []
        if frames:
            data = bytes(frames[0].data)
            return data, getattr(frames[0], "mime", "") or "image/jpeg"
        return None
    if kind == "mp4":
        covers = tags.get("covr") if tags is not None else None
        if covers:
            cover = covers[0]
            data = bytes(cover)
            image_format = int(getattr(cover, "imageformat", 0))
            mime = "image/png" if image_format == int(MP4Cover.FORMAT_PNG) else "image/jpeg"
            return data, mime
        return None
    if isinstance(audio, FLAC):
        if audio.pictures:
            picture = audio.pictures[0]
            return bytes(picture.data), picture.mime or "image/jpeg"
        return None
    if tags is not None:
        blocks = tags.get("metadata_block_picture")
        if blocks:
            try:
                picture = Picture()
                picture.load(io.BytesIO(base64.b64decode(blocks[0])))
                return bytes(picture.data), picture.mime or "image/jpeg"
            except Exception:
                return None
    return None


def _existing_cover(audio: Any, kind: str) -> tuple[str | None, str | None]:
    payload = _cover_payload(audio, kind)
    if payload is None:
        return None, None
    data, mime = payload
    return _cover_digest(data), mime or None


def read_cover_payload(path: str | Path) -> tuple[bytes, str] | None:
    """Return the first embedded cover's bytes and MIME type, if present."""

    audio = _load_audio(Path(path).expanduser().resolve())
    kind = _kind(audio)
    return _cover_payload(audio, kind)


def _load_audio(path: Path) -> Any:
    try:
        audio = MutagenFile(str(path))
    except Exception as exc:
        raise AudioError(f"Could not read audio metadata: {exc}") from exc
    if audio is None or getattr(audio, "info", None) is None:
        raise AudioError("Not a supported audio file or the file is damaged.")
    _kind(audio)
    return audio


def read_audio_info(path: str | Path) -> AudioFileInfo:
    file_path = Path(path).expanduser().resolve()
    audio = _load_audio(file_path)
    kind = _kind(audio)
    try:
        raw_duration = float(audio.info.length)
        duration = raw_duration if math.isfinite(raw_duration) and raw_duration >= 0 else None
    except (AttributeError, TypeError, ValueError):
        duration = None
    existing = _read_existing(audio, kind)
    cover_sha256, cover_mime = _existing_cover(audio, kind)
    try:
        stat = file_path.stat()
    except OSError as exc:
        raise AudioError(f"Could not access the audio file: {exc}") from exc
    return AudioFileInfo(
        path=file_path,
        duration_seconds=duration,
        current_tags=existing,
        size_bytes=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        kind=kind,
        cover_sha256=cover_sha256,
        cover_mime=cover_mime,
    )


def scan_audio_files(folder: str | Path, extensions: tuple[str, ...] | list[str]) -> tuple[Path, list[Path]]:
    root = Path(folder).expanduser().resolve()
    if not root.exists():
        raise AudioError(f"Music folder not found: {root}")
    if not root.is_dir():
        raise AudioError(f"That path is not a folder: {root}")
    wanted = {ext.lower() for ext in extensions}
    found: list[Path] = []
    for current, directories, files in os.walk(root):
        directories[:] = sorted(
            (name for name in directories if name != CONVERTED_DIR_NAME),
            key=str.casefold,
        )
        for filename in sorted(files, key=str.casefold):
            if filename.startswith("._"):
                continue
            if Path(filename).suffix.lower() in wanted:
                found.append(Path(current) / filename)
    return root, found


def _numeric_id(value: str, field: str) -> str:
    text = value.strip()
    if not text:
        return ""
    match = re.match(r"^(\d{1,5})\b", text)
    if not match:
        raise AudioError(f"{field} must start with digits (got {value!r}) for this audio format.")
    return match.group(1).lstrip("0") or "0"


def _track_values(values: Mapping[str, str], current: Mapping[str, str]) -> tuple[str, str, str, str]:
    """Resolve the four track/disc fields, preserving unmanaged counterparts."""

    raw_track = values["track_number"] if "track_number" in values else current.get("track_number", "")
    raw_track_total = values["track_total"] if "track_total" in values else current.get("track_total", "")
    if "/" in raw_track:
        left, right = raw_track.split("/", 1)
        raw_track = left
        if "track_total" not in values:
            raw_track_total = right
    raw_disc = values["disc_number"] if "disc_number" in values else current.get("disc_number", "")
    raw_disc_total = values["disc_total"] if "disc_total" in values else current.get("disc_total", "")
    if "/" in raw_disc:
        left, right = raw_disc.split("/", 1)
        raw_disc = left
        if "disc_total" not in values:
            raw_disc_total = right
    return (
        _numeric_id(raw_track, "Track number"),
        _numeric_id(raw_track_total, "Track total"),
        _numeric_id(raw_disc, "Disc number"),
        _numeric_id(raw_disc_total, "Disc total"),
    )


def _cover_matches(existing_sha: str | None, existing_mime: str | None, cover: CoverImage) -> bool:
    return existing_sha == cover.sha256 and existing_mime == cover.mime


def _flac_picture(cover: CoverImage) -> Picture:
    picture = Picture()
    picture.type = 3
    picture.mime = cover.mime
    picture.desc = ""
    picture.data = cover.data
    return picture


def _write_id3(audio: Any, values: Mapping[str, str], cover: CoverImage | None = None) -> None:
    current = _existing_id3(getattr(audio, "tags", None))
    existing_cover = _existing_cover(audio, "id3")
    cover_needed = cover is not None and not _cover_matches(existing_cover[0], existing_cover[1], cover)
    has_nonempty = any(value.strip() for value in values.values()) or cover is not None
    if audio.tags is None:
        if not has_nonempty:
            return
        audio.add_tags()
    tags: ID3 = audio.tags
    changed = False
    for field, (frame_id, frame_class) in _ID3_FIELDS.items():
        if field not in values:
            continue
        value = values[field].strip()
        if value == current.get(field, ""):
            continue
        tags.delall(frame_id)
        if value:
            tags.add(frame_class(encoding=3, text=[value]))
        changed = True
    if "year" in values:
        value = values["year"].strip()
        if value != current.get("year", ""):
            tags.delall("TDRC")
            tags.delall("TYER")
            tags.delall("TDAT")
            if value:
                tags.add(TDRC(encoding=3, text=[value]))
            changed = True
    if "comment" in values:
        value = values["comment"].strip()
        if value != current.get("comment", ""):
            tags.delall("COMM")
            if value:
                tags.add(COMM(encoding=3, lang="eng", desc="", text=[value]))
            changed = True
    if "track_number" in values or "track_total" in values:
        track, total, _, _ = _track_values(values, current)
        if track != current.get("track_number", "") or total != current.get("track_total", ""):
            tags.delall("TRCK")
            if track:
                tags.add(TRCK(encoding=3, text=[f"{track}/{total}" if total else track]))
            changed = True
    if "disc_number" in values or "disc_total" in values:
        _, _, disc, disc_total = _track_values(values, current)
        if disc != current.get("disc_number", "") or disc_total != current.get("disc_total", ""):
            tags.delall("TPOS")
            if disc:
                tags.add(TPOS(encoding=3, text=[f"{disc}/{disc_total}" if disc_total else disc]))
            changed = True
    if cover_needed and cover is not None:
        tags.delall("APIC")
        tags.add(APIC(encoding=3, mime=cover.mime, type=3, desc="", data=cover.data))
        changed = True
    if changed:
        try:
            audio.save()
        except Exception as exc:
            raise AudioError(f"Could not write tags: {exc}") from exc


def _write_mp4(audio: Any, values: Mapping[str, str], cover: CoverImage | None = None) -> None:
    current = _existing_mp4(getattr(audio, "tags", None))
    existing_cover = _existing_cover(audio, "mp4")
    cover_needed = cover is not None and not _cover_matches(existing_cover[0], existing_cover[1], cover)
    has_nonempty = any(value.strip() for value in values.values()) or cover is not None
    if audio.tags is None:
        if not has_nonempty:
            return
        audio.add_tags()
    tags = audio.tags
    changed = False
    for field, atom in _MP4_FIELDS.items():
        if field not in values:
            continue
        value = values[field].strip()
        if value == current.get(field, ""):
            continue
        if value:
            tags[atom] = [value]
        else:
            tags.pop(atom, None)
        changed = True
    if "track_number" in values or "track_total" in values:
        track, total, _, _ = _track_values(values, current)
        if track != current.get("track_number", "") or total != current.get("track_total", ""):
            if track:
                tags["trkn"] = [(int(track), int(total) if total else 0)]
            else:
                tags.pop("trkn", None)
            changed = True
    if "disc_number" in values or "disc_total" in values:
        _, _, disc, disc_total = _track_values(values, current)
        if disc != current.get("disc_number", "") or disc_total != current.get("disc_total", ""):
            if disc:
                tags["disk"] = [(int(disc), int(disc_total) if disc_total else 0)]
            else:
                tags.pop("disk", None)
            changed = True
    if cover_needed and cover is not None:
        image_format = MP4Cover.FORMAT_PNG if cover.mime == "image/png" else MP4Cover.FORMAT_JPEG
        tags["covr"] = [MP4Cover(cover.data, imageformat=image_format)]
        changed = True
    if changed:
        try:
            audio.save()
        except Exception as exc:
            raise AudioError(f"Could not write tags: {exc}") from exc


def _write_vorbis(audio: Any, values: Mapping[str, str], cover: CoverImage | None = None) -> None:
    current = _existing_vorbis(getattr(audio, "tags", None))
    existing_cover = _existing_cover(audio, "vorbis")
    cover_needed = cover is not None and not _cover_matches(existing_cover[0], existing_cover[1], cover)
    has_nonempty = any(value.strip() for value in values.values()) or cover is not None
    if audio.tags is None:
        if not has_nonempty:
            return
        audio.add_tags()
    tags = audio.tags
    changed = False
    for field, key in _VORBIS_FIELDS.items():
        if field not in values:
            continue
        value = values[field].strip()
        # tracknumber may have been split into number + embedded total when read.
        if field in {"track_number", "track_total", "disc_number", "disc_total"}:
            raw_values = tags.get(key)
            raw_existing = str(raw_values[0]).strip() if raw_values else ""
            if field.endswith("_number") and "/" in raw_existing:
                raw_existing = raw_existing.split("/", 1)[0].strip()
        else:
            raw_existing = current.get(field, "")
        if value == raw_existing:
            continue
        if value:
            tags[key] = [value]
        elif key in tags:
            del tags[key]
        changed = True
    if cover_needed and cover is not None:
        picture = _flac_picture(cover)
        if isinstance(audio, FLAC):
            audio.clear_pictures()
            audio.add_picture(picture)
        else:
            encoded = base64.b64encode(picture.write()).decode("ascii")
            tags["metadata_block_picture"] = [encoded]
        changed = True
    if changed:
        try:
            audio.save()
        except Exception as exc:
            raise AudioError(f"Could not write tags: {exc}") from exc


def write_tags(path: str | Path, values: Mapping[str, str], cover: CoverImage | None = None) -> None:
    """Apply only the supplied canonical tag keys; unrelated tags are left alone."""

    file_path = Path(path).expanduser().resolve()
    unknown = set(values) - set(TAG_KEYS)
    if unknown:
        raise AudioError(f"Unknown tag field(s): {', '.join(sorted(unknown))}.")
    audio = _load_audio(file_path)
    kind = _kind(audio)
    if kind == "id3":
        _write_id3(audio, values, cover)
    elif kind == "mp4":
        _write_mp4(audio, values, cover)
    else:
        _write_vorbis(audio, values, cover)
