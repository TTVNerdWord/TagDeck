"""Preview planning, careful application, reports, and settings."""

from __future__ import annotations

import json
import logging
import math
import os
import unicodedata
import uuid
import zipfile
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__
from .artistgrid import search_directory
from .audio import CONVERTED_DIR_NAME, read_audio_info, scan_audio_files, write_tags
from .config import (
    ALBUM_MODE_TEMPLATES,
    AppConfig,
    ConfigError,
    FEATURE_PLACEMENTS,
    load_config,
    update_config_settings,
)
from .conversion import CONVERSION_FORMATS, convert_folder
from .covers import CoverImage, load_cover, validate_cover
from .errors import AudioError, ConversionError, CoverError, PreviewError, SendError, TagDeckError, TrackerError
from .formatting import TAG_LABELS, describe_column_spec, planned_tag_values
from .matching import TrackerMatcher
from .models import AudioFileInfo, MatchResult, TrackerData, TrackerRow
from .paths import get_app_folders, get_data_dir
from .sending import list_taildrop_targets, send_taildrop
from .sources import load_trackers

logger = logging.getLogger(__name__)


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    total = max(0, int(round(seconds)))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


@dataclass
class _PlanRow:
    id: str
    path: Path
    relative_path: str
    mtime_ns: int
    size_bytes: int
    values: dict[str, str]
    cover: CoverImage | None
    selectable: bool
    serialised: dict[str, Any]


def _era_key(value: str) -> str:
    return " ".join(str(value).split()).casefold()


def _cover_scope_key(tracker_label: str, era: str) -> str:
    label = " ".join(str(tracker_label or "").split())
    era_text = " ".join(str(era or "").split())
    return f"{label} — {era_text}" if label and era_text else era_text


