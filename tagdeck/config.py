"""TOML configuration: column mappings, title parsing, and tag formatting."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path
from string import Formatter
from typing import Any, Mapping

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - exercised on Python 3.10
    import tomli as tomllib  # type: ignore[no-redef]

from .errors import ConfigError

TAG_KEYS = (
    "title",
    "artist",
    "album",
    "album_artist",
    "genre",
    "year",
    "track_number",
    "track_total",
    "disc_number",
    "disc_total",
    "comment",
    "composer",
)

TRACKER_FIELDS = TAG_KEYS + ("features", "era", "original_filename", "length", "portion", "type")
FEATURE_PLACEMENTS = ("title", "artist", "tracker")
ALBUM_MODE_TEMPLATES = {
    "era": "{era}",
    "era_sessions": "{era} Sessions",
    "unreleased": "Unreleased",
    "year": "{year}",
}
DEFAULT_ARTISTGRID_DIRECTORY_URL = "https://artists.artistgrid.cx/artists.csv"
DEFAULT_ERA_HEADING_IGNORE = (r"(?i)\bsessions?\b", r"(?i)^beginning of\b")
TEMPLATE_FIELDS = frozenset(TRACKER_FIELDS) | {"title_features", "artist_features"}
DEFAULT_EXTENSIONS = (
    ".mp3",
    ".flac",
    ".m4a",
    ".mp4",
    ".ogg",
    ".opus",
    ".wav",
    ".aiff",
    ".aif",
)


@dataclass(frozen=True)
class FeatureConfig:
    placement: str = "title"
    prefix: str = "feat. "
    separator: str = ", "
    last_separator: str = " & "
    title_suffix: str = " ({features})"
    artist_suffix: str = ", {names}"


@dataclass(frozen=True)
class ParsingConfig:
    first_line_only: bool = True
    artist_prefix: str = ""
    features_in_title: bool = False
    strip_title_symbols: bool = True
    versions_in_title: bool = False


@dataclass(frozen=True)
class ExtractorSpec:
    column_aliases: tuple[str, ...]
    pattern: str


@dataclass(frozen=True)
class ColumnSpec:
    aliases: tuple[str, ...] = ()
    extractors: tuple[ExtractorSpec, ...] = ()


@dataclass(frozen=True)
class ResolvedColumn:
    index: int
    header: str
    pattern: str | None = None


@dataclass
class AppConfig:
    source: str = ""
    header_row: int = 1
    delimiter: str = "auto"
    default_artist: str = ""
    columns: dict[str, ColumnSpec] = field(default_factory=dict)
    parsing: ParsingConfig = field(default_factory=ParsingConfig)
    features: FeatureConfig = field(default_factory=FeatureConfig)
    tag_rules: dict[str, str] = field(default_factory=dict)
    length_tolerance_seconds: float = 3.0
    fuzzy_title_threshold: float = 86.0
    clear_empty_fields: bool = False
    extensions: tuple[str, ...] = DEFAULT_EXTENSIONS
    covers: dict[str, str] = field(default_factory=dict)
    skip_rows: tuple[ExtractorSpec, ...] = ()
    era_heading_ignore: tuple[str, ...] = DEFAULT_ERA_HEADING_IGNORE
    tab_names: tuple[str, ...] = ("Unreleased", "Released")
    visible_portions: tuple[str, ...] = ("OG File", "Full", "Cut", "Tagged")
    visible_types: tuple[str, ...] = ("Demo",)
    artistgrid_directory_url: str = DEFAULT_ARTISTGRID_DIRECTORY_URL
    path: Path | None = None


def _table(data: Mapping[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise ConfigError(f"[{name}] must be a table.")
    return dict(value)


def _reject_unknown(table: Mapping[str, Any], allowed: set[str] | tuple[str, ...], where: str) -> None:
    unknown = sorted(set(table) - set(allowed))
    if unknown:
        names = ", ".join(unknown)
        raise ConfigError(f"Unknown option(s) in {where}: {names}.")


def _string(value: Any, where: str, *, allow_empty: bool = True) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"{where} must be a string.")
    if not allow_empty and not value.strip():
        raise ConfigError(f"{where} cannot be empty.")
    return value


def _number(value: Any, where: str, *, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where} must be a number.")
    number = float(value)
    if not minimum <= number <= maximum:
        raise ConfigError(f"{where} must be between {minimum:g} and {maximum:g}.")
    return number


def _extractor_from_dict(raw: Mapping[str, Any], where: str) -> ExtractorSpec:
    _reject_unknown(raw, {"column", "pattern"}, where)
    if "column" not in raw or "pattern" not in raw:
        raise ConfigError(f"{where} needs both 'column' and 'pattern'.")
    column = raw["column"]
    if isinstance(column, str):
        aliases = (column,)
    elif isinstance(column, list) and column and all(isinstance(item, str) for item in column):
        aliases = tuple(column)
    else:
        raise ConfigError(f"{where}.column must be a header name or a list of header names.")
    pattern = _string(raw["pattern"], f"{where}.pattern", allow_empty=False)
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ConfigError(f"{where}.pattern is not a valid regular expression: {exc}.") from exc
    return ExtractorSpec(column_aliases=aliases, pattern=pattern)


def _column_spec(value: Any, where: str) -> ColumnSpec:
    aliases: list[str] = []
    extractors: list[ExtractorSpec] = []
    if isinstance(value, str):
        aliases.append(value)
    elif isinstance(value, dict):
        extractors.append(_extractor_from_dict(value, where))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            item_where = f"{where}[{index}]"
            if isinstance(item, str):
                aliases.append(item)
            elif isinstance(item, dict):
                extractors.append(_extractor_from_dict(item, item_where))
            else:
                raise ConfigError(f"{item_where} must be a header name or a {{ column, pattern }} table.")
    else:
        raise ConfigError(f"{where} must be a header name, a table, or a list of them.")
    if any(not alias.strip() for alias in aliases):
        raise ConfigError(f"{where} contains an empty header name.")
    return ColumnSpec(aliases=tuple(aliases), extractors=tuple(extractors))


def _validate_template(template: str, allowed: set[str] | frozenset[str], where: str) -> None:
    try:
        pieces = list(Formatter().parse(template))
    except ValueError as exc:
        raise ConfigError(f"{where} is not a valid template: {exc}.") from exc
    for _, field_name, format_spec, conversion in pieces:
        if field_name is None:
            continue
        if field_name not in allowed:
            allowed_text = ", ".join(sorted(allowed))
            raise ConfigError(f"{where} uses unknown placeholder {{{field_name}}}. Available: {allowed_text}.")
        if format_spec or conversion:
            raise ConfigError(f"{where}: placeholders cannot use format specs or conversions.")


def parse_config(text: str, path: Path | None = None) -> AppConfig:
    label = str(path) if path else "config.toml"
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"Could not parse {label}: {exc}.") from exc

    _reject_unknown(
        data,
        {
            "app", "tracker", "artistgrid", "columns", "parsing", "features",
            "tag_rules", "matching", "tags", "scan", "covers",
        },
        "the top level",
    )

    app = _table(data, "app")
    _reject_unknown(app, {"source"}, "[app]")
    tracker = _table(data, "tracker")
    _reject_unknown(
        tracker,
        {
            "header_row",
            "delimiter",
            "default_artist",
            "skip_rows",
            "era_heading_ignore",
            "tab_names",
            "visible_portions",
            "visible_types",
        },
        "[tracker]",
    )
    header_row = tracker.get("header_row", 1)
    if isinstance(header_row, bool) or not isinstance(header_row, int) or header_row < 1:
        raise ConfigError("[tracker].header_row must be a whole number of 1 or more.")
    delimiter = tracker.get("delimiter", "auto")
    if delimiter not in ("auto", ",", "\t", ";", "|"):
        raise ConfigError("[tracker].delimiter must be \"auto\", \",\", \"\\t\", \";\", or \"|\".")
    default_artist = _string(tracker.get("default_artist", ""), "[tracker].default_artist").strip()
    skip_rows_raw = tracker.get("skip_rows", [])
    if not isinstance(skip_rows_raw, list):
        raise ConfigError("[tracker].skip_rows must be a list of { column, pattern } tables.")
    skip_rows: list[ExtractorSpec] = []
    for index, item in enumerate(skip_rows_raw):
        if not isinstance(item, dict):
            raise ConfigError(f"[tracker].skip_rows[{index}] must be a {{ column, pattern }} table.")
        skip_rows.append(_extractor_from_dict(item, f"[tracker].skip_rows[{index}]"))
    ignore_headings_raw = tracker.get("era_heading_ignore", list(DEFAULT_ERA_HEADING_IGNORE))
    if not isinstance(ignore_headings_raw, list) or not all(isinstance(item, str) for item in ignore_headings_raw):
        raise ConfigError("[tracker].era_heading_ignore must be a list of regular expressions.")
    era_heading_ignore: list[str] = []
    for index, pattern in enumerate(ignore_headings_raw):
        if not pattern.strip():
            raise ConfigError(f"[tracker].era_heading_ignore[{index}] cannot be empty.")
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(f"[tracker].era_heading_ignore[{index}] is not a valid regular expression: {exc}.") from exc
        if pattern not in era_heading_ignore:
            era_heading_ignore.append(pattern)
    tab_names_raw = tracker.get("tab_names", ["Unreleased", "Released"])
    if not isinstance(tab_names_raw, list) or not all(isinstance(item, str) for item in tab_names_raw):
        raise ConfigError("[tracker].tab_names must be a list of Sheet tab names.")
    tab_names: list[str] = []
    for item in tab_names_raw:
        name = item.strip()
        if name and name not in tab_names:
            tab_names.append(name)
    visible_portions_raw = tracker.get("visible_portions", ["OG File", "Full", "Cut", "Tagged"])
    if not isinstance(visible_portions_raw, list) or not all(isinstance(item, str) for item in visible_portions_raw):
        raise ConfigError("[tracker].visible_portions must be a list of tracker portion labels.")
    visible_portions: list[str] = []
    for item in visible_portions_raw:
        name = item.strip()
        if name and name.casefold() not in {existing.casefold() for existing in visible_portions}:
            visible_portions.append(name)
    visible_types_raw = tracker.get("visible_types", ["Demo"])
    if not isinstance(visible_types_raw, list) or not all(isinstance(item, str) for item in visible_types_raw):
        raise ConfigError("[tracker].visible_types must be a list of tracker type labels.")
    visible_types: list[str] = []
    for item in visible_types_raw:
        name = item.strip()
        if name and name.casefold() not in {existing.casefold() for existing in visible_types}:
            visible_types.append(name)

    artistgrid_table = _table(data, "artistgrid")
    _reject_unknown(artistgrid_table, {"directory_url"}, "[artistgrid]")
    artistgrid_directory_url = _string(
        artistgrid_table.get("directory_url", DEFAULT_ARTISTGRID_DIRECTORY_URL),
        "[artistgrid].directory_url",
        allow_empty=False,
    ).strip()
    if not artistgrid_directory_url.lower().startswith(("http://", "https://")):
        raise ConfigError("[artistgrid].directory_url must be an http(s) URL.")

    columns_table = _table(data, "columns")
    _reject_unknown(columns_table, TRACKER_FIELDS, "[columns]")
    columns = {
        name: _column_spec(value, f"columns.{name}")
        for name, value in columns_table.items()
    }
    if not columns.get("title") or not (columns["title"].aliases or columns["title"].extractors):
        raise ConfigError("[columns].title is required. Add the tracker's title column name.")

    parsing_table = _table(data, "parsing")
    _reject_unknown(
        parsing_table,
        {"first_line_only", "artist_prefix", "features_in_title", "strip_title_symbols", "versions_in_title"},
        "[parsing]",
    )
    for key in ("first_line_only", "features_in_title", "strip_title_symbols", "versions_in_title"):
        if key in parsing_table and not isinstance(parsing_table[key], bool):
            raise ConfigError(f"[parsing].{key} must be true or false.")
    parsing = ParsingConfig(
        first_line_only=parsing_table.get("first_line_only", True),
        artist_prefix=_string(parsing_table.get("artist_prefix", ""), "[parsing].artist_prefix"),
        features_in_title=parsing_table.get("features_in_title", False),
        strip_title_symbols=parsing_table.get("strip_title_symbols", True),
        versions_in_title=parsing_table.get("versions_in_title", False),
    )

    features_table = _table(data, "features")
    _reject_unknown(
        features_table,
        {"placement", "prefix", "separator", "last_separator", "title_suffix", "artist_suffix"},
        "[features]",
    )
    placement = features_table.get("placement", "title")
    if placement not in FEATURE_PLACEMENTS:
        raise ConfigError("[features].placement must be \"title\", \"artist\", or \"tracker\".")
    features = FeatureConfig(
        placement=placement,
        prefix=_string(features_table.get("prefix", "feat. "), "[features].prefix"),
        separator=_string(features_table.get("separator", ", "), "[features].separator"),
        last_separator=_string(features_table.get("last_separator", " & "), "[features].last_separator"),
        title_suffix=_string(features_table.get("title_suffix", " ({features})"), "[features].title_suffix"),
        artist_suffix=_string(features_table.get("artist_suffix", ", {names}"), "[features].artist_suffix"),
    )
    _validate_template(features.title_suffix, frozenset({"features"}), "[features].title_suffix")
    _validate_template(features.artist_suffix, frozenset({"names"}), "[features].artist_suffix")

    rules_table = _table(data, "tag_rules")
    _reject_unknown(rules_table, TAG_KEYS, "[tag_rules]")
    tag_rules: dict[str, str] = {}
    for key, value in rules_table.items():
        template = _string(value, f"[tag_rules].{key}")
        _validate_template(template, TEMPLATE_FIELDS, f"[tag_rules].{key}")
        tag_rules[key] = template

    matching_table = _table(data, "matching")
    _reject_unknown(matching_table, {"length_tolerance_seconds", "fuzzy_title_threshold"}, "[matching]")
    tolerance = _number(
        matching_table.get("length_tolerance_seconds", 3.0),
        "[matching].length_tolerance_seconds",
        minimum=0.0,
        maximum=60.0,
    )
    threshold = _number(
        matching_table.get("fuzzy_title_threshold", 86.0),
        "[matching].fuzzy_title_threshold",
        minimum=0.0,
        maximum=100.0,
    )

    tags_table = _table(data, "tags")
    _reject_unknown(tags_table, {"clear_empty_fields"}, "[tags]")
    clear_empty = tags_table.get("clear_empty_fields", False)
    if not isinstance(clear_empty, bool):
        raise ConfigError("[tags].clear_empty_fields must be true or false.")

    scan_table = _table(data, "scan")
    _reject_unknown(scan_table, {"extensions"}, "[scan]")
    raw_extensions = scan_table.get("extensions", list(DEFAULT_EXTENSIONS))
    if not isinstance(raw_extensions, list) or not raw_extensions:
        raise ConfigError("[scan].extensions must be a non-empty list, for example [\".mp3\", \".flac\"].")
    extensions: list[str] = []
    for item in raw_extensions:
        ext = _string(item, "[scan].extensions[]", allow_empty=False).strip().lower()
        if not ext.startswith(".") or len(ext) < 2 or "/" in ext or "\\" in ext:
            raise ConfigError(f"[scan].extensions entry {item!r} must look like \".mp3\".")
        if ext not in extensions:
            extensions.append(ext)

    covers_table = _table(data, "covers")
    covers: dict[str, str] = {}
    seen_eras: dict[str, str] = {}
    for era, raw_path in covers_table.items():
        era_name = _string(era, "[covers] key", allow_empty=False).strip()
        if not era_name:
            raise ConfigError("[covers] contains an empty era name.")
        cover_path = _string(raw_path, f"[covers].{era}", allow_empty=False).strip()
        if not cover_path:
            raise ConfigError(f"[covers].{era} cannot be empty. Remove the line if this era has no cover.")
        key = " ".join(era_name.split()).casefold()
        if key in seen_eras:
            raise ConfigError(
                f"[covers] eras {seen_eras[key]!r} and {era_name!r} are the same when case and spacing are ignored."
            )
        seen_eras[key] = era_name
        covers[era_name] = cover_path

    return AppConfig(
        source=_string(app.get("source", ""), "[app].source").strip(),
        header_row=header_row,
        delimiter=delimiter,
        default_artist=default_artist,
        columns=columns,
        parsing=parsing,
        features=features,
        tag_rules=tag_rules,
        length_tolerance_seconds=tolerance,
        fuzzy_title_threshold=threshold,
        clear_empty_fields=clear_empty,
        extensions=tuple(extensions),
        covers=covers,
        skip_rows=tuple(skip_rows),
        era_heading_ignore=tuple(era_heading_ignore),
        tab_names=tuple(tab_names),
        visible_portions=tuple(visible_portions),
        visible_types=tuple(visible_types),
        artistgrid_directory_url=artistgrid_directory_url,
        path=path,
    )


def load_config(path: str | Path) -> AppConfig:
    config_path = Path(path).expanduser().resolve()
    try:
        text = config_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as exc:
        raise ConfigError(f"Configuration file not found: {config_path}") from exc
    except OSError as exc:
        raise ConfigError(f"Could not read the configuration file: {exc}") from exc
    return parse_config(text, config_path)


def update_config_settings(
    path: str | Path,
    *,
    length_tolerance_seconds: float | None = None,
    fuzzy_title_threshold: float | None = None,
    clear_empty_fields: bool | None = None,
    feature_placement: str | None = None,
    album_template: str | None = None,
    covers: dict[str, str] | None = None,
    versions_in_title: bool | None = None,
) -> AppConfig:
    """Update user-facing settings while preserving the rest of the TOML file."""

    try:
        import tomlkit
    except ModuleNotFoundError as exc:  # pragma: no cover - runtime dependency
        raise ConfigError("tomlkit is required to save settings.") from exc

    config_path = Path(path).expanduser().resolve()
    try:
        original = config_path.read_text(encoding="utf-8-sig")
        document = tomlkit.parse(original)
    except FileNotFoundError as exc:
        raise ConfigError(f"Configuration file not found: {config_path}") from exc
    except Exception as exc:
        raise ConfigError(f"Could not parse {config_path}: {exc}.") from exc

    def ensure_table(name: str) -> Any:
        value = document.get(name)
        if value is None:
            value = tomlkit.table()
            document[name] = value
        return value

    matching = ensure_table("matching")
    tags = ensure_table("tags")
    try:
        if length_tolerance_seconds is not None:
            matching["length_tolerance_seconds"] = round(float(length_tolerance_seconds), 2)
        if fuzzy_title_threshold is not None:
            matching["fuzzy_title_threshold"] = round(float(fuzzy_title_threshold), 2)
        if clear_empty_fields is not None:
            tags["clear_empty_fields"] = bool(clear_empty_fields)
        if feature_placement is not None:
            ensure_table("features")["placement"] = feature_placement
        if album_template is not None:
            ensure_table("tag_rules")["album"] = album_template
        if versions_in_title is not None:
            ensure_table("parsing")["versions_in_title"] = bool(versions_in_title)
        if covers is not None:
            covers_table = tomlkit.table()
            for era, cover_path in covers.items():
                covers_table[era] = cover_path
            document["covers"] = covers_table
        updated = tomlkit.dumps(document)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Could not update settings: {exc}.") from exc

    parsed = parse_config(updated, config_path)
    try:
        config_path.write_text(updated, encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Could not save settings: {exc}") from exc
    return parsed


def _normalise_header(value: str) -> str:
    return " ".join(value.replace("\ufeff", "").replace("\u00a0", " ").strip().split()).casefold()


def resolve_column(headers: list[str], spec: ColumnSpec, field_name: str) -> ResolvedColumn | None:
    """Resolve one configured field to a column.

    Direct header matches are tried before regex extractors. Wildcards use
    shell-style matching (``*`` and ``?``) after trimming and case-folding.
    """

    normalised = [_normalise_header(header) for header in headers]
    for alias in spec.aliases:
        wanted = _normalise_header(alias)
        if "*" in wanted or "?" in wanted or "[" in wanted:
            matches = [i for i, header in enumerate(normalised) if fnmatch.fnmatchcase(header, wanted)]
            if len(matches) > 1:
                found = ", ".join(repr(headers[i]) for i in matches)
                raise ConfigError(
                    f"[columns].{field_name}: pattern {alias!r} matches more than one header ({found}). "
                    "Make it more specific."
                )
            if len(matches) == 1:
                return ResolvedColumn(matches[0], headers[matches[0]])
        else:
            matches = [i for i, header in enumerate(normalised) if header == wanted]
            if len(matches) > 1:
                found = ", ".join(repr(headers[i]) for i in matches)
                raise ConfigError(
                    f"[columns].{field_name}: {alias!r} matches duplicate headers ({found}). "
                    "Rename one header or use a more specific pattern."
                )
            if len(matches) == 1:
                return ResolvedColumn(matches[0], headers[matches[0]])

    for extractor in spec.extractors:
        source_spec = ColumnSpec(aliases=extractor.column_aliases)
        source = resolve_column(headers, source_spec, f"{field_name} extractor")
        if source is not None:
            return ResolvedColumn(source.index, source.header, extractor.pattern)
    return None
