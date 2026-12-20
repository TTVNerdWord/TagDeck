"""The narrow JavaScript-to-Python bridge used by the pywebview UI."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any

import webview

from .covers import load_cover
from .errors import CoverError, TagDeckError
from .service import TagDeckService

logger = logging.getLogger(__name__)

PROJECT_GITHUB_URL = "https://github.com/TTVNerdWord/TagDeck"
PROJECT_WEB_URL = "https://ttvnerdword.github.io/TagDeck/"


def _selected_path(result: Any) -> str:
    if isinstance(result, (list, tuple)):
        return str(result[0]) if result else ""
    if isinstance(result, str):
        return result
    return ""


class Api:
    def __init__(self, service: TagDeckService):
        # pywebview walks every public non-callable attribute when exposing
        # js_api. Keep state private so it never tries to serialise the service
        # or the native Window object.
        self._service = service
        self._window: Any = None
        self._lock = threading.RLock()

    def _attach(self, window: Any) -> None:
        self._window = window

    @staticmethod
    def _failure(exc: Exception, action: str) -> dict[str, Any]:
        if isinstance(exc, TagDeckError):
            return {"ok": False, "error": str(exc)}
        logger.exception("Unexpected error while %s", action)
        return {"ok": False, "error": f"Unexpected error while {action}: {exc}"}

    def bootstrap(self) -> dict[str, Any]:
        try:
            with self._lock:
                return self._service.bootstrap()
        except Exception as exc:
            return self._failure(exc, "loading TagDeck")

    def preview(self, folder: str = "", source: str = "") -> dict[str, Any]:
        try:
            with self._lock:
                preview = self._service.build_preview(str(folder), str(source))
            return {"ok": True, "preview": preview}
        except Exception as exc:
            return self._failure(exc, "building the preview")

    def apply(self, preview_id: str = "", ids: Any = None) -> dict[str, Any]:
        try:
            with self._lock:
                result = self._service.apply(str(preview_id), ids)
            return result
        except Exception as exc:
            return self._failure(exc, "writing tags")

    def manual_match(self, preview_id: str = "", file_id: str = "", row_number: Any = None) -> dict[str, Any]:
        try:
            with self._lock:
                preview = self._service.manual_match(str(preview_id), str(file_id), row_number)
            return {"ok": True, "preview": preview}
        except Exception as exc:
            return self._failure(exc, "changing the match")

    def search_tracker(self, preview_id: str = "", query: str = "", limit: int = 20) -> dict[str, Any]:
        try:
            with self._lock:
                rows = self._service.search_tracker(str(preview_id), str(query), limit)
            return {"ok": True, "rows": rows}
        except Exception as exc:
            return self._failure(exc, "searching the tracker")

    def search_artists(self, query: str = "", limit: int = 25) -> dict[str, Any]:
        try:
            with self._lock:
                rows = self._service.search_artists(str(query), limit)
            return {"ok": True, "rows": rows}
        except Exception as exc:
            return self._failure(exc, "searching ArtistGrid")

    def reload_config(self) -> dict[str, Any]:
        try:
            with self._lock:
                self._service.reload_config()
                return self._service.bootstrap()
        except Exception as exc:
            return self._failure(exc, "reloading config.toml")

    def set_theme(self, theme: str = "") -> dict[str, Any]:
        try:
            with self._lock:
                saved = self._service.set_theme(str(theme))
            return {"ok": True, "theme": saved}
        except Exception as exc:
            return self._failure(exc, "saving the theme")

    def set_title_variant(self, preview_id: str = "", file_id: str = "", alias: Any = None) -> dict[str, Any]:
        try:
            with self._lock:
                preview = self._service.set_title_variant(str(preview_id), str(file_id), alias)
            return {"ok": True, "preview": preview}
        except Exception as exc:
            return self._failure(exc, "changing the title variant")

    def set_row_overrides(
        self,
        preview_id: str = "",
        file_id: str = "",
        tags: Any = None,
        cover_path: Any = None,
    ) -> dict[str, Any]:
        try:
            with self._lock:
                preview = self._service.set_row_overrides(
                    str(preview_id), str(file_id), tags, cover_path
                )
            return {"ok": True, "preview": preview}
        except Exception as exc:
            return self._failure(exc, "editing this file's tags")

    def convert_all(self, preview_id: str = "", target: str = "") -> dict[str, Any]:
        try:
            with self._lock:
                result = self._service.convert_all(str(preview_id), str(target))
            result["ok"] = True
            return result
        except Exception as exc:
            return self._failure(exc, "converting the files")

    def delete_conversion_originals(self, job_id: str = "") -> dict[str, Any]:
        try:
            with self._lock:
                return self._service.delete_conversion_originals(str(job_id))
        except Exception as exc:
            return self._failure(exc, "deleting the original files")

    def zip_preview(self, preview_id: str = "", ids: Any = None) -> dict[str, Any]:
        try:
            with self._lock:
                result = self._service.zip_preview(str(preview_id), ids)
            result["ok"] = True
            return result
        except Exception as exc:
            return self._failure(exc, "zipping the preview files")

    def taildrop_targets(self) -> dict[str, Any]:
        try:
            with self._lock:
                targets = self._service.taildrop_targets()
            return {"ok": True, "targets": targets}
        except Exception as exc:
            return self._failure(exc, "checking Taildrop devices")

    def send_zip(self, zip_path: str = "", target: str = "") -> dict[str, Any]:
        try:
            with self._lock:
                result = self._service.send_zip(zip_path, target)
            result["ok"] = True
            return result
        except Exception as exc:
            return self._failure(exc, "sending the zip through Taildrop")

    def open_folder(self, folder: str = "") -> dict[str, Any]:
        try:
            path = Path(str(folder or "")).expanduser().resolve()
            if not path.is_dir():
                return {"ok": False, "error": "That output folder does not exist."}
            if sys.platform == "win32":
                os.startfile(str(path))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
            return {"ok": True}
        except Exception as exc:
            return self._failure(exc, "opening the output folder")

    def open_external(self, url: str = "") -> dict[str, Any]:
        target = str(url or "").strip()
        allowed = (
            target == PROJECT_GITHUB_URL
            or target.startswith(PROJECT_GITHUB_URL + "/")
            or target.startswith(PROJECT_WEB_URL)
        )
        if not allowed:
            return {"ok": False, "error": "Only TagDeck project and community links can open from the app."}
        try:
            if not webbrowser.open(target, new=2):
                return {"ok": False, "error": "Could not open your web browser."}
            return {"ok": True}
        except Exception as exc:
            return self._failure(exc, "opening the TagDeck website")

    def pull_tracker_cover(self, preview_id: str = "", scope_key: str = "") -> dict[str, Any]:
        try:
            with self._lock:
                result = self._service.pull_tracker_cover(str(preview_id), str(scope_key))
            result["ok"] = True
            return result
        except Exception as exc:
            return self._failure(exc, "pulling a cover from the tracker")

    def update_settings(self, settings: Any = None) -> dict[str, Any]:
        if not isinstance(settings, dict):
            return {"ok": False, "error": "Settings must be sent as an object."}
        allowed = {
            "length_tolerance_seconds",
            "fuzzy_title_threshold",
            "clear_empty_fields",
            "feature_placement",
            "album_mode",
            "album_template",
            "covers",
            "versions_in_title",
        }
        extra = sorted(set(settings) - allowed)
        if extra:
            return {"ok": False, "error": f"Unknown setting(s): {', '.join(extra)}."}
        try:
            with self._lock:
                meta = self._service.update_settings(**settings)
            return {"ok": True, "meta": meta}
        except Exception as exc:
            return self._failure(exc, "saving settings")

    def choose_folder(self, current: str = "") -> dict[str, Any]:
        if not str(current or "").strip():
            current = str(self._service.music_dir)
        return self._choose(
            webview.FileDialog.FOLDER,
            current,
            file_types=(),
        )

    def choose_csv(self, current: str = "") -> dict[str, Any]:
        return self._choose(
            webview.FileDialog.OPEN,
            current,
            file_types=("CSV files (*.csv;*.tsv;*.txt)", "All files (*.*)"),
        )

    def choose_cover(self, current: str = "") -> dict[str, Any]:
        if not str(current or "").strip():
            current = str(self._service.covers_dir)
        return self._choose(
            webview.FileDialog.OPEN,
            current,
            file_types=("Cover images (*.jpg;*.jpeg;*.png)",),
        )

    def _choose(self, dialog_type: Any, current: str, file_types: tuple[str, ...]) -> dict[str, Any]:
        if self._window is None:
            return {"ok": False, "error": "The app window is not ready for a file picker yet."}
        try:
            directory = ""
            raw = str(current or "").strip().strip('"')
            if raw and not raw.lower().startswith(("http://", "https://")):
                candidate = Path(raw).expanduser()
                if candidate.is_file():
                    directory = str(candidate.parent)
                elif candidate.is_dir():
                    directory = str(candidate)
                elif not candidate.suffix:
                    directory = str(candidate.parent if candidate.parent.exists() else "")
            result = self._window.create_file_dialog(
                dialog_type,
                directory=directory,
                allow_multiple=False,
                file_types=file_types,
            )
            return {"ok": True, "path": _selected_path(result)}
        except Exception as exc:
            return self._failure(exc, "opening the file picker")

    def cover_preview(self, path: str = "", thumbnail: bool = False) -> dict[str, Any]:
        try:
            cover = load_cover(str(path))
            return {
                "ok": True,
                "data_uri": cover.thumbnail_data_uri() if thumbnail is True else cover.data_uri(),
                "mime": cover.mime,
                "filename": cover.filename,
            }
        except CoverError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:
            return self._failure(exc, "loading the cover preview")

    def open_config(self) -> dict[str, Any]:
        path = str(self._service.config_path)
        try:
            if sys.platform == "win32":
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
            return {"ok": True}
        except Exception as exc:
            return self._failure(exc, "opening config.toml")
