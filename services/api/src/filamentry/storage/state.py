"""What the bars on every page go by: is there room, and can the files be reached."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from filamentry.core.disk import GB, SpaceFor, free_bytes, has_space
from filamentry.core.errors import database_disk_is_full, is_database_disk_full
from filamentry.storage.health import are_files_there
from filamentry.storage.models import SINGLE_ROW, StorageWatch

# Below this the storage page and the short lines say how much is left.
LOW_SPACE_BYTES = 5 * GB


@dataclass(frozen=True)
class DiskState:
    # The smallest of the disks for files. None: unknown, because no folder can be reached.
    free_bytes: int | None
    is_low: bool
    # Below 1 GB: no new previews.
    has_room_for_previews: bool
    # Below 100 MB: no new files.
    has_room_for_files: bool
    can_save: bool
    can_reach_files: bool
    files_lost_at: datetime | None


def disk_state(session: Session) -> DiskState:
    free = free_bytes()
    can_reach_files = are_files_there(session)
    watch = session.get(StorageWatch, SINGLE_ROW)

    return DiskState(
        free_bytes=free,
        is_low=free is not None and free < LOW_SPACE_BYTES,
        has_room_for_previews=has_space(SpaceFor.PREVIEWS),
        has_room_for_files=has_space(SpaceFor.FILES),
        can_save=_can_save(session),
        can_reach_files=can_reach_files,
        files_lost_at=watch.files_lost_at if watch and not can_reach_files else None,
    )


def _can_save(session: Session) -> bool:
    """Tries only after a sign of trouble, and takes back what it wrote."""
    if not database_disk_is_full.is_set() and has_space(SpaceFor.FILES):
        return True

    attempt = session.begin_nested()

    try:
        # About 1 MB, so that a few free bytes in an old page don't count as room.
        session.execute(text("CREATE TEMPORARY TABLE storage_room_try (filler text)"))
        session.execute(
            text(
                "INSERT INTO storage_room_try "
                "SELECT repeat(md5(number::text), 30) FROM generate_series(1, 1000) number"
            )
        )
    except DBAPIError as error:
        attempt.rollback()

        if not is_database_disk_full(error):
            raise

        database_disk_is_full.set()

        return False

    attempt.rollback()
    database_disk_is_full.clear()

    return True
