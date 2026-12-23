"""Camera pictures kept for a short while in the cache volume."""

from pathlib import Path
from uuid import UUID

from filamentry.core.settings import get_settings

EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",  # the synthetic replay
}
RASTER_TYPES = ("image/jpeg", "image/png", "image/webp")


def readable_type(data: bytes) -> str | None:
    """The picture format by its first bytes, never by its name. None when unreadable."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"

    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"

    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"

    if data.lstrip().startswith(b"<svg"):
        return "image/svg+xml"

    return None


def path_of(relative: str) -> Path:
    return get_settings().cache_dir / relative


def save(folder: str, name: UUID, media_type: str, data: bytes) -> str:
    """Returns the path relative to the cache folder."""
    relative = f"ai/{folder}/{name}{EXTENSIONS.get(media_type, '.bin')}"
    target = path_of(relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)

    return relative


def delete(relative: str) -> None:
    path_of(relative).unlink(missing_ok=True)
