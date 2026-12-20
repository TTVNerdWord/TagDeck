"""Render configurable tag templates from a canonical tracker row."""

from __future__ import annotations

import re
from datetime import datetime

from .config import AppConfig, TAG_KEYS, TRACKER_FIELDS
from .models import TrackerRow

TAG_LABELS = {
    "title": "Title",
    "artist": "Artist",
    "album": "Album",
    "album_artist": "Album artist",
    "genre": "Genre",
    "year": "Year",
    "track_number": "Track number",
    "track_total": "Track total",
    "disc_number": "Disc number",
    "disc_total": "Disc total",
    "comment": "Comment",
    "composer": "Composer",
}


_VERSION_MARKERS = re.compile(
    r"(?:"
    r"[\[\(\{]\s*(?:version|ver\.?|v)\.?\s*\d{1,2}"
    r"(?:\s*[-–—]\s*(?:version|ver\.?|v)?\.?\s*\d{1,2})?\s*[\]\)\}]"
    r"|"
    r"(?<![A-Za-z0-9])v(?:er(?:sion)?)?\.?\s*\d{1,2}"
    r"(?:\s*[-–—]\s*v?\.?\s*\d{1,2})?(?![A-Za-z0-9])"
    r")",
    re.IGNORECASE,
)
_YEAR_PATTERN = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


def year_from_era(value: str) -> str:
    """Return one calendar year: the first plausible year found in the era."""

    latest = datetime.now().year + 1
    for match in _YEAR_PATTERN.finditer(str(value or "")):
        if 1900 <= int(match.group(1)) <= latest:
            return match.group(1)
    return ""


def strip_version_markers(title: str) -> str:
    """Remove version suffixes such as ``[V2]`` or ``(Version 2)`` from a tag title."""

    cleaned = _VERSION_MARKERS.sub(" ", title or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = re.sub(r"\s+([,.;:!?\)\]\}])", r"\1", cleaned)
    cleaned = re.sub(r"([\(\[\{])\s+", r"\1", cleaned)
    return cleaned.strip() or (title or "").strip()


def build_template_context(row: TrackerRow, config: AppConfig) -> dict[str, str]:
    context = {field: row.fields.get(field, "") for field in TRACKER_FIELDS}
    if not context.get("year"):
        context["year"] = year_from_era(context.get("era", ""))
    if not config.parsing.versions_in_title:
        context["title"] = strip_version_markers(context.get("title", ""))
    features = config.features
    names = context.get("features", "").strip()
    feature_text = f"{features.prefix}{names}" if names else ""
    title_features = ""
    artist_features = ""
    if names:
        if features.placement == "title":
            title_features = features.title_suffix.format(features=feature_text)
        elif features.placement == "artist":
            if row.feature_names:
                artist_names = features.separator.join(row.feature_names)
            else:
                artist_names = names.replace(features.last_separator, features.separator)
            artist_features = features.artist_suffix.format(names=artist_names)
        elif row.feature_note:
            title_features = f" {row.feature_note}"
        else:
            title_features = features.title_suffix.format(features=feature_text)
    context["features"] = feature_text
    context["title_features"] = title_features
    context["artist_features"] = artist_features
    return context


def render_tag_values(row: TrackerRow, config: AppConfig) -> dict[str, str]:
    context = build_template_context(row, config)
    values = {
        key: template.format_map(context).strip()
        for key, template in config.tag_rules.items()
    }
    if "year" not in config.tag_rules and context.get("year"):
        values["year"] = context["year"]
    return values


def planned_tag_values(row: TrackerRow, config: AppConfig) -> dict[str, str]:
    rendered = render_tag_values(row, config)
    return {
        key: value
        for key, value in rendered.items()
        if value or config.clear_empty_fields
    }


def describe_column_spec(spec: object) -> str:
    """A compact human-readable summary used in the settings dialog."""

    aliases = getattr(spec, "aliases", ())
    extractors = getattr(spec, "extractors", ())
    parts = [repr(alias) for alias in aliases]
    for extractor in extractors:
        columns = " / ".join(extractor.column_aliases)
        parts.append(f"regex from {columns}")
    return " or ".join(parts)


__all__ = [
    "TAG_KEYS",
    "TAG_LABELS",
    "build_template_context",
    "year_from_era",
    "render_tag_values",
    "planned_tag_values",
    "describe_column_spec",
]
