"""Room on the disk: asked before something is stored that takes real space."""

import os
from enum import StrEnum
from pathlib import Path

from filamentry.core.errors import DiskFullError
from filamentry.core.settings import get_settings

__all__ = ["DiskFullError", "SpaceFor", "free_bytes", "free_in", "has_space", "require_space"]

MB = 1_000_000
GB = 1000 * MB


class SpaceFor(StrEnum):
    # Files of the owner, reading folders, photos, camera pictures and the demo data.
    FILES = "files"
    # What can be made again. It stops earlier, so that the last space is left for files.
    PREVIEWS = "previews"


# docs/design/D9.md, "Disk".
LEAST_FREE_BYTES = {SpaceFor.FILES: 100 * MB, SpaceFor.PREVIEWS: 1 * GB}


def free_in(folder: Path) -> int:
    """What this process may still write on the disk of ``folder``. ``OSError`` when it is away."""
    # Of the opened folder, not by its path: the tests of the watched folder replace ``os.statvfs``.
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)

    try:
        disk = os.fstatvfs(descriptor)
    finally:
        os.close(descriptor)

    return disk.f_bavail * disk.f_frsize


def free_bytes() -> int | None:
    """What is free for files, on the fullest of their disks. None: no folder can be reached.

    The database is on a disk that this process can't see. When that is another one and it is full,
    PostgreSQL says so at the first write (``errors.is_database_disk_full``).
    """
    settings = get_settings()
    free = []

    for folder in (
        settings.originals_dir,
        settings.pictures_dir,
        settings.derived_dir,
        settings.cache_dir,
    ):
        try:
            free.append(free_in(folder))
        except OSError:
            # Out of reach is another problem than full, with its own message.
            continue

    return min(free, default=None)


def has_space(purpose: SpaceFor = SpaceFor.FILES) -> bool:
    free = free_bytes()

    return free is None or free >= LEAST_FREE_BYTES[purpose]


def require_space(purpose: SpaceFor = SpaceFor.FILES) -> None:
    """Raises ``DiskFullError`` when there is too little room left for this.

    Call it before anything is written. Background work catches the refusal, or asks ``has_space``,
    and goes on without the picture or preview. Weighing, results, settings and clearing never ask.
    """
    if not has_space(purpose):
        raise DiskFullError
