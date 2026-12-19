"""Desktop entry point: start the local pywebview window."""

from __future__ import annotations

import argparse
import logging
import sys
import ctypes
from pathlib import Path

from .api import Api
from .paths import get_asset_dir, get_config_path, get_data_dir, get_ui_dir
from .service import TagDeckService


def _setup_logging() -> None:
    try:
        data_dir = get_data_dir()
        data_dir.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=str(data_dir / "tagdeck.log"),
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
    except OSError:
        logging.basicConfig(level=logging.INFO)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="TagDeck", description="Preview-first audio tagging from tracker CSVs.")
    parser.add_argument("--config", help="Path to a config.toml (defaults to the project's config.toml).")
    parser.add_argument("--debug", action="store_true", help="Enable the webview developer console.")
    return parser


def _show_startup_error(message: str) -> None:
    print(f"TagDeck could not start: {message}", file=sys.stderr)
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(None, message, "TagDeck could not start", 0x10)
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _setup_logging()
    try:
        import webview

        config_path = get_config_path(args.config)
        index_path = (get_ui_dir() / "index.html").resolve()
        if not index_path.exists():
            raise FileNotFoundError(f"UI files are missing: {index_path}")

        service = TagDeckService(config_path)
        api = Api(service)
        window = webview.create_window(
            "TagDeck",
            url=str(index_path),
            js_api=api,
            width=1260,
            height=840,
            min_size=(1040, 700),
            background_color="#F3F1EA",
            text_select=True,
            zoomable=False,
        )
        api._attach(window)
        icon_path = Path(get_asset_dir()) / "tagdeck.ico"
        webview.start(
            debug=args.debug,
            icon=str(icon_path) if icon_path.exists() else None,
            private_mode=True,
        )
        return 0
    except Exception as exc:
        logging.exception("TagDeck failed to start")
        _show_startup_error(str(exc))
        return 1
