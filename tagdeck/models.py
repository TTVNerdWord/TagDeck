"""Small, JSON-serialisable data records shared by the backend and UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class TrackerRow:
    row_number: int
    title: str
    artist: str = ""
    features: str = ""
    era: str = ""
    album: str = ""
    track_number: str = ""
    track_total: str = ""
    disc_number: str = ""
    disc_total: str = ""
    year: str = ""
    genre: str = ""
    comment: str = ""
    composer: str = ""
    original_filename: str = ""
    length_seconds: float | None = None
    feature_note: str = ""
    tracker_id: str = ""
    tracker_label: str = ""
    tracker_row: int = 0
    aliases: list[str] = field(default_factory=list)
    feature_names: list[str] = field(default_factory=list)
    fields: dict[str, str] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        return {
            "row_number": self.row_number,
            "title": self.title,
            "artist": self.artist,
            "features": self.features,
            "era": self.era,
            "length_seconds": self.length_seconds,
            "tracker_id": self.tracker_id,
            "tracker_label": self.tracker_label,
            "tracker_row": self.tracker_row,
            "aliases": list(self.aliases),
        }


@dataclass(slots=True)
class TrackerData:
    rows: list[TrackerRow]
    total_rows: int
    skipped_rows: int
    header_row: int
    columns: dict[str, str]
    source: str
    resolved_source: str
    delimiter: str
    label: str = ""
    kind: str = "sheet"
    tracker_id: str = ""
    tracker_infos: list[dict[str, Any]] = field(default_factory=list)
    tabs: list[str] = field(default_factory=list)
    issues: list[dict[str, str]] = field(default_factory=list)


@dataclass(slots=True)
class Candidate:
    row_number: int
    title: str
    artist: str
    era: str
    length_seconds: float | None
    score: float | None = None
    reason: str = ""
    tracker_label: str = ""
    aliases: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_number": self.row_number,
            "title": self.title,
            "artist": self.artist,
            "era": self.era,
            "length_seconds": self.length_seconds,
            "score": self.score,
            "reason": self.reason,
            "tracker_label": self.tracker_label,
            "aliases": list(self.aliases),
        }


@dataclass(slots=True)
class MatchResult:
    method: str
    label: str
    confidence: str
    detail: str
    row: TrackerRow | None = None
    score: float | None = None
    candidates: list[Candidate] = field(default_factory=list)

    @property
    def matched(self) -> bool:
        return self.row is not None


@dataclass(slots=True)
class AudioFileInfo:
    path: Any
    duration_seconds: float | None
    current_tags: dict[str, str]
    size_bytes: int
    mtime_ns: int
    kind: str
    cover_sha256: str | None = None
    cover_mime: str | None = None
