"""Which pictures the app keeps, and where: their origin, hashes, saving, deleting and clean-up.

All folders are below ``FILAMENTRY_PICTURES_DIR``. The recent pictures that the detector looked at
are in ``frames``: they go by themselves, and the app does without them.

First the database, then the file. A picture is written before its row is saved, and deleted after
its row is gone. What a failure in between leaves behind has no row; the clean-up takes it away.
"""

import io
import logging
import warnings
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from pathlib import Path, PurePosixPath
from uuid import UUID

from PIL import Image
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai.frames import EXTENSIONS, KEPT_MARK
from filamentry.alerts.contracts import PICTURES_FOLDER as ALERTS_FOLDER
from filamentry.core.database import unit_of_work
from filamentry.core.disk import require_space
from filamentry.core.settings import get_settings

logger = logging.getLogger(__name__)

TRIALS_FOLDER = "trials"
SAVED_FOLDER = "saved"  # "Save pictures of my next print"

# What storage counts, backs up and never clears.
KEPT_FOLDERS = (ALERTS_FOLDER, TRIALS_FOLDER, SAVED_FOLDER)
# ``alerts`` writes and deletes its own.
_OWN_FOLDERS = (TRIALS_FOLDER, SAVED_FOLDER)

# The same limit as for a photo in the library: a small file can claim to be larger than memory.
MOST_PIXELS = 51_000_000
_READABLE = ("JPEG", "PNG", "WEBP")

# A new picture is on disk just before its row is saved, so a young file is never touched.
UNREFERENCED_AFTER = timedelta(minutes=10)


class PictureOrigin(StrEnum):
    """Where a picture came from, stored with it for good. It decides which trial may have it.

    The first two have the values of ``AlertPictureOrigin``.
    """

    OWN_PRINTER = "own_printer"
    RECORDING = "recording"
    SAMPLE_SET = "sample_set"
    OWNER_FILE = "owner_file"  # chosen by the owner; also the origin when it isn't known


# ── Recognising a picture ───────────────────────────────────────────────────────────────────────
def file_hash(data: bytes) -> str:
    """The same bytes."""
    return sha256(data).hexdigest()


def pixel_hash(data: bytes) -> str | None:
    """The same picture, also when it was saved again without loss. None: it can't be read."""
    try:
        with warnings.catch_warnings():
            # The limit below decides, not the warning of the library.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)

            with Image.open(io.BytesIO(data), formats=_READABLE) as image:
                if image.width * image.height > MOST_PIXELS:
                    return None

                pixels = image.convert("RGB")
    except OSError, ValueError, SyntaxError, Image.DecompressionBombError:
        # What Pillow raises for damaged files differs per format.
        return None

    size = f"{pixels.width}x{pixels.height}:".encode()

    return sha256(size + pixels.tobytes()).hexdigest()


# ── Files ───────────────────────────────────────────────────────────────────────────────────────
def path_of(relative: str) -> Path:
    """Where a stored path is. ``ValueError`` for one that isn't of a kept picture."""
    parts = PurePosixPath(relative).parts

    if len(parts) != 3 or parts[0] not in KEPT_FOLDERS or ".." in parts:
        raise ValueError("Not the path of a kept picture.")

    return get_settings().pictures_dir.joinpath(*parts)


def save(folder: str, owner_id: UUID, picture_id: UUID, media_type: str, data: bytes) -> str:
    """Writes the picture of this trial or saved print, and returns the path to store.

    Raises ``DiskFullError`` below the limit for files, and ``OSError`` when writing fails.
    """
    if folder not in _OWN_FOLDERS:
        raise ValueError("This folder belongs to another module.")

    require_space()

    relative = f"{folder}/{owner_id}/{picture_id}{EXTENSIONS.get(media_type, '.bin')}"
    target = path_of(relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    unfinished = target.with_name(f".{target.name}.tmp")

    try:
        unfinished.write_bytes(data)
        unfinished.replace(target)
    except OSError:
        unfinished.unlink(missing_ok=True)
        raise

    return relative


def delete(relative: str) -> None:
    """The file only. Its row has to be gone already: see ``delete_after_commit``."""
    path_of(relative).unlink(missing_ok=True)


def delete_after_commit(session: Session, paths: Iterable[str]) -> None:
    """Once the rows are really gone. Nothing happens when the transaction rolls back."""
    going = tuple(paths)

    if not going:
        return

    def remove(_: Session) -> None:
        event.remove(session, "after_rollback", keep)

        for path in going:
            _try_to_delete(path)

    def keep(_: Session) -> None:
        event.remove(session, "after_commit", remove)

    event.listen(session, "after_commit", remove, once=True)
    event.listen(session, "after_rollback", keep, once=True)


def _try_to_delete(relative: str) -> None:
    try:
        delete(relative)
    except OSError:
        # The app no longer offers it, and the clean-up tries again.
        logger.exception("A picture could not be removed; it is tried again later")


# ── Clean-up ────────────────────────────────────────────────────────────────────────────────────
def remove_unreferenced(
    factory: sessionmaker[Session],
    folder: str,
    referenced: Callable[[Session], set[str]],
    now: datetime,
) -> None:
    """Removes the files in ``folder`` that no row names. ``referenced`` gives the stored paths."""
    # Files first, then the database: a picture stored in between is in neither list.
    candidates = _stored_before(folder, now - UNREFERENCED_AFTER)

    if not candidates:
        return

    with unit_of_work(factory) as session:
        in_use = referenced(session)

    for path in candidates:
        if path not in in_use:
            _try_to_delete(path)


def _stored_before(folder: str, moment: datetime) -> list[str]:
    """Those of before the last restore are left out: the data from before it still names them."""
    if folder not in _OWN_FOLDERS:
        raise ValueError("This folder belongs to another module.")

    root = get_settings().pictures_dir
    kept_until = _written_at(root / KEPT_MARK)
    found = []

    for path in (root / folder).glob("*/*"):
        written_at = _written_at(path)

        if written_at is None or not path.is_file():
            continue

        is_kept = kept_until is not None and written_at <= kept_until

        if not is_kept and written_at < moment.timestamp():
            found.append(path.relative_to(root).as_posix())

    return found


def _written_at(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except FileNotFoundError:
        return None
