"""Load tracker CSVs and turn their rows into canonical track fields."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from urllib.request import Request, url2pathname, urlopen

from .config import (
    AppConfig,
    ColumnSpec,
    ConfigError,
    FeatureConfig,
    ParsingConfig,
    ResolvedColumn,
    TRACKER_FIELDS,
    resolve_column,
)
from . import __version__
from .errors import TrackerError
from .models import TrackerData, TrackerRow

MAX_CSV_BYTES = 15 * 1024 * 1024
USER_AGENT = f"TagDeck/{__version__} (local desktop music tagger)"

_FEATURE_IN_TITLE = re.compile(
    r"\(\s*(?:feat\.?|ft\.?|featuring|with)\s+([^()]*?)\s*\)",
    re.IGNORECASE,
)
_FEATURE_LEAD = re.compile(r"^(?:feat\.?|ft\.?|featuring|with)\b[\s.:\-–—]*", re.IGNORECASE)
_TRAILING_STAR = re.compile(r"[\s*†‡]+$")
_CREDIT_GROUP_PREFIX = re.compile(
    r"^(?:prod\.?|prod\b|produced\b|feat\.?|ft\.?|featuring\b|with\b|mixed\b|mastered\b|"
    r"mastering\b|engineer(?:ed)?\b|recorded\b|written\b|directed\b|@|https?://|\d+\s*kbps\b)",
    re.IGNORECASE,
)


def _normalise_whitespace(value: str) -> str:
    return " ".join(value.replace("\u00a0", " ").replace("\u200b", "").split())


def normalize_tracker_url(source: str) -> str:
    """Convert common Google Sheets links to a public CSV feed where possible.

    ``gviz/tq?tqx=out:csv`` is used for ordinary Sheets links because it works
    for sheets shared with "anyone with the link", including view-only links
    for which ``/export`` can respond with a sign-in page.
    """

    raw = source.strip()
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw
    if parts.scheme.lower() not in ("http", "https"):
        return raw
    if parts.hostname not in ("docs.google.com", "docs.googleusercontent.com"):
        return raw
    if not parts.path.startswith("/spreadsheets/"):
        return raw

    query = parse_qs(parts.query, keep_blank_values=True)
    fragment = parse_qs(parts.fragment.lstrip("#"), keep_blank_values=True)
    gid = (query.get("gid") or fragment.get("gid") or [None])[0]
    sheet = (query.get("sheet") or fragment.get("sheet") or [None])[0]

    def build(path: str, params: list[tuple[str, str]]) -> str:
        encoded = urlencode(params).replace("%3A", ":").replace("%2C", ",")
        return urlunsplit((parts.scheme, parts.netloc, path, encoded, ""))

    # Published-to-web links use their own /d/e/<token>/pub CSV endpoint.
    published = re.match(r"^(/spreadsheets/d/e/[^/]+)/(pubhtml|pub)/?$", parts.path)
    if published:
        base, action = published.groups()
        params = [("output", "csv")]
        if gid:
            params.append(("gid", gid))
        if sheet:
            params.append(("sheet", sheet))
        if action == "pub":
            for key, values in query.items():
                if key not in {"output", "gid", "sheet"}:
                    params.extend((key, value) for value in values)
        return build(f"{base}/pub", params)

    regular = re.match(r"^(/spreadsheets/(?:u/\d+/)?d/[^/]+)/(gviz/tq|.*?)/?$", parts.path)
    if not regular:
        return raw
    base, action = regular.groups()

    if action == "gviz/tq":
        params = [(key, value) for key, values in query.items() for value in values]
        if not any(key == "tqx" for key, _ in params):
            params.append(("tqx", "out:csv"))
        else:
            params = [
                (key, "out:csv" if key == "tqx" else value)
                for key, value in params
            ]
        if gid and not any(key == "gid" for key, _ in params):
            params.append(("gid", gid))
        return build(f"{base}/gviz/tq", params)

    if action == "export":
        # The gviz CSV feed is more reliable for link-shared sheets than /export.
        params = [("tqx", "out:csv")]
        if gid:
            params.append(("gid", gid))
        if sheet:
            params.append(("sheet", sheet))
        return build(f"{base}/gviz/tq", params)

    if action in {"htmlview", "edit", "view", "copy", "pubhtml", ""}:
        params = [("tqx", "out:csv")]
        if gid:
            params.append(("gid", gid))
        if sheet:
            params.append(("sheet", sheet))
        return build(f"{base}/gviz/tq", params)

    if action == "pub":
        params = [("output", "csv")]
        if gid:
            params.append(("gid", gid))
        if sheet:
            params.append(("sheet", sheet))
        return build(f"{base}/pub", params)

    return raw


def _decode_csv(raw: bytes, charset: str | None = None) -> str:
    candidates: list[str] = []
    if charset:
        candidates.append(charset)
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        candidates.append("utf-16")
    candidates.extend(["utf-8-sig", "cp1252"])
    seen: set[str] = set()
    for encoding in candidates:
        encoding = encoding.lower()
        if encoding in seen:
            continue
        seen.add(encoding)
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _looks_like_html(text: str) -> bool:
    head = text.lstrip()[:600].lower()
    return head.startswith("<!doctype html") or head.startswith("<html") or "<html" in head[:100]


@lru_cache(maxsize=128)
def fetch_csv_text(source: str, *, timeout: float = 25.0) -> tuple[str, str]:
    """Return ``(csv_text, resolved_source)`` for a URL, file URL, or path."""

    raw_source = source.strip().strip('"')
    if not raw_source:
        raise TrackerError("Enter a public Google Sheet link or a local CSV path.")

    lowered = raw_source.lower()
    if lowered.startswith(("http://", "https://")):
        url = normalize_tracker_url(raw_source)
        request = Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/csv,text/plain,application/csv,*/*;q=0.5",
            },
        )
        try:
            with urlopen(request, timeout=timeout) as response:  # noqa: S310 - user-supplied tracker URL
                ctype = response.headers.get_content_type()
                charset = response.headers.get_content_charset()
                final_url = response.geturl()
                raw = response.read(MAX_CSV_BYTES + 1)
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise TrackerError(
                    "Google Sheets did not allow public access to this tracker. "
                    "Share it with \"Anyone with the link\" as Viewer, or publish it to the web as CSV."
                ) from exc
            if exc.code == 404:
                raise TrackerError("That tracker link was not found (HTTP 404). Check that it still exists.") from exc
            raise TrackerError(f"Could not load the tracker (HTTP {exc.code}).") from exc
        except URLError as exc:
            raise TrackerError(f"Could not reach the tracker. Check the link and your connection. ({exc.reason})") from exc
        except (TimeoutError, OSError) as exc:
            raise TrackerError("The tracker took too long to respond. Check your connection and try again.") from exc

        if len(raw) > MAX_CSV_BYTES:
            raise TrackerError("That tracker CSV is larger than 15 MB. Trim it or split the sheet.")
        if ctype in {"text/html", "application/xhtml+xml"}:
            raise TrackerError(
                "That link returned a webpage, not CSV. Share the sheet as \"Anyone with the link\" or use its CSV export link."
            )
        text = _decode_csv(raw, charset)
        if _looks_like_html(text):
            raise TrackerError(
                "That link returned a webpage, not CSV. Share the sheet as \"Anyone with the link\" or use its CSV export link."
            )
        return text, final_url

    if lowered.startswith("file:"):
        parsed = urlsplit(raw_source)
        local_path = Path(url2pathname(parsed.path))
    else:
        local_path = Path(raw_source).expanduser()
    try:
        if local_path.is_dir():
            raise TrackerError("That path is a folder. Choose a CSV file instead.")
        raw = local_path.read_bytes()
    except FileNotFoundError as exc:
        raise TrackerError(f"Tracker CSV not found: {local_path}") from exc
    except OSError as exc:
        raise TrackerError(f"Could not read the tracker CSV: {exc}") from exc
    if len(raw) > MAX_CSV_BYTES:
        raise TrackerError("That tracker CSV is larger than 15 MB. Trim it or split the sheet.")
    text = _decode_csv(raw)
    if _looks_like_html(text):
        raise TrackerError("That file looks like a webpage, not a CSV. Use a CSV export or local CSV file.")
    return text, str(local_path.resolve())


def _detect_delimiter(text: str, configured: str) -> str:
    if configured != "auto":
        return configured
    sample = text[:16384]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        first_line = next((line for line in sample.splitlines() if line.strip()), "")
        candidates = [",", "\t", ";", "|"]
        return max(candidates, key=lambda delim: len(next(csv.reader([first_line], delimiter=delim), [])))


def parse_length_seconds(raw: Any) -> float | None:
    """Parse "m:ss", "h:mm:ss", or seconds. Reject ranges and uncertain text."""

    if raw is None:
        return None
    text = unicodedata.normalize("NFKC", str(raw)).strip()
    if not text:
        return None
    text = text.replace("∼", "~").replace("≈", "~").replace("−", "-")
    if text.startswith("~"):
        text = text[1:].strip()
    if not text or any(char in text for char in "<>+/-–—"):
        return None
    clock = re.fullmatch(r"(?:(\d{1,2}):)?(\d{1,3}):(\d{1,2}(?:\.\d+)?)", text)
    if clock:
        hours_s, minutes_s, seconds_s = clock.groups()
        hours = int(hours_s or 0)
        minutes = int(minutes_s)
        seconds = float(seconds_s)
        return hours * 3600 + minutes * 60 + seconds
    plain = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|second|seconds)?", text, re.IGNORECASE)
    if plain:
        return float(plain.group(1))
    return None


def clean_feature_names(raw: str | list[str], features: FeatureConfig) -> list[str]:
    """Clean and split a features cell or inline ``feat.`` chunks."""

    if isinstance(raw, list):
        text = " & ".join(raw)
    else:
        text = str(raw or "")
    text = _normalise_whitespace(text)
    if not text:
        return []
    # Remove one or more outer wrappers, e.g. "(feat. A & B)".
    for _ in range(3):
        stripped = text.strip()
        if len(stripped) >= 2 and (stripped[0], stripped[-1]) in {("(", ")"), ("[", "]")}:
            text = stripped[1:-1].strip()
        else:
            break
    text = _FEATURE_LEAD.sub("", text).strip()
    pieces = re.split(r"\s*(?:,|&|;|\+)\s*|\s+\band\b\s+", text, flags=re.IGNORECASE)
    names: list[str] = []
    seen: set[str] = set()
    for piece in pieces:
        name = _FEATURE_LEAD.sub("", piece.strip()).strip(" ()[]{}-–—")
        name = _normalise_whitespace(name)
        if not name:
            continue
        folded = name.casefold()
        if folded not in seen:
            seen.add(folded)
            names.append(name)
    return names


def format_feature_names(names: list[str], features: FeatureConfig) -> str:
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return features.separator.join(names[:-1]) + features.last_separator + names[-1]


def _strip_title_decorations(line: str, strip_symbols: bool) -> str:
    text = line.strip()
    while text:
        char = text[0]
        category = unicodedata.category(char)
        if char.isspace() or category[0] == "F" or category in {"Mn", "Cf"}:
            text = text[1:]
            continue
        if strip_symbols and (category[0] == "S" or category[0] == "P"):
            text = text[1:]
            continue
        break
    if strip_symbols:
        text = _TRAILING_STAR.sub("", text)
    return text.strip()


def parse_title_cell(
    raw: str,
    parsing: ParsingConfig,
    features: FeatureConfig,
) -> tuple[str, str, list[str], str]:
    """Return ``(title, artist_from_prefix, inline_feature_chunks, feature_note)``."""

    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return "", "", [], ""
    inline_features: list[str] = []
    inline_markers: list[str] = []
    if parsing.features_in_title:
        for match in _FEATURE_IN_TITLE.finditer(text):
            if match.group(1).strip():
                inline_features.append(match.group(1).strip())
                inline_markers.append(" ".join(match.group(0).split()))
        text = _FEATURE_IN_TITLE.sub(" ", text)
    feature_note = " ".join(inline_markers)
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    if not lines:
        return "", "", inline_features, feature_note
    line = lines[0] if parsing.first_line_only else " ".join(lines)
    line = _strip_title_decorations(line, parsing.strip_title_symbols)
    artist = ""
    if parsing.artist_prefix and parsing.artist_prefix in line:
        left, right = line.split(parsing.artist_prefix, 1)
        left = _strip_title_decorations(left, parsing.strip_title_symbols).strip()
        right = _strip_title_decorations(right, parsing.strip_title_symbols).strip()
        if left:
            artist, line = left, right
    title = _normalise_whitespace(line)
    return title, artist, inline_features, feature_note


def extract_title_aliases(raw: str, parsing: ParsingConfig | None = None) -> list[str]:
    """Collect alternate titles from parenthetical notes on later lines.

    Lines such as ``(prod. X)`` / ``(with Guest)`` are credits; lines such as
    ``(Hercules, whoa)`` or ``(Fuck With Me)`` are alternate titles.
    """

    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    if len(lines) < 2:
        return []
    strip_symbols = parsing.strip_title_symbols if parsing is not None else True
    aliases: list[str] = []
    seen: set[str] = set()
    for line in lines[1:]:
        for inner in re.findall(r"\(([^()]*)\)", line):
            part = _normalise_whitespace(inner)
            if not part or _CREDIT_GROUP_PREFIX.match(part):
                continue
            part = re.sub(r"^(?:aka|a\.k\.a\.?)\s*[:.\-]?\s*", "", part, flags=re.IGNORECASE).strip()
            for piece in re.split(r"\s*[,;]\s*", part):
                candidate = _strip_title_decorations(piece.strip(), strip_symbols)
                candidate = _normalise_whitespace(candidate)
                if not candidate or len(candidate) > 80:
                    continue
                if not re.search(r"[^\W\d_]", candidate, re.UNICODE):
                    continue
                folded = candidate.casefold()
                if folded not in seen:
                    seen.add(folded)
                    aliases.append(candidate)
    return aliases


def _cell(row: list[str], index: int) -> str:
    return row[index] if index < len(row) else ""


def _extract_value(raw: str, pattern: str) -> str:
    match = re.search(pattern, raw)
    if not match:
        return ""
    value = match.group(1) if match.lastindex else match.group(0)
    return value or ""


def parse_tracker_csv(
    text: str,
    *,
    source: str,
    resolved_source: str,
    config: AppConfig,
) -> TrackerData:
    if not text.strip():
        raise TrackerError("The tracker CSV is empty.")
    delimiter = _detect_delimiter(text, config.delimiter)
    try:
        records = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except csv.Error as exc:
        raise TrackerError(f"Could not parse the tracker CSV: {exc}.") from exc

    header_index = config.header_row - 1
    if header_index >= len(records):
        raise TrackerError(
            f"Header row {config.header_row} is beyond the end of the tracker CSV. Check [tracker].header_row."
        )
    headers = [_normalise_whitespace(cell.replace("\ufeff", "")) for cell in records[header_index]]
    if not any(headers):
        raise TrackerError(f"Header row {config.header_row} is empty.")

    resolved: dict[str, ResolvedColumn] = {}
    for field in TRACKER_FIELDS:
        spec = config.columns.get(field)
        if spec is None:
            continue
        try:
            column = resolve_column(headers, spec, field)
        except ConfigError as exc:
            raise ConfigError(f"Tracker header mapping failed: {exc}") from exc
        if column is not None:
            resolved[field] = column
    if "title" not in resolved:
        widest = max(
            (len(record) for record in records if any(cell.strip() for cell in record)),
            default=0,
        )
        if widest <= 1:
            raise TrackerError(
                "No column matched [columns].title. This tab is a single-column list "
                "(such as an OG-filename list), not a full tracker. Remove it or choose a full tracker sheet."
            )
        raise TrackerError(
            "No column matched [columns].title. Check the header names in config.toml against this tracker."
        )
    skip_patterns: list[tuple[int, re.Pattern[str]]] = []
    for index, rule in enumerate(config.skip_rows):
        try:
            column = resolve_column(headers, ColumnSpec(aliases=rule.column_aliases), f"skip_rows[{index}]")
        except ConfigError as exc:
            raise ConfigError(f"[tracker].skip_rows[{index}] failed: {exc}") from exc
        if column is None:
            raise ConfigError(
                f"[tracker].skip_rows[{index}].column does not match any header "
                f"({', '.join(repr(alias) for alias in rule.column_aliases)})."
            )
        skip_patterns.append((column.index, re.compile(rule.pattern)))
    era_heading_ignore = [re.compile(pattern) for pattern in config.era_heading_ignore]

    rows: list[TrackerRow] = []
    total_rows = 0
    current_era = ""
    for record_index in range(header_index + 1, len(records)):
        record = records[record_index]
        if not any(cell.strip() for cell in record):
            continue
        total_rows += 1
        if any(pattern.search(_cell(record, index)) for index, pattern in skip_patterns):
            continue
        direct: dict[str, str] = {}
        for field, column in resolved.items():
            raw = _cell(record, column.index)
            direct[field] = _extract_value(raw, column.pattern).strip() if column.pattern else raw

        raw_title = direct.get("title", "")
        if "era" in resolved and "portion" in resolved:
            raw_era = _normalise_whitespace(direct.get("era", ""))
            if raw_era:
                current_era = raw_era
            elif (
                raw_title.strip()
                and not direct.get("portion", "").strip()
                and not direct.get("length", "").strip()
                and not direct.get("original_filename", "").strip()
            ):
                heading, _, _, _ = parse_title_cell(raw_title, config.parsing, config.features)
                heading = _normalise_whitespace(heading)
                if (
                    heading
                    and len(heading) <= 70
                    and not heading.startswith(("(", "[", "http"))
                    and heading.casefold() not in {"unavailable", "full", "snippet", "partial", "tagged", "rumored", "confirmed"}
                    and (any(ch.isalpha() for ch in heading) or re.fullmatch(r"\d{4}(?:[–-]\d{2,4})?", heading))
                    and not any(pattern.search(heading) for pattern in era_heading_ignore)
                ):
                    current_era = heading
            elif current_era:
                direct["era"] = current_era

        title, parsed_artist, inline_features, feature_note = parse_title_cell(
            raw_title, config.parsing, config.features
        )
        if not title:
            continue

        artist = _normalise_whitespace(direct.get("artist", "")) or _normalise_whitespace(parsed_artist)
        artist = artist or config.default_artist

        raw_features: str | list[str] = direct.get("features", "").strip() or inline_features
        feature_names = clean_feature_names(raw_features, config.features)
        features_text = format_feature_names(feature_names, config.features)

        fields = {field: _normalise_whitespace(direct.get(field, "")) for field in TRACKER_FIELDS}
        fields["title"] = title
        fields["artist"] = artist
        fields["features"] = features_text
        fields["length"] = direct.get("length", "").strip()
        fields["original_filename"] = _normalise_whitespace(direct.get("original_filename", ""))
        portion = _normalise_whitespace(direct.get("portion", ""))
        track_type = _normalise_whitespace(direct.get("type", ""))
        fields["portion"] = portion
        fields["type"] = track_type
        if "portion" in resolved and config.visible_portions:
            allowed_portions = {value.casefold() for value in config.visible_portions}
            allowed_types = {value.casefold() for value in config.visible_types}
            if portion.casefold() not in allowed_portions and track_type.casefold() not in allowed_types:
                continue
        aliases = extract_title_aliases(raw_title, config.parsing)

        rows.append(
            TrackerRow(
                row_number=record_index + 1,
                title=title,
                artist=artist,
                features=features_text,
                era=fields["era"],
                album=fields["album"],
                track_number=fields["track_number"],
                track_total=fields["track_total"],
                disc_number=fields["disc_number"],
                disc_total=fields["disc_total"],
                year=fields["year"],
                genre=fields["genre"],
                comment=fields["comment"],
                composer=fields["composer"],
                original_filename=fields["original_filename"],
                length_seconds=parse_length_seconds(direct.get("length", "")),
                feature_note=feature_note,
                aliases=aliases,
                feature_names=feature_names,
                fields=fields,
            )
        )

    if not rows:
        raise TrackerError(
            "No usable track rows were found in the tracker. Check the column mapping in config.toml."
        )

    columns = {field: column.header for field, column in resolved.items()}
    return TrackerData(
        rows=rows,
        total_rows=total_rows,
        skipped_rows=total_rows - len(rows),
        header_row=config.header_row,
        columns=columns,
        source=source,
        resolved_source=resolved_source,
        delimiter=delimiter,
    )


def _is_plain_google_sheet(source: str) -> bool:
    """True for an unqualified /spreadsheets/d/<id> link (no chosen tab/gid)."""

    raw = source.strip().strip('"')
    try:
        parts = urlsplit(raw)
    except ValueError:
        return False
    if parts.scheme.lower() not in ("http", "https") or parts.hostname not in ("docs.google.com", "docs.googleusercontent.com"):
        return False
    if not re.fullmatch(r"/spreadsheets/(?:u/\d+/)?d/[^/]+(?:/(?:htmlview|edit|view|copy))?/?", parts.path):
        return False
    query = parse_qs(parts.query, keep_blank_values=True)
    fragment = parse_qs(parts.fragment.lstrip("#"), keep_blank_values=True)
    if any(name in query or name in fragment for name in ("gid", "sheet")):
        return False
    return True


def _sheet_tab_csv_url(source: str, tab_name: str) -> str:
    parts = urlsplit(normalize_tracker_url(source))
    query = parse_qs(parts.query, keep_blank_values=True)
    query.pop("gid", None)
    query["sheet"] = [tab_name]
    query["tqx"] = ["out:csv"]
    encoded = urlencode(query, doseq=True).replace("%3A", ":").replace("%2C", ",")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, encoded, ""))


def _sheet_gid_csv_url(source: str, gid: str) -> str:
    parts = urlsplit(normalize_tracker_url(source))
    query = parse_qs(parts.query, keep_blank_values=True)
    query.pop("sheet", None)
    query["gid"] = [str(gid)]
    query["tqx"] = ["out:csv"]
    encoded = urlencode(query, doseq=True).replace("%3A", ":").replace("%2C", ",")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, encoded, ""))


def _tab_name_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(name or "").casefold())


@lru_cache(maxsize=128)
def _discover_sheet_tabs(source: str, *, timeout: float = 25.0) -> list[tuple[str, str]]:
    """Return (display name, gid) pairs for a public Google Sheet's tabs."""

    raw = source.strip().strip('"')
    match = re.search(r"/spreadsheets/(?:u/\d+/)?d/([^/?#]+)", raw)
    if not match:
        return []
    url = f"https://docs.google.com/spreadsheets/d/{match.group(1)}/htmlview"
    try:
        request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*;q=0.5"})
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - public sheet link
            html = response.read(2_000_000).decode("utf-8", errors="replace")
    except Exception:
        return []
    found = re.findall(
        r'items\.push\(\{name: "((?:\\.|[^"\\])*)", pageUrl: "((?:\\.|[^"\\])*)"',
        html,
    )
    tabs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw_name, raw_url in found:
        try:
            name = json.loads('"' + raw_name + '"').strip()
        except Exception:
            name = raw_name.strip()
        gid_match = re.search(r"gid=(-?\d+)", raw_url)
        if not name or not gid_match or gid_match.group(1) in seen:
            continue
        seen.add(gid_match.group(1))
        tabs.append((name, gid_match.group(1)))
    return tabs


