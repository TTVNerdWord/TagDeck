"""Load and validate JPEG/PNG cover images assigned to tracker eras."""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from pathlib import Path

from .errors import CoverError

MAX_COVER_BYTES = 12 * 1024 * 1024


def _detect_mime(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    raise CoverError("Cover art must be a JPG or PNG image.")


@dataclass(frozen=True)
class CoverImage:
    path: Path
    filename: str
    mime: str
    data: bytes
    sha256: str

    def data_uri(self) -> str:
        encoded = base64.b64encode(self.data).decode("ascii")
        return f"data:{self.mime};base64,{encoded}"


def load_cover(path: str | Path, *, base_dir: Path | None = None) -> CoverImage:
    raw = str(path).strip().strip('"')
    if not raw:
        raise CoverError("Choose a JPG or PNG image.")
    file_path = Path(raw).expanduser()
    if not file_path.is_absolute() and base_dir is not None:
        file_path = base_dir / file_path
    file_path = file_path.resolve()
    try:
        if not file_path.is_file():
            raise CoverError(f"Cover image not found: {file_path}")
        size = file_path.stat().st_size
        if size > MAX_COVER_BYTES:
            raise CoverError(f"Cover image is larger than 12 MB: {file_path.name}")
        data = file_path.read_bytes()
    except CoverError:
        raise
    except OSError as exc:
        raise CoverError(f"Could not read cover image {file_path.name}: {exc}") from exc
    mime = _detect_mime(data)
    return CoverImage(
        path=file_path,
        filename=file_path.name,
        mime=mime,
        data=data,
        sha256=hashlib.sha256(data).hexdigest(),
    )
