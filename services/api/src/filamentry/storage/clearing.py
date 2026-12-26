"""Clearing what can be made again. Originals, pictures and the database are out of reach here."""

import time
from collections.abc import Collection
from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.disk import SpaceFor, has_space
from filamentry.core.settings import get_settings
from filamentry.imports import service as imports
from filamentry.storage import borrowed, history, usage
from filamentry.storage.contracts import StoredKind
from filamentry.storage.folders import empty_folder

# In the cache: the newest camera pictures, which the live view and the detector use, and pictures
# of alerts that the worker has not moved to their own folder yet.
KEPT_IN_CACHE = frozenset({"camera", "ai"})
# Where the reader of a file works, below the folder of that file.
WORKING_PREFIX = ".reading-"
# A reader takes minutes at most; older ones are left behind by a worker that was killed.
WORKING_FOLDER_AGE_S = 3600
# A file that is just being read gets its picture from that.
READ_BY_NOW = timedelta(hours=1)


def _is_being_read(path: Path) -> bool:
    if not path.name.startswith(WORKING_PREFIX):
        return False

    try:
        return time.time() - path.stat().st_mtime < WORKING_FOLDER_AGE_S
    except OSError:
        return False


def is_kept_in_cache(path: Path) -> bool:
    return path.parent == get_settings().cache_dir and path.name in KEPT_IN_CACHE


def delete_cache_files() -> int:
    return empty_folder(get_settings().cache_dir, skip=is_kept_in_cache)


def delete_preview_files(kept_folders: Collection[str] = ()) -> int:
    """``kept_folders``: below the derived folder, those of the imports that are open."""
    root = get_settings().derived_dir
    kept = {root / one for one in kept_folders}

    return empty_folder(root, skip=lambda path: path in kept or _is_being_read(path))


def note_cleared_cache(session: Session, actor: Actor, freed_bytes: int) -> None:
    usage.count(session, [StoredKind.CACHE])
    history.cleared(session, actor, "cache", freed_bytes)


def note_cleared_previews(session: Session, actor: Actor, freed_bytes: int) -> None:
    make_previews_again(session)
    usage.count(session, [StoredKind.PREVIEWS, StoredKind.CACHE])
    history.cleared(session, actor, "previews", freed_bytes)


def make_previews_again(session: Session) -> int:
    """Queues a drawing for every model file whose picture is gone. Returns how many.

    Goes by what is on the disk, so it also picks up after a clearing that broke off, a restore and
    a time without room. Without room it changes nothing: a later round does it.
    """
    if not has_space(SpaceFor.PREVIEWS):
        return 0

    waiting = {
        **dict(borrowed.files_never_drawn(session, utc_now() - READ_BY_NOW)),
        **dict(borrowed.forget_lost_previews(session)),
    }

    for stored_file_id, name in waiting.items():
        imports.queue_pictures(session, stored_file_id, name)

    return len(waiting)
