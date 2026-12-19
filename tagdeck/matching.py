"""Reliability-ordered matching: original filename, title, then duration."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Iterable

from rapidfuzz import fuzz

from .config import AppConfig
from .models import Candidate, MatchResult, TrackerData, TrackerRow

_BRACKETED = re.compile(r"[\(\[\{]([^\(\)\[\]\{\}]{1,160})[\)\]\}]")
_NOISE_WORDS = re.compile(
    r"\b(?:prod|produced|feat|ft|featuring|with|mixed|mastered|mastering|engineer|engineered|\d+\s*(?:kbps|kbit)|"
    r"kbps|kbit|khz|mp3|flac|m4a|wav|ogg|opus|cdq|hq|lossless|snippet|leak|unreleased|explicit|"
    r"dirty|clean|lyrics|lyric|audio|video)\b",
    re.IGNORECASE,
)
_UNBRACKETED_FEATURE = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.IGNORECASE)
_TRACK_NUMBER_PREFIX = re.compile(r"^\s*\d{1,3}\s*(?:[\.\)\-–—]|_)\s+")


def _fold_text(text: str) -> str:
    value = unicodedata.normalize("NFKC", text)
    value = unicodedata.normalize("NFKD", value)
    value = "".join(char for char in value if unicodedata.category(char) != "Mn")
    return value.casefold()


def strip_audio_extension(filename: str, extensions: Iterable[str]) -> str:
    value = filename.strip().strip('"')
    extension = Path(value).suffix.lower()
    if extension in set(extensions):
        return value[: -len(extension)]
    return value


def normalise_filename(filename: str, extensions: Iterable[str]) -> str:
    """Normalise an original filename without doing fuzzy matching on it."""

    value = filename.strip().strip('"').replace("\\", "/").split("/")[-1]
    value = strip_audio_extension(value, extensions)
    value = unicodedata.normalize("NFKC", value).casefold()
    value = value.replace("_", " ")
    value = re.sub(r"[–—−]", "-", value)
    value = re.sub(r"\s*-\s*", "-", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip(" .")


def _canonicalise_versions(text: str) -> str:
    def replacement(match: re.Match[str]) -> str:
        first = int(match.group(1))
        second = match.group(2)
        suffix = f"-v{int(second)}" if second is not None else ""
        return f" v{first}{suffix} "

    bracketed = re.compile(
        r"[\[\(\{]\s*(?:version|ver\.?|v)\.?\s*(\d{1,2})"
        r"(?:\s*[-–—]\s*(?:version|ver\.?|v)?\.?\s*(\d{1,2}))?\s*[\]\)\}]",
        re.IGNORECASE,
    )
    text = bracketed.sub(replacement, text)
    bare = re.compile(
        r"(?<![a-z0-9])v(?:er(?:sion)?)?\.?\s*(\d{1,2})"
        r"(?:\s*[-–—]\s*v?\.?\s*(\d{1,2}))?(?![a-z0-9])",
        re.IGNORECASE,
    )
    return bare.sub(replacement, text)


def _remove_noise_brackets(text: str) -> str:
    def replacement(match: re.Match[str]) -> str:
        return " " if _NOISE_WORDS.search(match.group(1)) else match.group(0)

    return _BRACKETED.sub(replacement, text)


def _alnum_tokens(text: str, *, keep_ampersand: bool = False) -> str:
    if keep_ampersand:
        text = text.replace("&", " and ")
    for apostrophe in ("'", "\u2019", "\u2018", "`", "\u00b4"):
        text = text.replace(apostrophe, "")
    chars: list[str] = []
    for char in text:
        if char.isalnum():
            chars.append(char)
        else:
            chars.append(" ")
    return " ".join("".join(chars).split())


def clean_title_for_matching(text: str) -> str:
    """Create a comparison key, retaining version markers such as ``v2``."""

    value = _fold_text(text)
    value = value.replace("\u200b", " ")
    value = _canonicalise_versions(value)
    value = _remove_noise_brackets(value)
    value = _UNBRACKETED_FEATURE.sub("", value)
    value = _TRACK_NUMBER_PREFIX.sub("", value)
    return _alnum_tokens(value, keep_ampersand=True)


def _artist_prefix_for_matching(artist: str) -> str:
    value = _fold_text(artist)
    value = _remove_noise_brackets(value)
    value = _UNBRACKETED_FEATURE.sub("", value)
    return _alnum_tokens(value, keep_ampersand=True)


def _format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "unknown"
    rounded = max(0, int(round(seconds)))
    minutes, secs = divmod(rounded, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


_LOCAL_PRODUCER_CREDIT = re.compile(
    r"(?i)(?<![a-z0-9])(?:prod(?:\.|uced)?|producer)(?:\.?\s+by)?(?![a-z0-9]).*$"
)


def _strip_local_producer_credit(stem: str) -> str:
    """Drop an unbracketed 'prod. X' credit from a local filename."""

    return _LOCAL_PRODUCER_CREDIT.sub("", stem.replace("_", " ")).strip(" -_")


class TrackerMatcher:
    """Index a tracker once, then match local files against it."""

    def __init__(self, tracker: TrackerData, config: AppConfig):
        self.tracker = tracker
        self.config = config
        self.rows = tracker.rows
        self.extensions = config.extensions
        self.by_filename: dict[str, list[TrackerRow]] = {}
        self.by_title: dict[str, list[TrackerRow]] = {}
        self.by_alias: dict[str, list[TrackerRow]] = {}
        self.cleaned_titles: list[str] = []
        self.cleaned_aliases: list[list[str]] = []
        self.artist_keys: list[str] = []
        self.tracker_keys_by_row: dict[int, str] = {}
        for row in self.rows:
            original_key = normalise_filename(row.original_filename, self.extensions)
            if original_key:
                self.by_filename.setdefault(original_key, []).append(row)
            title_key = clean_title_for_matching(row.title)
            self.cleaned_titles.append(title_key)
            if title_key:
                self.by_title.setdefault(title_key, []).append(row)
            alias_keys: list[str] = []
            for alias in row.aliases:
                alias_key = clean_title_for_matching(alias)
                if alias_key and alias_key != title_key and alias_key not in alias_keys:
                    alias_keys.append(alias_key)
                    self.by_alias.setdefault(alias_key, []).append(row)
            self.cleaned_aliases.append(alias_keys)
            self.artist_keys.append(_artist_prefix_for_matching(row.artist))
            tracker_label = re.split(r"\s+[\[(]", _fold_text(row.tracker_label), maxsplit=1)[0]
            self.tracker_keys_by_row[row.row_number] = _alnum_tokens(
                tracker_label, keep_ampersand=True
            )

    @staticmethod
    def _dedupe(rows: Iterable[TrackerRow]) -> list[TrackerRow]:
        seen: set[int] = set()
        result: list[TrackerRow] = []
        for row in rows:
            if row.row_number not in seen:
                seen.add(row.row_number)
                result.append(row)
        return result

    def _duration_matches(self, rows: Iterable[TrackerRow], duration: float | None) -> list[TrackerRow]:
        if duration is None:
            return []
        tolerance = self.config.length_tolerance_seconds
        return [
            row
            for row in rows
            if row.length_seconds is not None and abs(row.length_seconds - duration) <= tolerance + 1e-9
        ]

    @staticmethod
    def _candidates(rows: Iterable[TrackerRow], reason: str = "", score: float | None = None) -> list[Candidate]:
        return [
            Candidate(
                row_number=row.row_number,
                title=row.title,
                artist=row.artist,
                era=row.era,
                length_seconds=row.length_seconds,
                score=score if score is not None else None,
                reason=reason,
                tracker_label=row.tracker_label,
                aliases=list(row.aliases),
            )
            for row in rows
        ]

    @staticmethod
    def _row_ref(row: TrackerRow) -> str:
        if row.tracker_label:
            return f"{row.tracker_label} row {row.row_number}"
        return f"tracker row {row.row_number}"

    def _prefer_tracker(self, rows: Iterable[TrackerRow], artist_key: str) -> list[TrackerRow]:
        if not artist_key:
            return []
        return [row for row in rows if self.tracker_keys_by_row.get(row.row_number) == artist_key]

    @staticmethod
    def _local_artist_key(stem: str) -> str:
        parts = re.split(r"\s+[-–—]\s+", stem, maxsplit=1)
        if len(parts) != 2:
            return ""
        return clean_title_for_matching(parts[0])

    def _ambiguous(
        self,
        rows: list[TrackerRow],
        detail: str,
        *,
        reason: str = "",
        score: float | None = None,
    ) -> MatchResult:
        ordered = sorted(
            rows,
            key=lambda row: (
                row.length_seconds is None,
                row.length_seconds or 0.0,
                row.row_number,
            ),
        )
        shown = ordered[:12]
        suffix = f" Showing {len(shown)} of {len(ordered)}." if len(ordered) > len(shown) else ""
        return MatchResult(
            method="ambiguous",
            label="Needs review",
            confidence="low",
            detail=detail + suffix,
            candidates=self._candidates(shown, reason=reason, score=score),
        )

    def _local_title_variants(self, stem: str, artist_key: str) -> list[str]:
        variants: list[str] = []
        sources = [stem, _strip_local_producer_credit(stem)]
        for source in sources:
            base = clean_title_for_matching(source)
            if base and base not in variants:
                variants.append(base)
            generic_split = re.split(r"\s+[-–—]\s+", source, maxsplit=1)
            if len(generic_split) == 2:
                without_prefix = clean_title_for_matching(generic_split[1])
                if without_prefix and without_prefix not in variants:
                    variants.append(without_prefix)
            if base and artist_key and base.startswith(artist_key + " "):
                rest = base[len(artist_key) + 1 :].strip()
                if rest and rest not in variants:
                    variants.append(rest)
        return variants

    def _local_suffix_keys(self, stem: str) -> list[str]:
        """Title/alias phrases at the end of a filename, longest first."""

        keys: list[str] = []
        for variant in self._local_title_variants(stem, ""):
            tokens = variant.split()
            for size in range(1, min(len(tokens), 8) + 1):
                suffix = " ".join(tokens[-size:])
                if size == 1 and len(suffix) < 4:
                    continue
                if suffix not in keys:
                    keys.append(suffix)
        return sorted(keys, key=lambda value: (-len(value.split()), -len(value)))

    def match(self, filename: str, duration_seconds: float | None) -> MatchResult:
        name = filename.replace("\\", "/").split("/")[-1]
        stem = strip_audio_extension(name, self.extensions)
        local_filename_key = normalise_filename(name, self.extensions)
        local_artist_key = self._local_artist_key(stem)
        # When the filename starts with a loaded tracker's artist name, stay
        # inside that artist's tracker(s). This avoids tagging an
        # "Artist - ..." file from a collaborator row in another artist's sheet.
        scoped_rows = self._prefer_tracker(self.rows, local_artist_key)
        allowed_rows = {row.row_number for row in scoped_rows} if scoped_rows else None

        def in_scope(rows: Iterable[TrackerRow]) -> list[TrackerRow]:
            return [row for row in rows if allowed_rows is None or row.row_number in allowed_rows]

        # 1. Exact/original filename match.
        original_rows = in_scope(self.by_filename.get(local_filename_key, []))
        if original_rows:
            unique_rows = self._dedupe(original_rows)
            preferred = self._prefer_tracker(unique_rows, local_artist_key)
            pool = preferred or unique_rows
            if len(pool) == 1:
                return MatchResult(
                    method="original_filename",
                    label="Original filename",
                    confidence="high",
                    detail="Original filename matches the tracker (case, extension, and extra spacing ignored).",
                    row=pool[0],
                    score=100.0,
                )
            by_duration = self._duration_matches(pool, duration_seconds)
            if len(by_duration) == 1:
                return MatchResult(
                    method="original_filename",
                    label="Original filename",
                    confidence="high",
                    detail=f"Original filename matches several rows; duration picked {self._row_ref(by_duration[0])}.",
                    row=by_duration[0],
                    score=100.0,
                )
            return self._ambiguous(
                by_duration or pool,
                f"{len(pool)} tracker rows share this original filename, and nothing narrows it to one.",
                reason="Same original filename",
                score=100.0,
            )

        # 2a. Cleaned title match, including exact duplicate-title handling.
        variants = self._local_title_variants(stem, "")
        exact_rows: list[TrackerRow] = []
        for variant in variants:
            exact_rows.extend(self.by_title.get(variant, []))
        exact_rows = in_scope(self._dedupe(exact_rows))
        if exact_rows:
            preferred = self._prefer_tracker(exact_rows, local_artist_key)
            pool = preferred or exact_rows
            if len(pool) == 1:
                row = pool[0]
                return MatchResult(
                    method="title",
                    label="Title",
                    confidence="high",
                    detail=f"Cleaned title matches {self._row_ref(row)} exactly.",
                    row=row,
                    score=100.0,
                )
            by_duration = self._duration_matches(pool, duration_seconds)
            if len(by_duration) == 1:
                row = by_duration[0]
                return MatchResult(
                    method="title",
                    label="Title",
                    confidence="high",
                    detail=(
                        f"Cleaned title matches {len(pool)} rows; duration picked {self._row_ref(row)}."
                    ),
                    row=row,
                    score=100.0,
                )
            return self._ambiguous(
                by_duration or pool,
                f"{len(pool)} tracker rows have this cleaned title, and nothing narrows it to one.",
                reason="Same cleaned title",
                score=100.0,
            )

        # 2b. Cleaned alternate title match. Primary titles always win if both exist.
        alias_rows: list[TrackerRow] = []
        for variant in variants:
            alias_rows.extend(self.by_alias.get(variant, []))
        alias_rows = in_scope(self._dedupe(alias_rows))
        if alias_rows:
            preferred = self._prefer_tracker(alias_rows, local_artist_key)
            pool = preferred or alias_rows
            if len(pool) == 1:
                row = pool[0]
                return MatchResult(
                    method="alias",
                    label="Alt title",
                    confidence="high",
                    detail=f"Alternate title matches {self._row_ref(row)} exactly.",
                    row=row,
                    score=100.0,
                )
            by_duration = self._duration_matches(pool, duration_seconds)
            if len(by_duration) == 1:
                row = by_duration[0]
                return MatchResult(
                    method="alias",
                    label="Alt title",
                    confidence="high",
                    detail=(
                        f"Alternate title matches {len(pool)} rows; duration picked {self._row_ref(row)}."
                    ),
                    row=row,
                    score=100.0,
                )
            return self._ambiguous(
                by_duration or pool,
                f"{len(pool)} tracker rows have this alternate title, and nothing narrows it to one.",
                reason="Same alternate title",
                score=100.0,
            )

        # 2c. A tracker title or alternate title at the end of a filename that
        # also contains local artist or producer words, e.g.
        # "pbc uzi jotc.mp3" -> alias "JOTC" or "lil o - Gang Lame prod x".
        for suffix in self._local_suffix_keys(stem):
            title_rows = in_scope(self.by_title.get(suffix, []))
            alias_rows = in_scope(self.by_alias.get(suffix, []))
            suffix_rows = self._dedupe(title_rows + alias_rows)
            if not suffix_rows:
                continue
            by_duration = self._duration_matches(suffix_rows, duration_seconds)
            primary_hit = bool(title_rows)
            if primary_hit:
                matched_phrase = title_rows[0].title
            else:
                matched_phrase = next(
                    (
                        alias
                        for row in alias_rows
                        for alias in row.aliases
                        if clean_title_for_matching(alias) == suffix
                    ),
                    alias_rows[0].title if alias_rows else suffix,
                )
            kind = "title" if primary_hit else "alternate title"
            if len(suffix_rows) == 1:
                row = suffix_rows[0]
                return MatchResult(
                    method="title" if primary_hit else "alias",
                    label="Title" if primary_hit else "Alt title",
                    confidence="medium",
                    detail=(
                        f"Filename ends with the tracker {kind} “{matched_phrase}”; extra artist or producer words were ignored."
                    ),
                    row=row,
                    score=100.0,
                )
            if len(by_duration) == 1:
                row = by_duration[0]
                return MatchResult(
                    method="title" if primary_hit else "alias",
                    label="Title" if primary_hit else "Alt title",
                    confidence="medium",
                    detail=(
                        f"Filename ends with the tracker {kind} “{matched_phrase}”; duration picked this row from similar title matches."
                    ),
                    row=row,
                    score=100.0,
                )
            if len(suffix.split()) == 1:
                # A single common word that fits several rows is too weak to
                # claim a match. Let the fuzzy and duration fallbacks decide.
                continue
            return self._ambiguous(
                by_duration or suffix_rows,
                f"{len(suffix_rows)} tracker rows fit the title {matched_phrase!r} at the end of this filename, and nothing narrows it to one.",
                reason="Title in filename",
                score=100.0,
            )

        # 2d. Fuzzy title match. Missing version markers are not ignored: title
        # scores are full-string ratios, so "[V2]" changes the score.
        best_by_row: dict[int, float] = {}
        alias_hit: dict[int, bool] = {}
        for index, row in enumerate(self.rows):
            if allowed_rows is not None and row.row_number not in allowed_rows:
                continue
            tracker_title = self.cleaned_titles[index]
            row_variants = self._local_title_variants(stem, self.artist_keys[index])
            if not row_variants:
                continue
            score = 0.0
            used_alias = False
            if tracker_title:
                score = max(
                    max(fuzz.ratio(local_title, tracker_title), fuzz.token_sort_ratio(local_title, tracker_title))
                    for local_title in row_variants
                )
            for alias_title in self.cleaned_aliases[index]:
                alias_score = max(
                    max(fuzz.ratio(local_title, alias_title), fuzz.token_sort_ratio(local_title, alias_title))
                    for local_title in row_variants
                )
                if alias_score > score + 0.01:
                    score = alias_score
                    used_alias = True
            if score >= self.config.fuzzy_title_threshold:
                best_by_row[row.row_number] = round(float(score), 2)
                alias_hit[row.row_number] = used_alias
        if best_by_row:
            candidate_rows = scoped_rows if allowed_rows is not None else self.rows
            top_score = max(best_by_row[row.row_number] for row in candidate_rows if row.row_number in best_by_row)
            pool = [
                row
                for row in candidate_rows
                if best_by_row.get(row.row_number, -1.0) >= top_score - 0.01
            ]
            if len(pool) == 1:
                row = pool[0]
                source_text = "an alternate title on " if alias_hit.get(row.row_number) else ""
                return MatchResult(
                    method="fuzzy",
                    label="Fuzzy title",
                    confidence="medium",
                    detail=(
                        f"{top_score:.0f}% title similarity to {source_text}{self._row_ref(row)} "
                        f"(minimum {self.config.fuzzy_title_threshold:g}%)."
                    ),
                    row=row,
                    score=top_score,
                )
            by_duration = self._duration_matches(pool, duration_seconds)
            if len(by_duration) == 1:
                row = by_duration[0]
                source_text = "an alternate title on " if alias_hit.get(row.row_number) else ""
                return MatchResult(
                    method="fuzzy",
                    label="Fuzzy title",
                    confidence="medium",
                    detail=(
                        f"{top_score:.0f}% title similarity to {source_text}{self._row_ref(row)}; "
                        "duration picked it "
                        "from equally close title matches."
                    ),
                    row=row,
                    score=top_score,
                )
            return self._ambiguous(
                by_duration or pool,
                f"{len(pool)} tracker rows tie at {top_score:.0f}% title similarity "
                f"(minimum {self.config.fuzzy_title_threshold:g}%).",
                reason=f"{top_score:.0f}% title match",
                score=top_score,
            )

        # 3. Duration fallback.
        if duration_seconds is not None:
            tolerance = self.config.length_tolerance_seconds
            duration_rows = in_scope(self._duration_matches(self.rows, duration_seconds))
            preferred = self._prefer_tracker(duration_rows, local_artist_key)
            pool = preferred or duration_rows
            if len(pool) == 1:
                row = pool[0]
                assert row.length_seconds is not None
                difference = abs(row.length_seconds - duration_seconds)
                return MatchResult(
                    method="length",
                    label="Length",
                    confidence="medium",
                    detail=(
                        f"Duration {_format_duration(duration_seconds)} vs tracker {_format_duration(row.length_seconds)} "
                        f"({difference:.1f} s difference; tolerance ±{tolerance:g} s)."
                    ),
                    row=row,
                )
            if pool:
                differences = sorted(
                    abs((row.length_seconds or 0.0) - duration_seconds) for row in pool
                )
                spread = f"{differences[0]:.1f}–{differences[-1]:.1f} s"
                return self._ambiguous(
                    pool,
                    f"{len(pool)} tracks are within ±{tolerance:g} s of this file ({spread} differences).",
                    reason=f"Within ±{tolerance:g} s",
                )

        return MatchResult(
            method="none",
            label="No match",
            confidence="none",
            detail="No original filename, title, or duration match was found in the tracker.",
        )
