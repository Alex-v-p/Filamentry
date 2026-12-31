"""Which folder a check is about: one that the owner chose, or the whole location.

Every path of a watched file is relative to the location, so no two folders share one and a file
keeps its path when its folder goes to another one. ``folder_id`` None: the whole location, watched
as one folder, from before there could be several. It rests as soon as a folder is chosen.
"""

from datetime import datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.jobs import enqueue
from filamentry.core.settings import get_settings
from filamentry.imports.folder_reading import folder_inside
from filamentry.imports.folders.models import Folder
from filamentry.imports.models import WatchedFile, WatchedFolder

SCAN_JOB = "imports.scan"

type AnyFolder = WatchedFolder | Folder


class FolderGone(Exception):
    """The owner stopped watching the folder while a check of it was under way."""


def location_name() -> str:
    """As the history calls it: never the whole path, which says where it is on the server."""
    return get_settings().watched_dir.name or "watched"


def id_of(folder: AnyFolder) -> UUID | None:
    return folder.id if isinstance(folder, Folder) else None


def name_of(folder: AnyFolder) -> str:
    return folder.name if isinstance(folder, Folder) else location_name()


def prefix_of(folder: AnyFolder) -> str:
    return f"{folder.path}/" if isinstance(folder, Folder) and folder.path != "." else ""


def place_inside(folder: AnyFolder, path: str) -> str:
    """A path as the owner sees it on the page of the folder."""
    return path.removeprefix(prefix_of(folder)).rstrip("/")


def root_of(folder: AnyFolder) -> Path | None:
    """The folder on disk. None: it isn't there."""
    location = get_settings().watched_dir

    return folder_inside(location, folder.path) if isinstance(folder, Folder) else location


def is_in(folder_id: UUID | None) -> ColumnElement[bool]:
    """For a query on ``WatchedFile``."""
    return WatchedFile.folder_id.is_not_distinct_from(folder_id)


def last_good_check_of(folder: AnyFolder) -> datetime | None:
    if isinstance(folder, Folder):
        return folder.last_good_check_at

    return folder.last_successful_scan_at


def lock_location(session: Session) -> WatchedFolder:
    session.execute(
        insert(WatchedFolder).values(id=1, state="not_scanned", skipped=[]).on_conflict_do_nothing()
    )

    return session.get_one(WatchedFolder, 1, with_for_update=True)


def lock_chosen(session: Session, folder_id: UUID) -> Folder:
    """Holding the row keeps a check and an answer of the owner apart."""
    folder = session.get(Folder, folder_id, with_for_update=True, populate_existing=True)

    if folder is None:
        raise FolderGone

    return folder


def lock(session: Session, folder_id: UUID | None) -> AnyFolder:
    return lock_location(session) if folder_id is None else lock_chosen(session, folder_id)


def has_chosen_folders(session: Session) -> bool:
    return session.scalar(select(Folder.id).limit(1)) is not None


def request_check(session: Session, folder_id: UUID | None, now: datetime) -> None:
    """The worker looks as soon as it can. ``folder_id`` None: every folder."""
    folders = update(Folder)

    if folder_id is not None:
        folders = folders.where(Folder.id == folder_id)
    else:
        enqueue(session, SCAN_JOB, {}, dedupe_key=SCAN_JOB)

    session.execute(folders.values(next_check_at=now))