class TagDeckService:
    def __init__(self, config_path: str | os.PathLike[str], data_dir: str | os.PathLike[str] | None = None):
        self.config_path = Path(config_path).expanduser().resolve()
        self.data_dir = Path(data_dir).expanduser().resolve() if data_dir else get_data_dir()
        self.app_folders = get_app_folders(self.data_dir)
        self.music_dir = self.app_folders["music"]
        self.covers_dir = self.app_folders["covers"]
        for app_folder in self.app_folders.values():
            try:
                app_folder.mkdir(parents=True, exist_ok=True)
            except OSError:
                logger.warning("Could not create app folder %s", app_folder, exc_info=True)
        self.config: AppConfig | None = None
        self.config_error: str | None = None
        self._last: dict[str, Any] | None = None
        self._last_conversion: dict[str, Any] | None = None
        self._tracker_cache: dict[str, TrackerData] = {}
        self._manual_picks: dict[tuple[str, str, str], int] = {}
        self.theme = "light"
        initial_state = self._read_state()
        if initial_state.get("theme") in ("light", "dark"):
            self.theme = initial_state["theme"]
        try:
            self.config = load_config(self.config_path)
        except ConfigError as exc:
            self.config_error = str(exc)

    # ------------------------------------------------------------------ config
    def reload_config(self) -> AppConfig:
        self._last = None
        try:
            self.config = load_config(self.config_path)
            self.config_error = None
            return self.config
        except ConfigError as exc:
            self.config = None
            self.config_error = str(exc)
            raise

    def meta(self) -> dict[str, Any]:
        config = self.config
        if config is None:
            return {
                "version": __version__,
                "config_path": str(self.config_path),
                "music_dir": str(self.music_dir),
                "covers_dir": str(self.covers_dir),
                "error": self.config_error,
            }
        tag_rules = dict(config.tag_rules)
        tag_rules.setdefault("year", "{year}")
        return {
            "version": __version__,
            "config_path": str(self.config_path),
            "music_dir": str(self.music_dir),
            "covers_dir": str(self.covers_dir),
            "default_source": config.source,
            "length_tolerance_seconds": config.length_tolerance_seconds,
            "fuzzy_title_threshold": config.fuzzy_title_threshold,
            "clear_empty_fields": config.clear_empty_fields,
            "versions_in_title": config.parsing.versions_in_title,
            "header_row": config.header_row,
            "delimiter": config.delimiter,
            "default_artist": config.default_artist,
            "extensions": list(config.extensions),
            "tag_rules": tag_rules,
            "album_mode": next(
                (
                    mode
                    for mode, template in ALBUM_MODE_TEMPLATES.items()
                    if config.tag_rules.get("album") == template
                ),
                "custom" if "album" in config.tag_rules else "unset",
            ),
            "album_template": config.tag_rules.get("album", ""),
            "feature_placement": config.features.placement,
            "covers": self._covers_meta(config),
            "columns": {key: describe_column_spec(spec) for key, spec in config.columns.items()},
            "features": {
                "placement": config.features.placement,
                "prefix": config.features.prefix,
                "separator": config.features.separator,
                "last_separator": config.features.last_separator,
                "title_suffix": config.features.title_suffix,
                "artist_suffix": config.features.artist_suffix,
            },
        }

    def _covers_meta(self, config: AppConfig) -> list[dict[str, str]]:
        base_dir = self.config_path.parent
        result: list[dict[str, str]] = []
        for era, raw_path in config.covers.items():
            path = Path(raw_path).expanduser()
            if not path.is_absolute():
                path = base_dir / path
            result.append({"era": era, "path": str(path.resolve())})
        return sorted(result, key=lambda item: item["era"].casefold())

    def update_settings(
        self,
        *,
        length_tolerance_seconds: Any = None,
        fuzzy_title_threshold: Any = None,
        clear_empty_fields: Any = None,
        feature_placement: Any = None,
        album_mode: Any = None,
        album_template: Any = None,
        covers: Any = None,
        versions_in_title: Any = None,
    ) -> dict[str, Any]:
        if self.config is None:
            raise ConfigError(self.config_error or "Fix config.toml before saving settings.")
        if length_tolerance_seconds is not None:
            if isinstance(length_tolerance_seconds, bool):
                raise ConfigError("Length tolerance must be a number.")
            try:
                length_tolerance_seconds = float(length_tolerance_seconds)
            except (TypeError, ValueError) as exc:
                raise ConfigError("Length tolerance must be a number.") from exc
            if not math.isfinite(length_tolerance_seconds) or not 0 <= length_tolerance_seconds <= 60:
                raise ConfigError("Length tolerance must be between 0 and 60 seconds.")
        if fuzzy_title_threshold is not None:
            if isinstance(fuzzy_title_threshold, bool):
                raise ConfigError("Fuzzy title threshold must be a number.")
            try:
                fuzzy_title_threshold = float(fuzzy_title_threshold)
            except (TypeError, ValueError) as exc:
                raise ConfigError("Fuzzy title threshold must be a number.") from exc
            if not math.isfinite(fuzzy_title_threshold) or not 0 <= fuzzy_title_threshold <= 100:
                raise ConfigError("Fuzzy title threshold must be between 0 and 100.")
        if clear_empty_fields is not None and not isinstance(clear_empty_fields, bool):
            raise ConfigError("Clear empty fields must be true or false.")
        if versions_in_title is not None and not isinstance(versions_in_title, bool):
            raise ConfigError("Versions in title must be true or false.")
        if feature_placement is not None and feature_placement not in FEATURE_PLACEMENTS:
            raise ConfigError("Feature placement must be title, artist, or tracker.")
        if album_mode is not None and album_template is not None:
            raise ConfigError("Choose either an album preset or a custom album template, not both.")
        resolved_album_template: str | None = None
        if album_mode is not None:
            if album_mode not in ALBUM_MODE_TEMPLATES:
                choices = ", ".join(ALBUM_MODE_TEMPLATES)
                raise ConfigError(f"Album mode must be one of: {choices}.")
            resolved_album_template = ALBUM_MODE_TEMPLATES[album_mode]
        elif album_template is not None:
            if not isinstance(album_template, str):
                raise ConfigError("Album template must be text.")
            resolved_album_template = album_template.strip()
            if not resolved_album_template:
                raise ConfigError("Album template cannot be empty.")
            if len(resolved_album_template) > 300:
                raise ConfigError("Album template is too long (300 characters maximum).")
        clean_covers: dict[str, str] | None = None
        if covers is not None:
            if not isinstance(covers, dict):
                raise ConfigError("Era covers must be a mapping of era names to image paths.")
            clean_covers = {}
            seen_eras: set[str] = set()
            for raw_era, raw_path in covers.items():
                if not isinstance(raw_era, str) or not isinstance(raw_path, str):
                    raise ConfigError("Era cover names and paths must be strings.")
                era = " ".join(raw_era.split())
                cover_path = raw_path.strip().strip('"')
                if not era:
                    raise ConfigError("Era cover names cannot be empty.")
                if not cover_path:
                    continue
                key = _era_key(era)
                if key in seen_eras:
                    raise ConfigError(f"The era {era!r} appears more than once in the cover list.")
                seen_eras.add(key)
                try:
                    validate_cover(cover_path)
                except CoverError as exc:
                    raise ConfigError(f"Cover for era {era!r}: {exc}") from exc
                clean_covers[era] = cover_path
        self._last = None
        update_config_settings(
            self.config_path,
            length_tolerance_seconds=length_tolerance_seconds,
            fuzzy_title_threshold=fuzzy_title_threshold,
            clear_empty_fields=clear_empty_fields,
            feature_placement=feature_placement,
            album_template=resolved_album_template,
            covers=clean_covers,
            versions_in_title=versions_in_title,
        )
        self.reload_config()
        return self.meta()

    # ------------------------------------------------------------------- state
    def _state_path(self) -> Path:
        return self.data_dir / "state.json"

    def _read_state(self) -> dict[str, Any]:
        try:
            raw = json.loads(self._state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        state: dict[str, Any] = {}
        for key in ("folder", "source"):
            if isinstance(raw.get(key), str) and raw[key].strip():
                state[key] = raw[key].strip()
        if raw.get("theme") in ("light", "dark"):
            state["theme"] = raw["theme"]
        eras = raw.get("eras")
        if isinstance(eras, list):
            state["eras"] = [item.strip() for item in eras if isinstance(item, str) and item.strip()]
        scopes = raw.get("cover_scopes")
        if isinstance(scopes, list):
            clean_scopes: list[dict[str, str]] = []
            for item in scopes:
                if not isinstance(item, dict) or not isinstance(item.get("key"), str):
                    continue
                key = item["key"].strip()
                if not key:
                    continue
                clean_scopes.append(
                    {
                        "key": key,
                        "tracker_label": str(item.get("tracker_label") or "").strip(),
                        "era": str(item.get("era") or "").strip(),
                        "artist": str(item.get("artist") or "").strip(),
                    }
                )
            state["cover_scopes"] = clean_scopes
        return state

    def _write_state(
        self,
        folder: str,
        source: str,
        eras: list[str],
        cover_scopes: list[dict[str, str]],
        *,
        theme: str | None = None,
    ) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            temp = self._state_path().with_suffix(".json.tmp")
            temp.write_text(
                json.dumps(
                    {
                        "folder": folder,
                        "source": source,
                        "eras": eras,
                        "cover_scopes": cover_scopes,
                        "theme": theme or self.theme,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            os.replace(temp, self._state_path())
        except OSError:
            logger.warning("Could not save UI state", exc_info=True)

    def bootstrap(self) -> dict[str, Any]:
        if self.config is None:
            return {
                "ok": False,
                "error": self.config_error or "Could not load config.toml.",
                "config_path": str(self.config_path),
            }
        state = self._read_state()
        saved_folder = state.get("folder", "")
        folder = saved_folder
        source = state.get("source", "") or self.config.source
        auto_preview = bool(saved_folder and folder and source and Path(folder).expanduser().is_dir())
        eras: list[str] = []
        for era in list(state.get("eras", [])) + list(self.config.covers.keys()):
            if era and _era_key(era) not in {_era_key(existing) for existing in eras}:
                eras.append(era)
        cover_scopes = list(state.get("cover_scopes", []))
        if not cover_scopes:
            cover_scopes = [
                {"key": key, "tracker_label": "", "era": key, "artist": ""}
                for key in self.config.covers
            ]
        return {
            "ok": True,
            "meta": self.meta(),
            "folder": folder,
            "source": source,
            "eras": eras,
            "cover_scopes": cover_scopes,
            "app_folders": {name: str(path) for name, path in self.app_folders.items()},
            "theme": self.theme,
            "auto_preview": auto_preview,
        }

    def set_theme(self, theme: Any) -> str:
        if theme not in ("light", "dark"):
            raise ConfigError("Theme must be light or dark.")
        state = self._read_state()
        folder = state.get("folder", "")
        source = state.get("source", "") or (self.config.source if self.config else "")
        self._write_state(
            folder,
            source,
            list(state.get("eras", [])),
            list(state.get("cover_scopes", [])),
            theme=theme,
        )
        self.theme = theme
        return theme

    # ----------------------------------------------------------------- preview
    def build_preview(self, folder: str, source: str) -> dict[str, Any]:
        return self._build_preview(
            folder,
            source,
            tracker_override=None,
            manual_matches={},
            title_overrides={},
            restore_manual=True,
        )

    @staticmethod
    def _tracker_cache_key(source_text: str, config: AppConfig) -> str:
        """Identify tracker reads that would produce identical parsed rows.

        Matching thresholds, tags, covers, and scan extensions are deliberately
        absent: changing those does not require reading the tracker again.
        """

        payload = {
            "source": source_text,
            "header_row": config.header_row,
            "delimiter": config.delimiter,
            "default_artist": config.default_artist,
            "columns": {key: asdict(spec) for key, spec in config.columns.items()},
            "parsing": asdict(config.parsing),
            "features": asdict(config.features),
            "skip_rows": [asdict(rule) for rule in config.skip_rows],
            "era_heading_ignore": list(config.era_heading_ignore),
            "tab_names": list(config.tab_names),
            "visible_portions": list(config.visible_portions),
            "visible_types": list(config.visible_types),
        }
        return json.dumps(payload, sort_keys=True, ensure_ascii=False)

    def _load_session_trackers(self, source_text: str, config: AppConfig) -> TrackerData:
        key = self._tracker_cache_key(source_text, config)
        tracker = self._tracker_cache.get(key)
        if tracker is None:
            tracker = load_trackers(source_text, config)
            self._tracker_cache.clear()
            self._tracker_cache[key] = tracker
        return tracker

    @staticmethod
    def _manual_scope(folder: str, source: str) -> tuple[str, str]:
        return os.path.normcase(str(Path(folder).expanduser().resolve())), str(source or "").strip()

    def _build_preview(
        self,
        folder: str,
        source: str,
        *,
        tracker_override: TrackerData | None,
        manual_matches: dict[str, int] | None = None,
        title_overrides: dict[str, str] | None = None,
        tag_overrides: dict[str, dict[str, str]] | None = None,
        cover_overrides: dict[str, str] | None = None,
        restore_manual: bool = False,
    ) -> dict[str, Any]:
        config = self.reload_config()
        folder_text = str(folder or "").strip().strip('"')
        source_text = str(source or "").strip()
        if not folder_text:
            raise PreviewError("Choose a music folder first.")
        if not source_text:
            raise TrackerError("Enter at least one tracker link or CSV path.")

        tracker = (
            tracker_override
            if tracker_override is not None
            else self._load_session_trackers(source_text, config)
        )
        manual_overrides = dict(manual_matches or {})
        title_overrides_map = dict(title_overrides or {})
        tag_overrides_map = {
            str(file_id): {str(key): str(value) for key, value in (values or {}).items()}
            for file_id, values in (tag_overrides or {}).items()
            if isinstance(values, dict)
        }
        cover_overrides_map = {
            str(file_id): str(path) for file_id, path in (cover_overrides or {}).items() if str(path or "").strip()
        }
        rows_by_number = {row.row_number: row for row in tracker.rows}
        cover_lookup, cover_warnings = self._load_covers(config)
        cover_cache: dict[str, CoverImage] = {}
        override_cover_lookup: dict[str, CoverImage] = {}
        override_cover_warnings: list[str] = []
        for file_id, path in list(cover_overrides_map.items()):
            try:
                override_cover_lookup[file_id] = load_cover(path, base_dir=self.config_path.parent)
            except CoverError as exc:
                override_cover_warnings.append(
                    f"Custom cover skipped for {file_id}: {exc} Choose the image again."
                )
                cover_overrides_map.pop(file_id, None)
        eras = self._eras_from_tracker(tracker)
        cover_scopes = self._cover_scopes_from_tracker(tracker, config)
        root, audio_paths = scan_audio_files(folder_text, config.extensions)
        if restore_manual:
            folder_key, source_key = self._manual_scope(str(root), source_text)
            for (picked_folder, picked_source, relative), row_number in self._manual_picks.items():
                if picked_folder == folder_key and picked_source == source_key:
                    manual_overrides[relative] = row_number
        matcher = TrackerMatcher(tracker, config)
        managed_keys = list(config.tag_rules)
        if "year" not in managed_keys:
            managed_keys.append("year")
        plan_rows: dict[str, _PlanRow] = {}
        rows: list[dict[str, Any]] = []
        warnings: list[str] = [
            f"Tracker skipped — {issue['label']}: {issue['message']} The remaining trackers still loaded."
            for issue in tracker.issues
        ] + cover_warnings + override_cover_warnings

        for path in audio_paths:
            relative = path.relative_to(root).as_posix()
            try:
                info = read_audio_info(path)
            except AudioError as exc:
                warnings.append(f"Skipped {relative}: {exc}")
                continue
            except Exception as exc:  # a damaged file must not abort the whole preview
                logger.exception("Unexpected error reading %s", path)
                warnings.append(f"Skipped {relative}: {exc}")
                continue

            manual_row_number = manual_overrides.get(relative)
            if manual_row_number in rows_by_number:
                manual_row = rows_by_number[manual_row_number]
                match = MatchResult(
                    method="manual",
                    label="Manual pick",
                    confidence="high",
                    detail=(
                        f"Assigned by hand to {manual_row.tracker_label} row {manual_row_number}."
                        if manual_row.tracker_label
                        else f"Assigned by hand to tracker row {manual_row_number}."
                    ),
                    row=manual_row,
                )
            else:
                match = matcher.match(path.name, info.duration_seconds)
            rows.append(
                self._preview_row(
                    info=info,
                    relative=relative,
                    root=root,
                    match=match,
                    managed_keys=managed_keys,
                    config=config,
                    cover_lookup=cover_lookup,
                    cover_cache=cover_cache,
                    plan_rows=plan_rows,
                    title_override=title_overrides_map.get(relative),
                    tag_overrides=tag_overrides_map.get(relative),
                    override_cover=override_cover_lookup.get(relative),
                    override_cover_path=cover_overrides_map.get(relative, ""),
                )
            )

        if not audio_paths:
            warnings.append(
                f"No supported audio files were found in this folder. Supported types: {', '.join(config.extensions)}."
            )

        stats = self._preview_stats(rows)
        preview_id = uuid.uuid4().hex[:12]
        preview: dict[str, Any] = {
            "preview_id": preview_id,
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "folder": str(root),
            "source": source_text,
            "meta": self.meta(),
            "eras": eras,
            "cover_scopes": cover_scopes,
            "tracker": {
                "label": tracker.label,
                "kind": tracker.kind,
                "trackers": tracker.tracker_infos,
                "source": tracker.source,
                "resolved_source": tracker.resolved_source,
                "row_count": len(tracker.rows),
                "total_rows": tracker.total_rows,
                "skipped_rows": tracker.skipped_rows,
                "header_row": tracker.header_row,
                "columns": dict(tracker.columns),
                "issues": list(tracker.issues),
            },
            "stats": stats,
            "warnings": warnings,
            "rows": rows,
        }
        self._last = {
            "preview": preview,
            "plan_rows": plan_rows,
            "tracker": tracker,
            "folder": str(root),
            "source": source_text,
            "manual_matches": manual_overrides,
            "title_overrides": title_overrides_map,
            "tag_overrides": tag_overrides_map,
            "cover_overrides": cover_overrides_map,
        }
        self._write_state(str(root), source_text, eras, cover_scopes)
        return preview

    def manual_match(self, preview_id: str, file_id: str, row_number: Any = None) -> dict[str, Any]:
        """Assign a tracker row by hand, or clear the override with ``None``."""

        last = self._last
        if last is None or str(preview_id) != last["preview"]["preview_id"]:
            raise PreviewError("This preview is out of date. Build a new preview before changing a match.")
        file_key = str(file_id)
        if not any(row["id"] == file_key for row in last["preview"]["rows"]):
            raise PreviewError("That file is not part of the current preview. Build a new preview.")
        overrides = dict(last.get("manual_matches", {}))
        title_overrides = dict(last.get("title_overrides", {}))
        tag_overrides = dict(last.get("tag_overrides", {}))
        cover_overrides = dict(last.get("cover_overrides", {}))
        if row_number is None:
            overrides.pop(file_key, None)
        else:
            if isinstance(row_number, bool):
                raise PreviewError("Choose a tracker row to assign.")
            try:
                selected_number = int(row_number)
            except (TypeError, ValueError) as exc:
                raise PreviewError("Choose a tracker row to assign.") from exc
            available = {row.row_number for row in last["tracker"].rows}
            if selected_number not in available:
                raise PreviewError("That tracker row is not available in this preview. Build a new preview.")
            overrides[file_key] = selected_number
        # A title variant belongs to the previously matched row; a new match starts fresh.
        title_overrides.pop(file_key, None)
        tag_overrides.pop(file_key, None)
        cover_overrides.pop(file_key, None)
        folder_key, source_key = self._manual_scope(last["folder"], last["source"])
        pick_key = (folder_key, source_key, file_key)
        if row_number is None:
            self._manual_picks.pop(pick_key, None)
        else:
            self._manual_picks[pick_key] = overrides[file_key]
        return self._build_preview(
            last["folder"],
            last["source"],
            tracker_override=last["tracker"],
            manual_matches=overrides,
            title_overrides=title_overrides,
            tag_overrides=tag_overrides,
            cover_overrides=cover_overrides,
        )

    def set_title_variant(self, preview_id: str, file_id: str, alias: Any = None) -> dict[str, Any]:
        """Use a tracker alternate title for the Title tag of one matched file."""

        last = self._last
        if last is None or str(preview_id) != last["preview"]["preview_id"]:
            raise PreviewError("This preview is out of date. Build a new preview before changing a title.")
        file_key = str(file_id)
        current = next((row for row in last["preview"]["rows"] if row["id"] == file_key), None)
        if current is None:
            raise PreviewError("That file is not part of the current preview. Build a new preview.")
        tracker = current.get("tracker")
        if not tracker:
            raise PreviewError("Pick a tracker row for this file before choosing a title.")
        overrides = dict(last.get("title_overrides", {}))
        if alias is None or not str(alias).strip():
            overrides.pop(file_key, None)
        else:
            alias_text = str(alias).strip()
            if alias_text not in tracker.get("aliases", []):
                raise PreviewError("That alternate title is not available for this tracker row.")
            overrides[file_key] = alias_text
        return self._build_preview(
            last["folder"],
            last["source"],
            tracker_override=last["tracker"],
            manual_matches=last.get("manual_matches", {}),
            title_overrides=overrides,
            tag_overrides=last.get("tag_overrides", {}),
            cover_overrides=last.get("cover_overrides", {}),
        )

    def set_row_overrides(
        self,
        preview_id: str,
        file_id: str,
        tags: Any = None,
        cover_path: Any = None,
    ) -> dict[str, Any]:
        """Set per-file tag values and/or a custom cover, then refresh the preview."""

        last = self._last
        if last is None or str(preview_id) != last["preview"]["preview_id"]:
            raise PreviewError("This preview is out of date. Build a new preview before editing a file.")
        file_key = str(file_id)
        current = next((row for row in last["preview"]["rows"] if row["id"] == file_key), None)
        if current is None:
            raise PreviewError("That file is not part of the current preview. Build a new preview.")
        config = self.config or self.reload_config()
        managed_keys = set(config.tag_rules)
        managed_keys.add("year")
        tag_overrides = {key: dict(value) for key, value in last.get("tag_overrides", {}).items()}
        cover_overrides = dict(last.get("cover_overrides", {}))
        if tags is not None:
            if not isinstance(tags, dict):
                raise PreviewError("Tag overrides must be a mapping of tag names to values.")
            auto_tags = current.get("auto_tags") or {}
            current_tags = current.get("current_tags") or {}
            cleaned: dict[str, str] = {}
            for raw_key, raw_value in tags.items():
                key = str(raw_key)
                if key not in managed_keys:
                    raise PreviewError(f"{key!r} is not a tag TagDeck manages in config.toml.")
                if isinstance(raw_value, (dict, list, bool)):
                    raise PreviewError(f"The value for {key!r} must be text.")
                value = "" if raw_value is None else str(raw_value).strip()
                if len(value) > 4000:
                    raise PreviewError(f"The value for {key!r} is too long.")
                baseline = str(auto_tags[key]) if key in auto_tags else str(current_tags.get(key, ""))
                if value != baseline:
                    cleaned[key] = value
            if cleaned:
                tag_overrides[file_key] = cleaned
            else:
                tag_overrides.pop(file_key, None)
        if cover_path is not None:
            path = str(cover_path or "").strip()
            if not path:
                cover_overrides.pop(file_key, None)
            else:
                try:
                    load_cover(path, base_dir=self.config_path.parent)
                except CoverError as exc:
                    raise CoverError(f"Could not use that cover: {exc}") from exc
                cover_overrides[file_key] = path
        return self._build_preview(
            last["folder"],
            last["source"],
            tracker_override=last["tracker"],
            manual_matches=last.get("manual_matches", {}),
            title_overrides=last.get("title_overrides", {}),
            tag_overrides=tag_overrides,
            cover_overrides=cover_overrides,
        )

    @staticmethod
    def _fold_search(value: str) -> str:
        text = unicodedata.normalize("NFKC", value or "")
        text = unicodedata.normalize("NFKD", text)
        text = "".join(char for char in text if unicodedata.category(char) != "Mn")
        return text.casefold()

    def search_tracker(self, preview_id: str, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search the current preview's tracker rows for the manual picker."""

        last = self._last
        if last is None or str(preview_id) != last["preview"]["preview_id"]:
            raise PreviewError("This preview is out of date. Build a new preview before searching.")
        text = self._fold_search(str(query or "")).strip()
        if not text:
            return []
        tokens = text.split()[:8]
        try:
            max_results = max(1, min(int(limit), 50))
        except (TypeError, ValueError):
            max_results = 20
        ranked: list[tuple[tuple[int, int], dict[str, Any]]] = []
        for row in last["tracker"].rows:
            haystack = self._fold_search(
                " ".join(
                    [
                        row.title,
                        row.original_filename,
                        row.artist,
                        row.tracker_label,
                        " ".join(row.aliases),
                        row.features,
                        row.era,
                        row.album,
                        row.fields.get("year", ""),
                        row.fields.get("genre", ""),
                    ]
                )
            )
            if not all(token in haystack for token in tokens):
                continue
            folded_title = self._fold_search(row.title)
            folded_original = self._fold_search(row.original_filename)
            if folded_title.startswith(text):
                rank = 0
            elif text in folded_title:
                rank = 1
            elif folded_original and text in folded_original:
                rank = 2
            else:
                rank = 3
            ranked.append(
                (
                    (rank, row.row_number),
                    {
                        "row_number": row.row_number,
                        "title": row.title,
                        "artist": row.artist,
                        "tracker_label": row.tracker_label,
                        "features": row.features,
                        "era": row.era,
                        "length_seconds": row.length_seconds,
                        "original_filename": row.original_filename,
                        "aliases": list(row.aliases),
                    },
                )
            )
        ranked.sort(key=lambda pair: pair[0])
        return [item for _, item in ranked[:max_results]]

    def search_artists(self, query: str, limit: int = 25) -> list[dict[str, Any]]:
        """Search the public ArtistGrid directory for the tracker picker."""

        directory_url = self.config.artistgrid_directory_url if self.config else None
        return search_directory(
            str(query or ""),
            limit=limit,
            data_dir=self.data_dir,
            directory_url=directory_url,
        )

    def pull_tracker_cover(self, preview_id: str, scope_key: str) -> dict[str, Any]:
        """Download the era's cover art from the loaded tracker's Art tab."""

        last = self._last
        if last is None or str(preview_id) != last["preview"]["preview_id"]:
            raise CoverError("This preview is out of date. Build a new preview before pulling a cover.")
        scope = next(
            (item for item in last["preview"].get("cover_scopes", []) if item.get("key") == scope_key),
            None,
        )
        if scope is None:
            raise CoverError("That era is not part of the current preview. Build a new preview first.")
        info = next(
            (
                item
                for item in last["preview"].get("tracker", {}).get("trackers", [])
                if item.get("label") == scope.get("tracker_label")
            ),
            None,
        )
        if info is None or not info.get("source"):
            raise CoverError("No loaded tracker matches that era.")
        from .artwork import fetch_tracker_cover

        try:
            found = fetch_tracker_cover(info["source"], scope.get("era", ""), self.covers_dir)
        except CoverError:
            raise
        except Exception as exc:
            raise CoverError(f"Could not pull artwork from the tracker: {exc}") from exc
        return {"scope_key": scope_key, **found}

    # -------------------------------------------------------------- conversion
    def convert_all(self, preview_id: str, target: str) -> dict[str, Any]:
        """Convert every scanned file in the current preview folder."""

        last = self._last
        if last is None or str(preview_id) != last["preview"]["preview_id"]:
            raise PreviewError("This preview is out of date. Build a new preview before converting.")
        target_key = str(target or "").strip().lower()
        if target_key not in CONVERSION_FORMATS:
            raise ConversionError("Choose MP3 or M4A as the conversion format.")
        config = self.config
        if config is None:
            config = self.reload_config()
        result = convert_folder(last["folder"], target_key, config.extensions)
        job_id = uuid.uuid4().hex[:12]
        created_at = datetime.now().astimezone()
        result["job_id"] = job_id
        result["created_at"] = created_at.isoformat(timespec="seconds")
        eligible = [
            item
            for item in result["results"]
            if item["status"] in {"converted", "copied"}
        ]
        result["can_delete_originals"] = bool(eligible) and not any(
            any(part.casefold() == CONVERTED_DIR_NAME.casefold() for part in Path(item["source_path"]).parts[:-1])
            for item in eligible
        )
        report_path, report_warning = self._write_conversion_report(result, created_at)
        result["report_path"] = report_path
        result["report_warning"] = report_warning
        self._last_conversion = {
            "id": job_id,
            "folder": last["folder"],
            "output_dir": result["output_dir"],
            "results": result["results"],
            "report_path": report_path,
        }
        return result

    def delete_conversion_originals(self, job_id: Any) -> dict[str, Any]:
        """Delete originals only for a stored conversion and verified outputs."""

        job = self._last_conversion
        if job is None or str(job_id) != job["id"]:
            raise ConversionError(
                "That conversion is no longer available. Run the conversion again before deleting originals."
            )
        folder = Path(job["folder"]).resolve()
        converted_root = Path(job.get("output_dir") or (folder / CONVERTED_DIR_NAME)).resolve()
        deleted: list[str] = []
        failed: list[dict[str, str]] = []
        already_missing = 0
        for item in job["results"]:
            if item["status"] not in {"converted", "copied"}:
                continue
            relative = item["relative_path"]
            source = Path(item["source_path"]).resolve()
            output = Path(item["output_path"]).resolve()
            try:
                source.relative_to(folder)
                output.relative_to(converted_root)
                if source == output or any(
                    part.casefold() == CONVERTED_DIR_NAME.casefold() for part in source.parts[:-1]
                ):
                    raise ConversionError("Refusing to delete a file outside the original music folder.")
                if not output.is_file() or output.stat().st_size <= 0:
                    raise ConversionError("The converted copy is missing or empty.")
                if not source.exists():
                    already_missing += 1
                    continue
                source.unlink()
                deleted.append(relative)
            except Exception as exc:
                failed.append({"relative_path": relative, "error": str(exc)})
        remaining = 0
        for item in job["results"]:
            if item["status"] in {"converted", "copied"} and Path(item["source_path"]).exists():
                remaining += 1
        created_at = datetime.now().astimezone()
        report_path, report_warning = self._write_deletion_report(
            job_id=job["id"],
            folder=str(folder),
            output_dir=str(converted_root),
            deleted=deleted,
            failed=failed,
            already_missing=already_missing,
            remaining=remaining,
            created_at=created_at,
        )
        return {
            "ok": True,
            "job_id": job["id"],
            "deleted": deleted,
            "failed": failed,
            "already_missing": already_missing,
            "remaining_originals": remaining,
            "report_path": report_path,
            "report_warning": report_warning,
        }

    # ------------------------------------------------------------------- sending
    def zip_preview(self, preview_id: str, ids: Any = None) -> dict[str, Any]:
        """Zip selected preview files, or every preview file when ``ids`` is omitted."""

        last = self._last
        if last is None or str(preview_id) != last["preview"]["preview_id"]:
            raise PreviewError("This preview is out of date. Build a new preview before zipping.")
        rows = last["preview"]["rows"]
        if not rows:
            raise SendError("There are no files in this preview to zip.")
        if ids is None:
            selected_rows = rows
        else:
            if not isinstance(ids, list) or not ids:
                raise SendError("Select at least one file to zip.")
            if len(ids) > 100_000:
                raise SendError("Too many files were selected to zip.")
            rows_by_id = {row["id"]: row for row in rows}
            selected_ids: set[str] = set()
            for raw_id in ids:
                row_id = str(raw_id)
                if row_id not in rows_by_id:
                    raise SendError(f"{row_id!r} is not part of the current preview. Build a new preview first.")
                selected_ids.add(row_id)
            selected_rows = [row for row in rows if row["id"] in selected_ids]
        root = Path(last["folder"]).resolve()
        safe_name = "".join(char if char.isalnum() or char in "-_" else "-" for char in (root.name or "TagDeck")).strip("-")
        safe_name = safe_name or "TagDeck"
        exports_dir = self.data_dir / "exports"
        exports_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
        zip_path = exports_dir / f"TagDeck-{safe_name}-{stamp}.zip"
        if zip_path.exists():
            zip_path = exports_dir / f"TagDeck-{safe_name}-{stamp}-{uuid.uuid4().hex[:6]}.zip"
        temp = zip_path.with_suffix(".zip.tmp")
        count = 0
        try:
            with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_STORED) as archive:
                for row in selected_rows:
                    source = (root / row["relative_path"]).resolve()
                    try:
                        source.relative_to(root)
                    except ValueError as exc:
                        raise SendError("A preview file is outside the music folder.") from exc
                    if not source.is_file():
                        raise SendError(f"{row['relative_path']} no longer exists. Build a new preview first.")
                    archive.write(source, row["relative_path"].replace("\\", "/"))
                    count += 1
            os.replace(temp, zip_path)
        except Exception:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        size_bytes = zip_path.stat().st_size
        return {
            "zip_path": str(zip_path),
            "filename": zip_path.name,
            "count": count,
            "size_bytes": size_bytes,
            "size_text": _format_size(size_bytes),
            "folder": str(root),
            "exports_dir": str(exports_dir),
        }

    def taildrop_targets(self) -> list[dict[str, str]]:
        return list_taildrop_targets()

    def send_zip(self, zip_path: Any, target: Any) -> dict[str, Any]:
        path = Path(str(zip_path or "")).expanduser().resolve()
        exports_dir = (self.data_dir / "exports").resolve()
        try:
            path.relative_to(exports_dir)
        except ValueError as exc:
            raise SendError("Choose a zip archive created by TagDeck's Zip & send window.") from exc
        return send_taildrop(path, str(target or ""))

    def _write_conversion_report(
        self,
        result: dict[str, Any],
        created_at: datetime,
    ) -> tuple[str, str]:
        reports_dir = self.data_dir / "reports"
        stamp = created_at.strftime("%Y%m%d-%H%M%S")
        report_path = reports_dir / f"tagdeck-conversion-{stamp}.json"
        if report_path.exists():
            report_path = reports_dir / f"tagdeck-conversion-{stamp}-{uuid.uuid4().hex[:6]}.json"
        payload = {
            "app": "TagDeck",
            "version": __version__,
            "created_at": created_at.isoformat(timespec="seconds"),
            "folder": result["folder"],
            "target": result["target"],
            "label": result["label"],
            "quality": result["quality"],
            "output_dir": result["output_dir"],
            "summary": result["summary"],
            "rows": result["results"],
        }
        try:
            reports_dir.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
            return str(report_path), ""
        except OSError as exc:
            logger.warning("Could not write conversion report", exc_info=True)
            return "", f"The conversion report could not be saved: {exc}"

    def _write_deletion_report(
        self,
        *,
        job_id: str,
        folder: str,
        output_dir: str,
        deleted: list[str],
        failed: list[dict[str, str]],
        already_missing: int,
        remaining: int,
        created_at: datetime,
    ) -> tuple[str, str]:
        reports_dir = self.data_dir / "reports"
        stamp = created_at.strftime("%Y%m%d-%H%M%S")
        report_path = reports_dir / f"tagdeck-deletion-{stamp}.json"
        if report_path.exists():
            report_path = reports_dir / f"tagdeck-deletion-{stamp}-{uuid.uuid4().hex[:6]}.json"
        payload = {
            "app": "TagDeck",
            "version": __version__,
            "created_at": created_at.isoformat(timespec="seconds"),
            "job_id": job_id,
            "folder": folder,
            "output_dir": output_dir,
            "deleted": deleted,
            "failed": failed,
            "already_missing": already_missing,
            "remaining_originals": remaining,
        }
        try:
            reports_dir.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
            return str(report_path), ""
        except OSError as exc:
            logger.warning("Could not write deletion report", exc_info=True)
            return "", f"The deletion report could not be saved: {exc}"

    @staticmethod
    def _eras_from_tracker(tracker: TrackerData) -> list[str]:
        eras: list[str] = []
        seen: set[str] = set()
        for era in [row.era for row in tracker.rows]:
            key = _era_key(era)
            if era and key not in seen:
                seen.add(key)
                eras.append(era)
        return eras

    @staticmethod
    def _cover_scopes_from_tracker(tracker: TrackerData, config: AppConfig) -> list[dict[str, str]]:
        scopes: list[dict[str, str]] = []
        seen: set[str] = set()
        for row in tracker.rows:
            if not row.era:
                continue
            label = " ".join((row.tracker_label or "").split())
            key = _cover_scope_key(label, row.era)
            norm = _era_key(key)
            if norm in seen:
                continue
            seen.add(norm)
            scope = {
                "key": key,
                "tracker_label": label,
                "era": row.era,
                "artist": label,
            }
            scopes.append(scope)
        existing_eras = {_era_key(scope["era"]) for scope in scopes if scope["era"]}
        for key in config.covers:
            norm = _era_key(key)
            if norm in seen:
                continue
            if norm in existing_eras:
                # Legacy bare-era covers are applied as fallbacks to every matching scope.
                continue
            scopes.append({"key": key, "tracker_label": "", "era": key, "artist": ""})
            seen.add(norm)
        return scopes

    def _load_covers(self, config: AppConfig) -> tuple[dict[str, str], list[str]]:
        covers: dict[str, str] = {}
        warnings: list[str] = []
        base_dir = self.config_path.parent
        for era, raw_path in config.covers.items():
            try:
                covers[_era_key(era)] = str(validate_cover(raw_path, base_dir=base_dir))
            except CoverError as exc:
                warnings.append(
                    f"Cover skipped for era {era!r}: {exc} Reassign it in Settings → Era covers."
                )
        return covers, warnings

    def _preview_row(
        self,
        *,
        info: AudioFileInfo,
        relative: str,
        root: Path,
        match: MatchResult,
        managed_keys: list[str],
        config: AppConfig,
        cover_lookup: dict[str, str],
        cover_cache: dict[str, CoverImage],
        plan_rows: dict[str, _PlanRow],
        title_override: str | None = None,
        tag_overrides: dict[str, str] | None = None,
        override_cover: CoverImage | None = None,
        override_cover_path: str = "",
    ) -> dict[str, Any]:
        planned: dict[str, str] = {}
        changes: list[dict[str, str]] = []
        tracker_fields: dict[str, Any] | None = None
        fallback_title = ""
        fallback_artist = ""
        fallback_era = ""
        display_title = ""
        display_artist = ""
        display_era = ""
        cover: CoverImage | None = None
        cover_change: CoverImage | None = None
        cover_info: dict[str, Any] = {
            "assigned": False,
            "embedded": bool(info.cover_sha256),
            "filename": "",
            "mime": "",
            "changed": False,
            "overridden": False,
        }

        if match.row is not None:
            row: TrackerRow = match.row
            selected_variant = title_override if title_override in row.aliases else ""
            tag_row = (
                replace(row, title=selected_variant, fields={**row.fields, "title": selected_variant})
                if selected_variant
                else row
            )
            planned = planned_tag_values(tag_row, config)
            tracker_fields = row.summary()
            tracker_fields["fields"] = dict(row.fields)
            tracker_fields["feature_note"] = row.feature_note
            tracker_fields["aliases"] = list(row.aliases)
            tracker_fields["title_variant"] = selected_variant
            tracker_fields["original_title"] = row.title
            fallback_title, fallback_artist, fallback_era = tag_row.title, row.artist, row.era
            if row.era:
                cover_path = ""
                if row.tracker_label:
                    cover_path = cover_lookup.get(_era_key(_cover_scope_key(row.tracker_label, row.era)), "")
                if not cover_path:
                    cover_path = cover_lookup.get(_era_key(row.era), "")
                if cover_path:
                    cover = cover_cache.get(cover_path)
                    if cover is None:
                        try:
                            cover = load_cover(cover_path)
                        except CoverError:
                            cover = None
                        else:
                            cover_cache[cover_path] = cover

        auto_tags = dict(planned)
        effective_overrides: dict[str, str] = {}
        for key, value in (tag_overrides or {}).items():
            if key in managed_keys:
                planned[key] = str(value) if value is not None else ""
                effective_overrides[key] = planned[key]
        if override_cover is not None:
            cover = override_cover
        display_title = planned.get("title") or fallback_title
        display_artist = planned.get("artist") or fallback_artist
        display_era = planned.get("album") or fallback_era

        for key in managed_keys:
            if key not in planned:
                continue
            old_value = info.current_tags.get(key, "")
            new_value = planned[key]
            if old_value != new_value:
                changes.append(
                    {
                        "key": key,
                        "label": TAG_LABELS.get(key, key),
                        "old": old_value,
                        "new": new_value,
                        "action": "clear" if not new_value else "set",
                    }
                )
        if cover is not None:
            already_matches = info.cover_sha256 == cover.sha256 and info.cover_mime == cover.mime
            cover_info = {
                "assigned": True,
                "embedded": bool(info.cover_sha256),
                "filename": cover.filename,
                "mime": cover.mime,
                "changed": not already_matches,
                "overridden": override_cover is not None,
            }
            if not already_matches:
                changes.append(
                    {
                        "key": "__cover__",
                        "label": "Cover art",
                        "old": "Existing cover" if info.cover_sha256 else "Not set",
                        "new": cover.filename,
                        "action": "set",
                    }
                )
                cover_change = cover

        selectable = bool(changes)
        current = {key: info.current_tags.get(key, "") for key in managed_keys}
        directory = info.path.parent.relative_to(root).as_posix()
        serialised: dict[str, Any] = {
            "id": relative,
            "relative_path": relative,
            "filename": info.path.name,
            "directory": directory if directory != "." else "",
            "extension": info.path.suffix.lower().lstrip("."),
            "size_bytes": info.size_bytes,
            "size_text": _format_size(info.size_bytes),
            "duration_seconds": round(info.duration_seconds, 3) if info.duration_seconds is not None else None,
            "duration_text": format_duration(info.duration_seconds),
            "current_tags": current,
            "new_tags": planned,
            "auto_tags": auto_tags,
            "overrides": {
                "tags": sorted(effective_overrides),
                "cover": override_cover is not None,
                "cover_path": override_cover_path if override_cover is not None else "",
            },
            "changes": changes,
            "match": {
                "method": match.method,
                "label": match.label,
                "confidence": match.confidence,
                "detail": match.detail,
                "score": match.score,
                "candidates": [candidate.to_dict() for candidate in match.candidates],
            },
            "tracker": tracker_fields,
            "display_title": display_title,
            "display_artist": display_artist,
            "display_era": display_era,
            "cover": cover_info,
            "selectable": selectable,
            "selected": selectable,
            "up_to_date": bool(match.row is not None and not changes and info.cover_sha256),
        }
        if selectable:
            plan_rows[relative] = _PlanRow(
                id=relative,
                path=info.path,
                relative_path=relative,
                mtime_ns=info.mtime_ns,
                size_bytes=info.size_bytes,
                values=planned,
                cover=cover_change,
                selectable=True,
                serialised=serialised,
            )
        return serialised

    @staticmethod
    def _preview_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
        ready = sum(1 for row in rows if row["selectable"])
        up_to_date = sum(1 for row in rows if row["up_to_date"])
        review = sum(1 for row in rows if row["match"]["method"] == "ambiguous")
        unmatched = sum(1 for row in rows if row["match"]["method"] == "none")
        fields_ready = sum(len(row["changes"]) for row in rows if row["selectable"])
        matched = ready + up_to_date
        return {
            "scanned": len(rows),
            "matched": matched,
            "ready": ready,
            "up_to_date": up_to_date,
            "review": review,
            "unmatched": unmatched,
            "fields_ready": fields_ready,
        }

    # ------------------------------------------------------------------- apply
    def apply(self, preview_id: str, ids: Any) -> dict[str, Any]:
        last = self._last
        if last is None or preview_id != last["preview"]["preview_id"]:
            raise PreviewError("This preview is out of date. Build a new preview before writing tags.")
        if not isinstance(ids, list) or not ids:
            raise PreviewError("Select at least one matched file with changes to write.")
        if len(ids) > 100_000:
            raise PreviewError("Too many files were selected.")
        plan_rows: dict[str, _PlanRow] = last["plan_rows"]
        selected: list[_PlanRow] = []
        seen: set[str] = set()
        for raw_id in ids:
            row_id = str(raw_id)
            if row_id in seen:
                continue
            seen.add(row_id)
            plan = plan_rows.get(row_id)
            if plan is None:
                raise PreviewError(
                    f"{row_id!r} has no pending tag changes in this preview. Build a new preview and try again."
                )
            selected.append(plan)
        if not selected:
            raise PreviewError("Select at least one matched file with changes to write.")

        now = datetime.now().astimezone()
        results: list[dict[str, Any]] = []
        report_rows: list[dict[str, Any]] = []
        for plan in selected:
            row_details = plan.serialised
            try:
                stat = plan.path.stat()
                if stat.st_size != plan.size_bytes or stat.st_mtime_ns != plan.mtime_ns:
                    raise PreviewError(
                        "The file changed since this preview was built. Build a new preview before writing it."
                    )
                write_tags(plan.path, plan.values, cover=plan.cover)
                written_fields = list(plan.values.keys()) + (["__cover__"] if plan.cover is not None else [])
                result = {
                    "id": plan.id,
                    "relative_path": plan.relative_path,
                    "ok": True,
                    "error": "",
                    "fields_written": written_fields,
                }
            except Exception as exc:
                if not isinstance(exc, TagDeckError):
                    logger.exception("Unexpected error writing %s", plan.path)
                result = {
                    "id": plan.id,
                    "relative_path": plan.relative_path,
                    "ok": False,
                    "error": str(exc),
                    "fields_written": [],
                }
            results.append(result)
            report_rows.append(
                {
                    "relative_path": plan.relative_path,
                    "absolute_path": str(plan.path),
                    "tracker_row": row_details["tracker"]["row_number"] if row_details.get("tracker") else None,
                    "tracker_title": row_details["tracker"]["title"] if row_details.get("tracker") else None,
                    "cover_change": row_details.get("cover", {}).get("changed", False),
                    "cover_file": row_details.get("cover", {}).get("filename", ""),
                    "changes": row_details["changes"],
                    "result": result["ok"],
                    "error": result["error"],
                }
            )

        updated = sum(1 for result in results if result["ok"])
        failed = len(results) - updated
        fields_written = sum(len(result["fields_written"]) for result in results if result["ok"])
        summary = {
            "selected": len(selected),
            "updated": updated,
            "failed": failed,
            "fields_written": fields_written,
        }
        report_path, report_warning = self._write_report(
            last=last,
            created_at=now,
            rows=report_rows,
            summary=summary,
        )

        refreshed: dict[str, Any] | None = None
        refresh_error = ""
        try:
            refreshed = self._build_preview(
                last["folder"],
                last["source"],
                tracker_override=last["tracker"],
                manual_matches=last.get("manual_matches", {}),
                title_overrides=last.get("title_overrides", {}),
                tag_overrides=last.get("tag_overrides", {}),
                cover_overrides=last.get("cover_overrides", {}),
            )
        except Exception as exc:
            refresh_error = str(exc)
            logger.exception("Could not refresh preview after applying tags")
        return {
            "ok": True,
            "results": results,
            "summary": summary,
            "report_path": report_path,
            "report_warning": report_warning,
            "preview": refreshed,
            "refresh_error": refresh_error,
        }

    def _write_report(
        self,
        *,
        last: dict[str, Any],
        created_at: datetime,
        rows: list[dict[str, Any]],
        summary: dict[str, Any],
    ) -> tuple[str, str]:
        reports_dir = self.data_dir / "reports"
        stamp = created_at.strftime("%Y%m%d-%H%M%S")
        report_path = reports_dir / f"tagdeck-report-{stamp}.json"
        if report_path.exists():
            report_path = reports_dir / f"tagdeck-report-{stamp}-{uuid.uuid4().hex[:6]}.json"
        report = {
            "app": "TagDeck",
            "version": __version__,
            "created_at": created_at.isoformat(timespec="seconds"),
            "folder": last["folder"],
            "tracker_source": last["source"],
            "tracker_resolved_source": last["preview"]["tracker"]["resolved_source"],
            "config_path": str(self.config_path),
            "summary": summary,
            "rows": rows,
        }
        try:
            reports_dir.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
            return str(report_path), ""
        except OSError as exc:
            logger.warning("Could not write tag report", exc_info=True)
            return "", f"The tag report could not be saved: {exc}"
