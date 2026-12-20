"""Pull an era cover from a tracker's Art tab."""

from __future__ import annotations

import html
import csv
import io
import re
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

from .covers import load_cover
from .errors import CoverError
from .tracker import USER_AGENT, _discover_sheet_tabs, _sheet_gid_csv_url, _tab_name_key, fetch_csv_text


_INVALID_FILENAME_CHARS = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


def _cover_filename(era: str, extension: str) -> str:
    """Make a readable cover filename from the era, safe on Windows."""

    stem = _INVALID_FILENAME_CHARS.sub(" ", str(era or ""))
    stem = " ".join(stem.split()).strip(" .")
    stem = stem[:120].rstrip(" .")
    if not stem:
        stem = "Cover"
    if stem.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
        stem = f"_{stem}"
    return f"{stem}{extension}"


def _normalise_era(value: str) -> str:
    return " ".join(str(value or "").replace("’", "'").replace("`", "'").split()).casefold()


def _fold_era(value: str) -> str:
    text = unicodedata.normalize("NFKD", _normalise_era(value))
    return "".join(char for char in text if not unicodedata.combining(char))


def _compact_era(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", _fold_era(value))


def _loose_era(value: str) -> str:
    text = _fold_era(value)
    text = re.sub(r"[\(\[\{][^)\]\}]*[\)\]\}]", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    text = re.sub(r"^(?:(?:final|post|pre|early|next|album)\s+)+", "", text)
    text = re.sub(r"\b(?:sessions?|album)\b", " ", text)
    return " ".join(text.split())


def _era_match_rank(row_era: str, wanted: str) -> int:
    a, b = _normalise_era(row_era), _normalise_era(wanted)
    if not a or not b:
        return 0
    if a == b or a.rstrip("*") == b.rstrip("*"):
        return 3
    if _compact_era(a) and _compact_era(a) == _compact_era(b):
        return 2
    if _loose_era(a) and _loose_era(a) == _loose_era(b):
        return 1
    return 0


class _ArtTableParser(HTMLParser):
    """Read the visible rows of the first Google Sheets table in an Art view.

    CSV export drops embedded cell images and rich links. The public edit view
    keeps both in the waffle table, so parse that table's text, links, and
    images together. This also avoids malformed CSV header rows some Art tabs
    produce when cells contain line breaks.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[dict[str, object]]] = []
        self._started = False
        self._inside = False
        self._depth = 0
        self._skip_depth = 0
        self._row: list[dict[str, object]] | None = None
        self._cell: dict[str, object] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "table":
            if not self._started and "waffle" in (attributes.get("class") or "").split():
                self._started = True
                self._inside = True
                self._depth = 1
            elif self._inside:
                self._depth += 1
            return
        if not self._inside:
            return
        if tag in {"script", "style"}:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "tr":
            self._row = []
            self._cell = None
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = {
                "kind": tag,
                "text_parts": [],
                "links": [],
                "images": [],
                "colspan": _positive_int(attributes.get("colspan")),
            }
            self._row.append(self._cell)
        elif tag == "br" and self._cell is not None:
            self._cell["text_parts"].append("\n")  # type: ignore[union-attr]
        elif tag == "img" and self._cell is not None:
            src = (attributes.get("src") or "").strip()
            if src.startswith("https://docs.google.com/sheets-images-rt/"):
                self._cell["images"].append(src)  # type: ignore[union-attr]
        elif tag == "a" and self._cell is not None:
            href = (attributes.get("href") or "").strip()
            if href.startswith(("http://", "https://")):
                self._cell["links"].append(href)  # type: ignore[union-attr]

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_data(self, data: str) -> None:
        if self._inside and not self._skip_depth and self._cell is not None:
            self._cell["text_parts"].append(data)  # type: ignore[union-attr]

    def handle_endtag(self, tag: str) -> None:
        if tag == "table" and self._inside:
            self._depth -= 1
            if self._depth <= 0:
                self._inside = False
            return
        if not self._inside:
            return
        if tag in {"script", "style"}:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag in {"td", "th"}:
            self._cell = None
        elif tag == "tr":
            if self._row is not None:
                cells: list[dict[str, object]] = []
                for raw in self._row:
                    if raw["kind"] != "td":
                        continue
                    text = " ".join("".join(raw["text_parts"]).split())  # type: ignore[arg-type]
                    cell = {
                        "text": text,
                        "links": list(raw["links"]),  # type: ignore[arg-type]
                        "images": list(raw["images"]),  # type: ignore[arg-type]
                    }
                    cells.append(cell)
                    for _ in range(raw["colspan"] - 1):  # type: ignore[operator]
                        cells.append({"text": "", "links": [], "images": []})
                if any(cell["text"] or cell["links"] or cell["images"] for cell in cells):
                    self.rows.append(cells)
            self._row = None
            self._cell = None


def _positive_int(value: str | None) -> int:
    try:
        return max(1, int(value or 1))
    except ValueError:
        return 1


def _sheet_edit_url(source: str, gid: str) -> str:
    match = re.search(r"/spreadsheets/(?:u/\d+/)?d/([^/?#]+)", source.strip().strip('"'))
    if not match:
        raise CoverError("This tracker is not a Google Sheet, so its Art tab cannot be read.")
    return f"https://docs.google.com/spreadsheets/d/{match.group(1)}/edit?gid={gid}"


def _fetch_art_html(source: str, gid: str, *, timeout: float = 25.0) -> str:
    request = Request(
        _sheet_edit_url(source, gid),
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*;q=0.5"},
    )
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - public tracker art page
            return response.read(8_000_000).decode("utf-8", errors="replace")
    except Exception as exc:
        raise CoverError(f"Could not read the tracker's Art tab: {exc}") from exc


def _parse_art_table(markup: str) -> tuple[list[str], list[list[dict[str, object]]]]:
    parser = _ArtTableParser()
    parser.feed(markup)
    parser.close()
    rows = parser.rows
    if not rows:
        return [], []
    header_index = next(
        (
            index
            for index, row in enumerate(rows)
            if any(str(cell["text"]).strip().casefold() == "era" for cell in row)
        ),
        0,
    )
    headers = [str(cell["text"]).strip() or f"Column {index + 1}" for index, cell in enumerate(rows[header_index])]
    return headers, rows[header_index + 1 :]


def _download_image(url: str, *, timeout: float = 25.0) -> tuple[bytes, str]:
    limit = 20 * 1024 * 1024
    current = html.unescape(url.strip())
    for _ in range(2):
        request = Request(current, headers={"User-Agent": USER_AGENT, "Accept": "image/*,text/html,*/*;q=0.5"})
        try:
            with urlopen(request, timeout=timeout) as response:  # noqa: S310 - public artwork link
                content_type = response.headers.get_content_type()
                data = response.read(limit + 1)
        except Exception as exc:
            raise CoverError(f"Could not download tracker artwork: {exc}") from exc
        if len(data) > limit:
            raise CoverError("Tracker artwork is larger than 20 MB.")
        if content_type.startswith("image/") or data.startswith((b"\xff\xd8", b"\x89PNG")):
            if content_type in {"image/png"} or data.startswith(b"\x89PNG"):
                return data, ".png"
            return data, ".jpg"
        text = data.decode("utf-8", errors="replace")
        match = re.search(
            r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)[^>]+content=["\']([^"\']+)',
            text,
            re.IGNORECASE,
        ) or re.search(
            r'<meta[^>]+content=["\']([^"\']+)[^>]+(?:property|name)=["\'](?:og:image|twitter:image)',
            text,
            re.IGNORECASE,
        )
        if not match:
            break
        current = html.unescape(match.group(1))
    raise CoverError("That tracker art link did not lead to a JPG or PNG image.")


def _era_matches(row_era: str, wanted: str) -> bool:
    return _era_match_rank(row_era, wanted) > 0


def _original_image_url(url: str) -> str:
    if "docs.google.com/sheets-images-rt/" in url and "=" in url.rsplit("/", 1)[-1]:
        return url.rsplit("=", 1)[0] + "=s0"
    return url


def _row_urls(cell: dict[str, object], *, media_column: bool) -> list[tuple[str, bool]]:
    urls: list[tuple[str, bool]] = []
    for src in cell.get("images", []):  # type: ignore[union-attr]
        urls.append((_original_image_url(str(src)), True))
    for href in cell.get("links", []):  # type: ignore[union-attr]
        urls.append((str(href), False))
    text = str(cell.get("text") or "")
    for raw_url in re.findall(r"https?://[^\s|]+", text):
        raw_url = html.unescape(raw_url).rstrip(").,;")
        if media_column or re.search(r"\.(?:png|jpe?g|webp)(?:[?#]|$)", raw_url, re.IGNORECASE):
            urls.append((raw_url, False))
    return urls


def _cover_candidates(
    headers: list[str], rows: list[list[dict[str, object]]], era: str
) -> list[str]:
    keys = [header.casefold() for header in headers]
    era_index = next((index for index, key in enumerate(keys) if "era" in key), 0)
    descriptor_indexes = [
        index for index, key in enumerate(keys) if any(word in key for word in ("type", "use", "project"))
    ]
    media_indexes = {
        index
        for index, key in enumerate(keys)
        if any(word in key for word in ("link", "image", "file", "download"))
    }
    scored: list[tuple[int, str]] = []
    for row in rows:
        if era_index >= len(row):
            continue
        match_rank = _era_match_rank(str(row[era_index].get("text") or ""), era)
        if not match_rank:
            continue
        descriptor = " ".join(
            str(row[index].get("text") or "") for index in descriptor_indexes if index < len(row)
        ).casefold()
        score = match_rank * 10
        if "front cover" in descriptor or "album cover" in descriptor:
            score += 8
        elif any(word in descriptor for word in ("ep cover", "single cover", "mixtape cover", "cover")):
            score += 4
        if re.search(r"\bused\b", descriptor) or re.search(r"\byes\b", descriptor):
            score += 4
        if re.search(r"\bunused\b", descriptor):
            score -= 2
        if any(word in descriptor for word in ("poster", "logo", "promo", "scan", "merch", "back cover", "alternate")):
            score -= 5
        seen: set[str] = set()
        for index, cell in enumerate(row):
            if index == era_index:
                continue
            for url, is_image in _row_urls(cell, media_column=index in media_indexes):
                if url in seen:
                    continue
                seen.add(url)
                scored.append((score + (2 if is_image else 0), url))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [url for _, url in scored]


def _csv_art_rows(text: str, headers: list[str]) -> list[list[dict[str, object]]]:
    """Convert CSV rows to the cell shape used by the HTML table parser.

    CSV is still the only complete list for large Art tabs, while the edit
    view adds embedded images and fixes its sometimes-corrupt header row.
    """

    records = list(csv.reader(io.StringIO(text)))
    if len(records) < 2:
        return []
    count = len(headers)
    rows: list[list[dict[str, object]]] = []
    for record in records[1:]:
        if not any(cell.strip() for cell in record):
            continue
        values = record[:count] + [""] * max(0, count - len(record))
        rows.append(
            [
                {"text": " ".join(cell.split()), "links": [], "images": []}
                for cell in values
            ]
        )
    return rows


def fetch_tracker_cover(
    source: str,
    era: str,
    destination_dir: Path,
    *,
    timeout: float = 25.0,
) -> dict[str, str]:
    """Download the best front-cover candidate for ``era`` from a tracker's Art tab."""

    tabs = _discover_sheet_tabs(source, timeout=timeout)
    art_tab = next(((name, gid) for name, gid in tabs if _tab_name_key(name) == "art"), None)
    if art_tab is None:
        raise CoverError("This tracker has no Art tab to pull a cover from.")
    headers, rows = _parse_art_table(_fetch_art_html(source, art_tab[1], timeout=timeout))
    csv_rows: list[list[dict[str, object]]] = []
    try:
        csv_text, _ = fetch_csv_text(_sheet_gid_csv_url(source, art_tab[1]), timeout=timeout)
        if not headers:
            first = next(csv.reader(io.StringIO(csv_text)), [])
            headers = [cell.strip() for cell in first]
        if headers:
            csv_rows = _csv_art_rows(csv_text, headers)
    except Exception:
        pass
    rows = rows + csv_rows
    if not headers or not rows:
        raise CoverError("The tracker's Art tab is empty.")
    candidates = _cover_candidates(headers, rows, era)
    if not candidates:
        raise CoverError(f"No Art tab row with an image or link matches the era {era!r}.")
    destination_dir.mkdir(parents=True, exist_ok=True)
    for url in candidates[:10]:
        try:
            data, extension = _download_image(url, timeout=timeout)
            path = destination_dir / _cover_filename(era, extension)
            path.write_bytes(data)
            try:
                load_cover(path)
            except CoverError:
                path.unlink(missing_ok=True)
                continue
            return {"path": str(path), "era": era, "source_url": url}
        except (CoverError, OSError):
            continue
    raise CoverError(f"Could not download a usable JPG or PNG cover for the era {era!r}.")