def _content_fingerprint(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8", errors="replace")).hexdigest()


def load_tracker(
    source: str,
    config: AppConfig,
    *,
    timeout: float = 25.0,
    auto_tabs: bool = True,
) -> TrackerData:
    try:
        text, resolved_source = fetch_csv_text(source, timeout=timeout)
    except TrackerError as exc:
        message = str(exc).casefold()
        if "took too long" not in message and "could not reach" not in message and "timed out" not in message:
            raise
        # Google occasionally stalls a large sheet request. Give it one slower
        # retry before the multi-tracker preview marks that tracker as skipped.
        text, resolved_source = fetch_csv_text(source, timeout=max(timeout * 2, 50.0))
    primary = parse_tracker_csv(
        text,
        source=source.strip(),
        resolved_source=resolved_source,
        config=config,
    )
    if not auto_tabs or not config.tab_names or not _is_plain_google_sheet(source):
        return primary

    discovered = _discover_sheet_tabs(source, timeout=timeout)
    actual_by_key: dict[str, list[tuple[str, str]]] = {}
    for tab_label, gid in discovered:
        actual_by_key.setdefault(_tab_name_key(tab_label), []).append((tab_label, gid))
    first_gid = discovered[0][1] if discovered else ""
    first_label = discovered[0][0] if discovered else "Main"

    seen = {_content_fingerprint(text)}
    loaded: list[tuple[str, TrackerData]] = [(first_label, primary)]
    for tab_name in config.tab_names:
        if tab_name == "*":
            candidates = discovered
        elif discovered:
            candidates = actual_by_key.get(_tab_name_key(tab_name), [])
        else:
            candidates = [(tab_name, "")]
        for tab_label, tab_gid in candidates:
            if not discovered:
                tab_url = _sheet_tab_csv_url(source, tab_label)
            else:
                if not tab_gid or tab_gid == first_gid:
                    continue
                tab_url = _sheet_gid_csv_url(source, tab_gid)
            try:
                tab_text, tab_resolved = fetch_csv_text(tab_url, timeout=timeout)
            except TrackerError:
                continue
            fingerprint = _content_fingerprint(tab_text)
            if fingerprint in seen:
                continue
            try:
                tab_tracker = parse_tracker_csv(
                    tab_text,
                    source=tab_url,
                    resolved_source=tab_resolved,
                    config=config,
                )
            except (TrackerError, ConfigError):
                continue
            seen.add(fingerprint)
            loaded.append((tab_label, tab_tracker))

    if len(loaded) == 1:
        return primary

    combined_rows: list[TrackerRow] = []
    for _, part in loaded:
        for row in part.rows:
            if not row.tracker_row:
                row.tracker_row = row.row_number
            row.row_number = len(combined_rows) + 1
            combined_rows.append(row)
    return TrackerData(
        rows=combined_rows,
        total_rows=sum(part.total_rows for _, part in loaded),
        skipped_rows=sum(part.skipped_rows for _, part in loaded),
        header_row=0,
        columns=dict(primary.columns),
        source=primary.source,
        resolved_source=primary.resolved_source,
        delimiter=primary.delimiter,
        tabs=[name for name, _ in loaded],
    )
