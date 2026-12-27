"""The regular checks: which folder is due, one check of it, and what it leaves behind."""

import time
from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.imports import watched
from filamentry.imports.folders import first_look, left_out, look_store, reading
from filamentry.imports.folders.facts import LookFacts
from filamentry.imports.folders.intervals import next_check
from filamentry.imports.folders.models import FirstLook, Folder
from filamentry.imports.folders.schemas import CheckInterval, FirstLookState
from filamentry.imports.models import WatchedFile
from filamentry.imports.watched_disk import FolderState
from filamentry.imports.watched_files import ScanSummary
from filamentry.imports.watched_scope import FolderGone, is_in, lock_chosen
from filamentry.imports.watched_states import FileState


def _wait() -> None:
    time.sleep(watched.STABLE_AFTER.total_seconds() + 1)


def check_due_folders(factory: sessionmaker[Session], wait: Callable[[], None] = _wait) -> None:
    """The loop of the worker. ``wait``: until a file that had just come is old enough to read."""
    keep_first_looks_going(factory)
    now = utc_now()

    with unit_of_work(factory) as session:
        watched_ids = session.scalars(
            select(Folder.id)
            .join(FirstLook, FirstLook.folder_id == Folder.id)
            .where(FirstLook.state == FirstLookState.DONE)
        ).all()
        due_ids = session.scalars(
            select(Folder.id)
            .where(Folder.id.in_(watched_ids), Folder.next_check_at <= now)
            .order_by(Folder.next_check_at)
        ).all()

    checked = [folder_id for folder_id in due_ids if check_folder(factory, folder_id).available]

    # What was discarded is remembered soon, not only at the next check.
    for folder_id in set(watched_ids) - set(checked):
        _settle(factory, folder_id, now)

    with unit_of_work(factory) as session:
        fresh = [folder_id for folder_id in checked if _has_fresh_files(session, folder_id)]

    if not fresh:
        return

    wait()

    for folder_id in fresh:
        check_folder(factory, folder_id, is_second_look=True)


def keep_first_looks_going(factory: sessionmaker[Session]) -> None:
    """Starts the job of a first look again when it was lost with its worker."""
    with unit_of_work(factory) as session:
        for look in session.scalars(select(FirstLook)):
            is_reading = look.state == FirstLookState.READING
            is_adding = look.state == FirstLookState.ADDING

            if is_reading and not reading.has_job(session, reading.READ_JOB, look.folder_id):
                reading.queue_reading(session, look.folder_id)
            elif is_adding and not reading.has_job(session, first_look.ADD_JOB, look.folder_id):
                first_look.queue_adding(session, look.folder_id)


def _has_fresh_files(session: Session, folder_id: UUID) -> bool:
    waits = (FileState.OBSERVED, FileState.PROPOSED_CHANGED)
    fresh = exists().where(is_in(folder_id), WatchedFile.state.in_(waits), ~WatchedFile.is_gone)

    return bool(session.scalar(select(fresh)))


def check_folder(
    factory: sessionmaker[Session],
    folder_id: UUID,
    now: datetime | None = None,
    *,
    is_second_look: bool = False,
) -> ScanSummary:
    """One check from begin to end. Nothing when the folder is being checked already."""
    now = now or utc_now()

    try:
        with unit_of_work(factory) as session:
            folder = lock_chosen(session, folder_id)
            folder.check_started_at = now
            folder.files_checked = None
            folder.files_to_check = None
            folder.is_check_ending = False

            if not is_second_look:
                interval = CheckInterval(folder.interval)
                folder.next_check_at = None if folder.is_paused else next_check(interval, now)

            left_out.look_again_at_fitting(session, folder_id)

        try:
            summary = watched.check(
                factory,
                folder_id,
                now,
                between_files=_progress(factory, folder_id),
                counts_absences=not is_second_look,
            )
            _note_unreadable(factory, folder_id, summary)

            return summary
        except watched.CheckEnded:
            return ScanSummary(did_run=False, available=False)
        finally:
            _end(factory, folder_id, now)
    except FolderGone:
        return ScanSummary(did_run=False, available=False)


def _note_unreadable(factory: sessionmaker[Session], folder_id: UUID, summary: ScanSummary) -> None:
    """For the page of the folder. A check that wasn't completed says nothing new."""
    if not (summary.did_run and summary.available):
        return

    with unit_of_work(factory) as session:
        lock_chosen(session, folder_id)
        look = look_store.load(session, folder_id, lock=True)

        if look is not None:
            facts = LookFacts()
            facts.add_unreadable(sorted(summary.without_access))
            look_store.save_facts(look, facts)


def _progress(factory: sessionmaker[Session], folder_id: UUID) -> Callable[[], None]:
    """Called before each file that is copied."""
    is_first = True

    def before_a_file() -> None:
        nonlocal is_first

        with unit_of_work(factory) as session:
            is_ending = session.scalar(
                update(Folder)
                .where(Folder.id == folder_id)
                .values(files_checked=Folder.files_checked + (0 if is_first else 1))
                .returning(Folder.is_check_ending)
            )

        is_first = False

        if is_ending:
            raise watched.CheckEnded

    return before_a_file


def _end(factory: sessionmaker[Session], folder_id: UUID, now: datetime) -> None:
    _settle(factory, folder_id, now)

    with unit_of_work(factory) as session:
        session.execute(
            update(Folder)
            .where(Folder.id == folder_id)
            .values(
                check_started_at=None,
                files_checked=None,
                files_to_check=None,
                is_check_ending=False,
            )
        )


def _settle(factory: sessionmaker[Session], folder_id: UUID, now: datetime) -> None:
    try:
        with unit_of_work(factory) as session:
            folder = lock_chosen(session, folder_id)

            # Out of reach: what was there at the last good check still counts.
            if folder.state == FolderState.AVAILABLE:
                left_out.settle(session, folder_id, now)
    except FolderGone:
        return
