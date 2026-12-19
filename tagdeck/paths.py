"""Locations for bundled assets, editable config, and per-user app data."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from .errors import ConfigError

APP_NAME = "TagDeck"


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    override = os.environ.get("TAGDECK_DATA_DIR", "").strip()
    if override:
        path = Path(override).expanduser().resolve()
    elif sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        path = Path(base) / APP_NAME
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        path = Path(base) / "tagdeck"
    return path


def get_app_folders(data_dir: str | os.PathLike[str] | None = None) -> dict[str, Path]:
    """Return the app-managed drop folders used until the user picks their own."""

    base = Path(data_dir).expanduser().resolve() if data_dir else get_data_dir()
    return {"music": base / "Music", "covers": base / "Covers"}


def _bundled_default_config() -> Path:
    if getattr(sys, "frozen", False):
        bundle = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return bundle / "config.toml"
    return project_root() / "config.toml"


def get_config_path(explicit: str | os.PathLike[str] | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()

    env_path = os.environ.get("TAGDECK_CONFIG", "").strip()
    if env_path:
        return Path(env_path).expanduser().resolve()

    if getattr(sys, "frozen", False):
        path = get_data_dir() / "config.toml"
        if not path.exists():
            bundled = _bundled_default_config()
            if not bundled.exists():
                raise ConfigError("The bundled config.toml is missing.")
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(bundled, path)
        return path

    return project_root() / "config.toml"


def get_ui_dir() -> Path:
    if getattr(sys, "frozen", False):
        bundle = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return bundle / "ui"
    return project_root() / "tagdeck" / "ui"


def get_asset_dir() -> Path:
    if getattr(sys, "frozen", False):
        bundle = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return bundle / "assets"
    return project_root() / "assets"
