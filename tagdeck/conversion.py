"""Non-destructive, one-click conversion of a scanned folder to MP3 or M4A."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from .audio import CONVERTED_DIR_NAME, read_audio_info, read_cover_payload, scan_audio_files, write_tags
from .config import TAG_KEYS
from .covers import CoverImage
from .errors import AudioError, ConversionError
from .paths import get_asset_dir

CONVERSION_FORMATS: dict[str, dict[str, str]] = {
    "mp3": {
        "label": "MP3",
        "subdir": "MP3",
        "extension": ".mp3",
        "codec": "libmp3lame",
        "bitrate": "320k",
        "quality": "320 kbps",
    },
    "m4a": {
        "label": "M4A",
        "subdir": "M4A",
        "extension": ".m4a",
        "codec": "aac",
        "bitrate": "256k",
        "quality": "AAC 256 kbps",
    },
}


def find_ffmpeg() -> str:
    """Locate a bundled FFmpeg, with a development fallback to imageio-ffmpeg."""

    env_value = os.environ.get("TAGDECK_FFMPEG", "").strip()
    candidates: list[Path] = []
    if env_value:
        candidates.append(Path(env_value).expanduser())
    candidates.append(Path(get_asset_dir()) / "bin" / "ffmpeg.exe")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    try:
        import imageio_ffmpeg  # development / source run only

        executable = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if executable.is_file():
            return str(executable)
    except Exception:
        pass
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    raise ConversionError(
        "FFmpeg is not available. Reinstall TagDeck, or set TAGDECK_FFMPEG to an ffmpeg executable."
    )


def _run_ffmpeg(arguments: list[str], *, timeout: float = 1800.0) -> None:
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        completed = subprocess.run(
            arguments,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creation_flags,
        )
    except FileNotFoundError as exc:
        raise ConversionError("FFmpeg could not be started. The bundled converter is missing.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ConversionError("FFmpeg took too long to convert this file.") from exc
    if completed.returncode != 0:
        message = " ".join((completed.stderr or completed.stdout or "").split())
        raise ConversionError(message[:320] or f"FFmpeg exited with code {completed.returncode}.")


def _destination_for(
    source: Path,
    source_base: Path,
    output_root: Path,
    extension: str,
    reserved: set[str],
) -> Path:
    relative = source.relative_to(source_base)
    directory = output_root / relative.parent
    stem = relative.stem
    candidate = directory / f"{stem}{extension}"
    counter = 2
    while str(candidate).casefold() in reserved:
        candidate = directory / f"{stem} ({counter}){extension}"
        counter += 1
    reserved.add(str(candidate).casefold())
    return candidate


def _transcode(
    source: Path,
    destination: Path,
    target: str,
    ffmpeg: str,
) -> None:
    spec = CONVERSION_FORMATS[target]
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(f".{destination.stem}.tagdeck-tmp{destination.suffix}")
    if temp.exists():
        temp.unlink()
    source_info = read_audio_info(source)
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-i",
        str(source),
        "-map",
        "0:a:0",
        "-vn",
        "-sn",
        "-dn",
        "-map_metadata",
        "-1",
        "-c:a",
        spec["codec"],
        "-b:a",
        spec["bitrate"],
    ]
    if target == "mp3":
        command.extend(["-id3v2_version", "3"])
    else:
        command.extend(["-movflags", "+faststart"])
    command.append(str(temp))
    try:
        _run_ffmpeg(command)
        output_info = read_audio_info(temp)
        if source_info.duration_seconds is not None and output_info.duration_seconds is not None:
            difference = abs(source_info.duration_seconds - output_info.duration_seconds)
            if difference > max(1.0, source_info.duration_seconds * 0.02):
                raise ConversionError(
                    f"Converted duration does not match the original ({difference:.1f} s difference)."
                )
        tags = {
            key: value
            for key, value in source_info.current_tags.items()
            if key in TAG_KEYS and value
        }
        cover_payload = read_cover_payload(source)
        cover: CoverImage | None = None
        if cover_payload is not None:
            data, mime = cover_payload
            cover = CoverImage(
                path=source,
                filename=f"{source.stem} cover",
                mime=mime,
                data=data,
                sha256=hashlib.sha256(data).hexdigest(),
            )
        if tags or cover is not None:
            write_tags(temp, tags, cover=cover)
            check = read_audio_info(temp)
            for key, value in tags.items():
                if check.current_tags.get(key, "") != value:
                    raise ConversionError(f"Converted tag verification failed for {key}.")
            if cover is not None and check.cover_sha256 != cover.sha256:
                raise ConversionError("Converted cover-art verification failed.")
        os.replace(temp, destination)
    except Exception:
        try:
            if temp.exists():
                temp.unlink()
        except OSError:
            pass
        raise


def convert_folder(
    folder: str | Path,
    target: str,
    extensions: tuple[str, ...] | list[str],
    *,
    progress: Callable[[int, int, str, str], None] | None = None,
) -> dict[str, Any]:
    """Convert/copy every scanned audio file, leaving originals untouched."""

    if target not in CONVERSION_FORMATS:
        raise ConversionError("Choose MP3 or M4A as the conversion format.")
    spec = CONVERSION_FORMATS[target]
    try:
        root, paths = scan_audio_files(folder, extensions)
    except AudioError as exc:
        raise ConversionError(str(exc)) from exc
    if not paths:
        raise ConversionError(
            "No supported audio files were found in this folder. Build a preview first or check the folder."
        )
    # Some downloads arrive inside one extra wrapper folder. Mirroring that
    # wrapper creates a pointless TagDeck Converted\MP3\to tagatha\... chain.
    # Use the deepest folder shared by the audio so the output only mirrors
    # the folders that actually distinguish tracks.
    source_base = Path(os.path.commonpath([str(path.parent) for path in paths]))
    try:
        source_base.relative_to(root)
    except ValueError:
        source_base = root
    # When an existing converted folder is used as the music folder, keep
    # using that converted folder rather than nesting another one inside it.
    converted_root = next(
        (candidate for candidate in (root, *root.parents) if candidate.name.casefold() == CONVERTED_DIR_NAME.casefold()),
        None,
    )
    output_root = (
        converted_root / spec["subdir"]
        if converted_root is not None
        else root / CONVERTED_DIR_NAME / spec["subdir"]
    )
    reserved: set[str] = set()
    planned = [
        (
            source,
            _destination_for(source, source_base, output_root, spec["extension"], reserved),
        )
        for source in paths
    ]
    source_paths = {path for path, _ in planned}
    if any(destination in source_paths for _, destination in planned):
        other = "M4A" if target == "mp3" else "MP3"
        raise ConversionError(
            f"Some files are already in TagDeck's {spec['label']} output folder. "
            f"Choose {other} or a different music folder."
        )
    report_root = converted_root.parent if converted_root is not None else root
    ffmpeg = find_ffmpeg() if any(path.suffix.lower() != spec["extension"] for path in paths) else ""
    results: list[dict[str, Any]] = []
    total = len(paths)
    for index, (source, destination) in enumerate(planned, start=1):
        relative = source.relative_to(root).as_posix()
        result: dict[str, Any] = {
            "relative_path": relative,
            "source_path": str(source),
            "output_path": str(destination),
            "output_relative_path": destination.relative_to(report_root).as_posix(),
            "status": "failed",
            "error": "",
        }
        try:
            if source.suffix.lower() == spec["extension"]:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
                result["status"] = "copied"
            else:
                _transcode(source, destination, target, ffmpeg)
                result["status"] = "converted"
        except Exception as exc:
            result["error"] = str(exc) or "Conversion failed."
            if not isinstance(exc, (ConversionError, AudioError, OSError)):
                result["error"] = f"Unexpected error: {exc}"
        results.append(result)
        if progress is not None:
            progress(index, total, relative, result["status"])

    converted = sum(1 for item in results if item["status"] == "converted")
    copied = sum(1 for item in results if item["status"] == "copied")
    failed = sum(1 for item in results if item["status"] == "failed")
    return {
        "target": target,
        "label": spec["label"],
        "quality": spec["quality"],
        "folder": str(root),
        "output_dir": str(output_root),
        "results": results,
        "summary": {
            "total": total,
            "converted": converted,
            "copied": copied,
            "failed": failed,
        },
    }
