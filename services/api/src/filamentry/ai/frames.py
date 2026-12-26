"""The pictures of the detector and of trials, in the volume for pictures.

They can't be made again, so they are no cache: "Clear cache" never reaches them. How long they are
kept is up to ``retention``.
"""

import logging
import shutil
from datetime import datetime
from pathlib import Path
from uuid import UUID

from filamentry.core.disk import require_space
from filamentry.core.settings import get_settings

logger = logging.getLogger(__name__)

# Below the folder for pictures, beside those of prints.
FOLDER = "ai"

EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",  # the synthetic replay
}
# What the detector looked at; trials have their own folder.
EVIDENCE_FOLDER = "evidence"
# Its time is the moment of the last restore. The data from before that restore is kept until the
# next good backup and still names older pictures, while the database in use may not.
KEPT_MARK = ".kept-since-restore"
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
    """Where the picture is. Until the worker has moved them, older ones are still in the cache."""
    path = get_settings().pictures_dir / relative
    earlier = _earlier_path(relative)

    return earlier if not path.exists() and earlier.exists() else path


def _earlier_path(relative: str) -> Path:
    return get_settings().cache_dir / relative


def save(folder: str, name: UUID, media_type: str, data: bytes) -> str:
    """Returns the path relative to the folder for pictures."""
    # A look of the detector goes on without this check: a refusal would end its job.
    if folder != EVIDENCE_FOLDER:
        require_space()

    relative = f"{FOLDER}/{folder}/{name}{EXTENSIONS.get(media_type, '.bin')}"
    target = get_settings().pictures_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)

    return relative


def delete(relative: str) -> None:
    (get_settings().pictures_dir / relative).unlink(missing_ok=True)
    _earlier_path(relative).unlink(missing_ok=True)


def keep_older_pictures() -> None:
    """From now on the clean-up leaves the present pictures, until ``let_go_of_older_pictures``."""
    mark = get_settings().pictures_dir / KEPT_MARK
    mark.touch()


def let_go_of_older_pictures() -> None:
    (get_settings().pictures_dir / KEPT_MARK).unlink(missing_ok=True)


def _kept_until() -> float:
    try:
        return (get_settings().pictures_dir / KEPT_MARK).stat().st_mtime
    except FileNotFoundError:
        return float("-inf")


def stored_before(folder: str, moment: datetime) -> list[str]:
    """The pictures in this folder that were written before ``moment``, as relative paths.

    Those that are kept since a restore are left out.
    """
    root = get_settings().pictures_dir / FOLDER / folder
    kept_until = _kept_until()

    if not root.is_dir():
        return []

    return [
        f"{FOLDER}/{folder}/{path.name}"
        for path in root.iterdir()
        if kept_until < path.stat().st_mtime < moment.timestamp()
    ]


def move_out_of_cache() -> None:
    """Brings the pictures of earlier versions, which were in the cache, to their own folder.

    Safe to repeat and to break off: a picture leaves the cache only once its copy is complete.
    The stored paths stay the same, because they are relative.
    """
    earlier_root = get_settings().cache_dir / FOLDER

    if not earlier_root.is_dir():
        return

    for earlier in sorted(earlier_root.rglob("*")):
        if earlier.is_symlink() or not earlier.is_file():
            continue

        target = get_settings().pictures_dir / earlier.relative_to(get_settings().cache_dir)

        try:
            _move(earlier, target)
        except OSError as failure:
            # A full disk, for example. It stays readable where it is; the next start tries again.
            logger.error("A picture stays in the cache for now (%s)", type(failure).__name__)


def _move(earlier: Path, target: Path) -> None:
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        unfinished = target.with_name(f".{target.name}.tmp")
        # With its time, because that decides how long it is kept.
        shutil.copy2(earlier, unfinished)
        unfinished.replace(target)

    earlier.unlink()
