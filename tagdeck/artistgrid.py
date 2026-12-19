"""ArtistGrid directory helper: find artists and get their Google Sheet links.

ArtistGrid is only used for discovery. TagDeck reads and matches the actual
Google Sheets/CSV trackers, not ArtistGrid's own tracker API.
"""

from __future__ import annotations

import csv
import io
import os
import re
import time
import unicodedata
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from . import __version__
from .config import DEFAULT_ARTISTGRID_DIRECTORY_URL
from .errors import TrackerError
from .tracker import normalize_tracker_url

ARTISTGRID_DIRECTORY_URL = DEFAULT_ARTISTGRID_DIRECTORY_URL
USER_AGENT = f"TagDeck/{__version__} (local desktop music tagger)"
MAX_DIRECTORY_BYTES = 5 * 1024 * 1024
DIRECTORY_MAX_AGE_SECONDS = 24 * 60 * 60
_SHEET_ID = re.compile(r"^[A-Za-z0-9_-]{40,}$")
_PUBLISHED_SHEET_ID = re.compile(r"^2PACX-[A-Za-z0-9_-]+$")


def _fold(value: str) -> str:
    text = unicodedata.normalize("NFKC", value or "")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if unicodedata.category(char) != "Mn")
    return text.casefold()


def _normalise_space(value: Any) -> str:
    return " ".join(str(value or "").replace("\u00a0", " ").split())


def sheet_url_from_directory_url(value: str) -> str:
    """Turn an ArtistGrid directory ``url`` value into a normal Google Sheet link."""

    raw = _normalise_space(value)
    if not raw:
        return ""
    if _PUBLISHED_SHEET_ID.fullmatch(raw):
        return f"https://docs.google.com/spreadsheets/d/e/{quote(raw, safe='-_')}/pubhtml"
    if _SHEET_ID.fullmatch(raw):
        return f"https://docs.google.com/spreadsheets/d/{quote(raw, safe='-_')}/htmlview"
    candidate = raw if raw.lower().startswith(("http://", "https://")) else "https://" + raw
    try:
        parts = urlsplit(candidate)
    except ValueError:
        return ""
    if parts.hostname in {"docs.google.com", "docs.googleusercontent.com"} and parts.path.startswith("/spreadsheets/"):
        normalized = normalize_tracker_url(candidate)
        return normalized or candidate
    return ""


def parse_directory_csv(text: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""))
    if not reader.fieldnames or "name" not in reader.fieldnames or "url" not in reader.fieldnames:
        raise TrackerError("The ArtistGrid artist directory has an unexpected format.")
    artists: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in reader:
        name = _normalise_space(row.get("name"))
        raw_url = _normalise_space(row.get("url"))
        if not name or not raw_url:
            continue
        key = (_fold(name), _fold(raw_url))
        if key in seen:
            continue
        seen.add(key)
        best_value = _normalise_space(row.get("best")).lower()
        sheet_url = sheet_url_from_directory_url(raw_url)
        artists.append(
            {
                "name": name,
                "url": raw_url,
                "sheet_url": sheet_url,
                "link": f"https://artistgrid.cx/sh/{quote(raw_url, safe='._-')}",
                "credit": _normalise_space(row.get("credit")),
                "best": best_value in {"true", "1", "yes"},
            }
        )
    if not artists:
        raise TrackerError("The ArtistGrid artist directory did not contain any artists.")
    return artists


def _directory_cache_path(data_dir: str | os.PathLike[str] | None) -> Path | None:
    if not data_dir:
        return None
    return Path(data_dir).expanduser().resolve() / "artistgrid-artists.csv"


def fetch_directory(
    data_dir: str | os.PathLike[str] | None = None,
    *,
    force: bool = False,
    timeout: float = 25.0,
    directory_url: str | None = None,
) -> list[dict[str, Any]]:
    cache = _directory_cache_path(data_dir)
    stale_text = ""
    if cache is not None and cache.is_file():
        try:
            age = time.time() - cache.stat().st_mtime
            if not force and age < DIRECTORY_MAX_AGE_SECONDS:
                return parse_directory_csv(cache.read_text(encoding="utf-8-sig"))
            stale_text = cache.read_text(encoding="utf-8-sig")
        except OSError:
            stale_text = ""
    request = Request(
        directory_url or ARTISTGRID_DIRECTORY_URL,
        headers={"User-Agent": USER_AGENT, "Accept": "text/csv,text/plain,*/*;q=0.5"},
    )
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - public ArtistGrid directory
            raw = response.read(MAX_DIRECTORY_BYTES + 1)
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        if stale_text:
            try:
                return parse_directory_csv(stale_text)
            except TrackerError:
                pass
        raise TrackerError(f"Could not load the ArtistGrid artist directory: {exc}") from exc
    if len(raw) > MAX_DIRECTORY_BYTES:
        raise TrackerError("The ArtistGrid artist directory is unexpectedly large.")
    text = raw.decode("utf-8-sig", errors="replace")
    if text.lstrip().lower().startswith(("<!doctype html", "<html")):
        raise TrackerError("The ArtistGrid artist directory returned a webpage instead of CSV.")
    artists = parse_directory_csv(text)
    if cache is not None:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            temp = cache.with_suffix(".csv.tmp")
            temp.write_text(text, encoding="utf-8")
            os.replace(temp, cache)
        except OSError:
            pass
    return artists


def search_directory(
    query: str,
    *,
    limit: int = 25,
    data_dir: str | os.PathLike[str] | None = None,
    directory_url: str | None = None,
) -> list[dict[str, Any]]:
    """Search artists; only entries backed by a Google Sheet can be added."""

    artists = fetch_directory(data_dir, directory_url=directory_url)
    text = _fold(str(query or "")).strip()
    tokens = text.split()[:6]
    try:
        maximum = max(1, min(int(limit), 60))
    except (TypeError, ValueError):
        maximum = 25
    ranked: list[tuple[tuple[int, int, int, str], dict[str, Any]]] = []
    for artist in artists:
        name = _fold(artist["name"])
        credit = _fold(artist.get("credit", ""))
        if tokens and not all(token in name or token in credit for token in tokens):
            continue
        if not text or name == text:
            rank = 0
        elif name.startswith(text):
            rank = 1
        elif text in name:
            rank = 2
        elif all(token in name for token in tokens):
            rank = 3
        else:
            rank = 4
        ranked.append(
            (
                (rank, 0 if artist.get("sheet_url") else 1, 0 if artist.get("best") else 1, artist["name"].casefold()),
                artist,
            )
        )
    ranked.sort(key=lambda pair: pair[0])
    return [artist for _, artist in ranked[:maximum]]
