"""Load one or several sheet/CSV trackers into one searchable tracker set."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit

from .config import AppConfig
from .errors import ConfigError, TrackerError
from .models import TrackerData
from .tracker import load_tracker

MAX_TRACKERS = 50


@dataclass(frozen=True)
class SourceSpec:
    raw: str
    label: str = ""


def parse_source_lines(text: str) -> list[SourceSpec]:
    """One tracker per line. Prefix a line with ``Label |`` to name it."""

    specs: list[SourceSpec] = []
    seen: set[str] = set()
    for line in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        label = ""
        raw = line
        if " | " in line:
            label_part, raw_part = line.split(" | ", 1)
            label, raw = label_part.strip(), raw_part.strip()
        if not raw:
            continue
        key = raw.casefold()
        if key in seen:
            continue
        seen.add(key)
        specs.append(SourceSpec(raw=raw, label=label))
    if len(specs) > MAX_TRACKERS:
        raise TrackerError(f"Too many trackers ({len(specs)}). Use at most {MAX_TRACKERS} at once.")
    return specs


def _default_sheet_label(raw: str, config: AppConfig) -> str:
    raw = raw.strip()
    if raw.lower().startswith(("http://", "https://")):
        return config.default_artist.strip() or "Google Sheet"
    path = Path(raw)
    return path.stem.strip() or path.name or "CSV tracker"


def _short_source(spec: SourceSpec) -> str:
    value = " ".join((spec.label or spec.raw).split())
    return value if len(value) <= 80 else value[:77] + "…"


def _artist_from_label(label: str) -> str:
    """Use the sheet label as that tracker's default artist, minus [Alt] tags."""

    value = " ".join(label.split())
    return re.sub(r"(?:\s*[\[(][^\])]*[\])])+\s*$", "", value).strip()


def _tracker_info(tracker: TrackerData) -> dict:
    return {
        "label": tracker.label,
        "kind": tracker.kind,
        "source": tracker.source,
        "resolved_source": tracker.resolved_source,
        "row_count": len(tracker.rows),
        "total_rows": tracker.total_rows,
        "skipped_rows": tracker.skipped_rows,
        "tabs": list(tracker.tabs),
    }


def _is_artistgrid_page(source: str) -> bool:
    raw = source.strip()
    if raw.lower().startswith(("artistgrid.cx/", "www.artistgrid.cx/", "trackerapi.artistgrid.cx/")):
        raw = "https://" + raw
    try:
        return (urlsplit(raw).hostname or "").lower() in {
            "artistgrid.cx", "www.artistgrid.cx", "trackerapi.artistgrid.cx"
        }
    except ValueError:
        return False


def load_trackers(source_text: str, config: AppConfig) -> TrackerData:
    specs = parse_source_lines(source_text)
    if not specs:
        raise TrackerError("Enter at least one Google Sheet link, ArtistGrid link, or local CSV path.")

    single = len(specs) == 1
    trackers: list[TrackerData] = []
    issues: list[dict[str, str]] = []
    for spec in specs:
        if _is_artistgrid_page(spec.raw):
            message = (
                "ArtistGrid links are for discovery only. Use the ArtistGrid button to add the artist's Google Sheet link."
            )
            if single:
                raise TrackerError(message)
            issues.append({"label": _short_source(spec), "source": spec.raw, "message": message})
            continue
        try:
            label = spec.label or _default_sheet_label(spec.raw, config)
            tracker_config = config
            if spec.label:
                artist_label = _artist_from_label(spec.label)
                if artist_label and artist_label != config.default_artist:
                    tracker_config = replace(config, default_artist=artist_label)
            tracker = load_tracker(spec.raw, tracker_config)
        except (ConfigError, TrackerError) as exc:
            if single:
                raise
            issues.append({"label": _short_source(spec), "source": spec.raw, "message": str(exc)})
            continue
        for sheet_row in tracker.rows:
            sheet_row.tracker_id = ""
            sheet_row.tracker_label = label
            if not sheet_row.tracker_row:
                sheet_row.tracker_row = sheet_row.row_number
        tracker.label = label
        tracker.kind = "sheet"
        tracker.tracker_id = ""
        trackers.append(tracker)

    if not trackers:
        raise TrackerError(
            "None of the trackers could be loaded. "
            + " | ".join(f"{issue['label']}: {issue['message']}" for issue in issues)
        )

    if single:
        aggregate = trackers[0]
        aggregate.tracker_infos = [_tracker_info(aggregate)]
        return aggregate

    infos: list[dict] = []
    counter = 0
    for tracker in trackers:
        for sheet_row in tracker.rows:
            if not sheet_row.tracker_row:
                sheet_row.tracker_row = sheet_row.row_number
            counter += 1
            sheet_row.row_number = counter
        infos.append(_tracker_info(tracker))

    columns: dict[str, str] = {}
    for tracker in trackers:
        for key, value in tracker.columns.items():
            columns.setdefault(key, value)
    return TrackerData(
        rows=[sheet_row for tracker in trackers for sheet_row in tracker.rows],
        total_rows=sum(tracker.total_rows for tracker in trackers),
        skipped_rows=sum(tracker.skipped_rows for tracker in trackers),
        header_row=0,
        columns=columns,
        source="\n".join(tracker.source for tracker in trackers),
        resolved_source="\n".join(tracker.resolved_source for tracker in trackers),
        delimiter=trackers[0].delimiter,
        label=f"{len(trackers)} tracker{'s' if len(trackers) != 1 else ''}",
        kind="mixed",
        tracker_id="",
        tracker_infos=infos,
        issues=issues,
    )
