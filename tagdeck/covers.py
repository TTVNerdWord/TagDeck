"""Load and validate JPEG/PNG cover images assigned to tracker eras."""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from io import BytesIO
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

    def thumbnail_data_uri(self, max_size: int = 96) -> str:
        """Return a small preview so Settings does not load full covers into the UI."""

        try:
            from PIL import Image, ImageOps

            with Image.open(BytesIO(self.data)) as source:
                source.load()
                oriented = ImageOps.exif_transpose(source)
                has_alpha = oriented.mode in ("RGBA", "LA") or (
                    oriented.mode == "P" and "transparency" in oriented.info
                )
                image = oriented.convert("RGBA" if has_alpha else "RGB")
                image.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
                output = BytesIO()
                if has_alpha:
                    image.save(output, format="PNG", optimize=True)
                    mime = "image/png"
                else:
                    image.save(output, format="JPEG", quality=82, optimize=True)
                    mime = "image/jpeg"
        except Exception:
            return self.data_uri()
        if len(output.getvalue()) >= len(self.data):
            return self.data_uri()
        encoded = base64.b64encode(output.getvalue()).decode("ascii")
        return f"data:{mime};base64,{encoded}"


def _cover_path(path: str | Path, *, base_dir: Path | None = None) -> Path:
    raw = str(path).strip().strip('"')
    if not raw:
        raise CoverError("Choose a JPG or PNG image.")
    file_path = Path(raw).expanduser()
    if not file_path.is_absolute() and base_dir is not None:
        file_path = base_dir / file_path
    return file_path.resolve()


def validate_cover(path: str | Path, *, base_dir: Path | None = None) -> Path:
    """Check a cover's file metadata and signature without loading its pixels."""

    file_path = _cover_path(path, base_dir=base_dir)
    try:
        if not file_path.is_file():
            raise CoverError(f"Cover image not found: {file_path}")
        size = file_path.stat().st_size
        if size > MAX_COVER_BYTES:
            raise CoverError(f"Cover image is larger than 12 MB: {file_path.name}")
        with file_path.open("rb") as handle:
            header = handle.read(8)
    except CoverError:
        raise
    except OSError as exc:
        raise CoverError(f"Could not read cover image {file_path.name}: {exc}") from exc
    _detect_mime(header)
    return file_path


def load_cover(path: str | Path, *, base_dir: Path | None = None) -> CoverImage:
    file_path = validate_cover(path, base_dir=base_dir)
    try:
        data = file_path.read_bytes()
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
