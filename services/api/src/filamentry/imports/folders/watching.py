"""Starting, changing and stopping to watch a folder. Nothing here opens a file of the owner."""

from collections.abc import Sequence
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import ColumnElement, delete, func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.settings import get_settings
from filamentry.imports import history
from filamentry.imports.filled_in import DEFAULT_COLLECTION
from filamentry.imports.folder_reading import folder_inside
from filamentry.imports.folders import history_words, look_store, reading
from filamentry.imports.folders.facts import LookChoices, LookFacts
from filamentry.imports.folders.intervals import next_check
from filamentry.imports.folders.models import FirstLook, Folder, LeftOutFile
from filamentry.imports.folders.schemas import (
    ChangeFolderIn,
    FirstLookState,
    NewFolderIn,
)
from filamentry.imports.history_text import Words
from filamentry.imports.models import (
    ImportRecord,
    TurnedDownFile,
    WatchedFile,
    WatchedSubfolder,
)
from filamentry.imports.watched_alerts import keep_alert
from filamentry.imports.watched_disk import FolderState
from filamentry.imports.watched_scope import FolderGone, is_in, lock_chosen
from filamentry.imports.watched_states import CURRENT_CONTENT, FileState
from filamentry.imports.watched_subfolders import shares_of
from filamentry.library import service as library


def lock_folder(session: Session, folder_id: UUID) -> Folder:
    """For a request: a folder that isn't watched any more is not found."""
    try:
        return lock_chosen(session, folder_id)
    except FolderGone:
        raise NotFoundError("This folder isn't watched any more.") from None


def _log(session: Session, actor: Actor, action: str, words: Words) -> None:
    history.log(session, actor, action, words.sentence, words.detail, target_type="watched_folder")


# --- Starting -------------------------------------------------------------------------------------


def watch(session: Session, actor: Actor, new: NewFolderIn) -> UUID:
    # Two folders that hold each other must not be added at the same moment.
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended("imports:folders", 0))))
    path = PurePosixPath(new.path)
    place = str(path)

    if path.is_absolute() or ".." in path.parts or place == ".":
        raise NotFoundError("Choose a folder inside the location.", code="folder_not_found")

    if folder_inside(get_settings().watched_dir, place) is None:
        raise NotFoundError("This folder isn't there any more.", code="folder_not_found")

    inner = _check_others(session, place)
    folder = Folder(
        path=place,
        name=path.name,
        interval=new.interval,
        collection=DEFAULT_COLLECTION,
        skips=[],
        state=FolderState.NOT_SCANNED,
        skipped_links=[],
    )
    session.add(folder)
    session.flush()
    choices = LookChoices()

    if new.inner_folders == "keep_both":
        folder.skips = [one.path for one in inner]
    else:
        _take_over(session, folder, inner)

        if len(inner) == 1:
            choices.collection = folder.collection = inner[0].collection

    _take_over_files(session, None, folder)
    look = FirstLook(folder_id=folder.id, state=FirstLookState.READING, groups={}, choices={})
    look_store.save_facts(look, LookFacts())
    look_store.save_choices(look, choices)
    session.add(look)
    reading.queue_reading(session, folder.id)
    _log(session, actor, "folder.added", history_words.added(folder.name))

    return folder.id


def _check_others(session: Session, place: str) -> list[Folder]:
    """The watched folders inside this one, locked. Refuses a place that is watched already."""
    inner = []

    for other in session.scalars(select(Folder).order_by(Folder.id).with_for_update()):
        if other.path == place:
            raise ConflictError("This folder is watched already.", code="already_watched")

        is_apart = any(f"{place}/".startswith(f"{skipped}/") for skipped in other.skips)

        if place.startswith(f"{other.path}/") and not is_apart:
            raise ConflictError(
                "This folder is inside one that is watched already.",
                code="inside_watched_folder",
                context={"folder_id": str(other.id)},
            )

        if other.path.startswith(f"{place}/"):
            inner.append(other)

    return inner


def _take_over(session: Session, outer: Folder, inner: Sequence[Folder]) -> None:
    """ "Replace": what is known of the inner folders goes to the outer one."""
    for folder in inner:
        look = look_store.load(session, folder.id, lock=True)

        if look is not None and look.state == FirstLookState.ADDING:
            raise _is_adding()

        _forget_first_look(session, folder, look)
        _end_alerts(session, folder)
        outer.skips = [*outer.skips, *folder.skips]
        _take_over_files(session, folder.id, outer)
        _take_over_left_out(session, folder.id, outer.id)

        for table in (ImportRecord, TurnedDownFile):
            session.execute(
                update(table)
                .where(table.folder_id == folder.id)
                .values(folder_id=outer.id)
                .execution_options(synchronize_session=False)
            )

        session.execute(
            delete(WatchedSubfolder)
            .where(shares_of(folder.id))
            .execution_options(synchronize_session=False)
        )
        session.flush()
        session.execute(delete(Folder).where(Folder.id == folder.id))


def _take_over_files(session: Session, folder_id: UUID | None, outer: Folder) -> None:
    """Paths are relative to the location, so a file only changes folder. What was only seen is
    left to the first look. ``folder_id`` None: what was found while the whole location was
    watched as one folder."""
    session.flush()
    is_inside = WatchedFile.path.startswith(f"{outer.path}/", autoescape=True)
    is_apart = _is_under(outer.skips)
    of_folder = (is_in(folder_id), is_inside, ~is_apart)
    is_settled = or_(
        WatchedFile.model_file_id.is_not(None),
        WatchedFile.is_displaced,
        WatchedFile.state.in_([*CURRENT_CONTENT, FileState.LEFT_OUT, FileState.SKIPPED]),
    )
    session.execute(
        delete(WatchedFile)
        .where(*of_folder, ~is_settled)
        .execution_options(synchronize_session=False)
    )
    session.execute(
        update(WatchedFile)
        .where(*of_folder)
        .values(folder_id=outer.id)
        .execution_options(synchronize_session=False)
    )

    if folder_id is None:
        session.execute(
            update(ImportRecord)
            .where(
                ImportRecord.source == "watched",
                ImportRecord.folder_id.is_(None),
                ImportRecord.watched_path.startswith(f"{outer.path}/", autoescape=True),
            )
            .values(folder_id=outer.id)
            .execution_options(synchronize_session=False)
        )

    session.expire_all()


def _is_under(places: Sequence[str]) -> ColumnElement[bool]:
    return or_(
        False, *(WatchedFile.path.startswith(f"{place}/", autoescape=True) for place in places)
    )


def _take_over_left_out(session: Session, folder_id: UUID, outer_id: UUID) -> None:
    known = select(LeftOutFile.sha256).where(
        LeftOutFile.folder_id == outer_id, LeftOutFile.sha256.is_not(None)
    )
    session.execute(
        delete(LeftOutFile)
        .where(LeftOutFile.folder_id == folder_id, LeftOutFile.sha256.in_(known))
        .execution_options(synchronize_session=False)
    )
    session.execute(
        update(LeftOutFile)
        .where(LeftOutFile.folder_id == folder_id)
        .values(folder_id=outer_id)
        .execution_options(synchronize_session=False)
    )


# --- Changing -------------------------------------------------------------------------------------


def change(session: Session, actor: Actor, folder_id: UUID, changes: ChangeFolderIn) -> None:
    folder = lock_folder(session, folder_id)
    folder.take_change(changes.version)
    sent = changes.model_fields_set
    look = look_store.load(session, folder_id)
    is_checked = look is None or look.state == FirstLookState.DONE

    if changes.name is not None:
        folder.name = changes.name

    if "collection" in sent:
        folder.collection = changes.collection

    if changes.interval is not None:
        folder.interval = changes.interval

        if is_checked and not folder.is_paused:
            folder.next_check_at = next_check(changes.interval, utc_now())

    is_other_pause = changes.is_paused is not None and changes.is_paused != folder.is_paused

    if changes.is_paused is not None and is_other_pause:
        folder.is_paused = changes.is_paused

        if is_checked:
            folder.next_check_at = None if folder.is_paused else utc_now()

        words = history_words.paused if folder.is_paused else history_words.resumed
        _log(session, actor, "folder.paused", words(folder.name))

    if sent & {"name", "collection", "interval"}:
        _log(session, actor, "folder.changed", history_words.changed(folder.name))


# --- Stopping -------------------------------------------------------------------------------------


def unwatch(session: Session, actor: Actor, folder_id: UUID) -> None:
    """Models, their copies and imports that wait stay. What was left out is forgotten."""
    folder = lock_folder(session, folder_id)
    look = look_store.load(session, folder_id, lock=True)

    if look is not None and look.state == FirstLookState.ADDING:
        raise _is_adding()

    name = folder.name
    _forget(session, folder, look)
    _log(session, actor, "folder.removed", history_words.removed(name))


def drop_first_look(session: Session, actor: Actor, folder_id: UUID) -> None:
    folder = lock_folder(session, folder_id)
    look = look_store.load(session, folder_id, lock=True)

    if look is None or look.state != FirstLookState.READING:
        raise ConflictError("The files are read already.", code="look_not_reading")

    name = folder.name
    _forget(session, folder, look)
    _log(session, actor, "folder.removed", history_words.removed(name))


def _is_adding() -> ConflictError:
    return ConflictError(
        "Models from this folder are being added. Try again when that is done.", code="being_added"
    )


def _forget(session: Session, folder: Folder, look: FirstLook | None) -> None:
    _forget_first_look(session, folder, look)
    _end_alerts(session, folder)

    # Nothing looks for these any more, so nothing would ever take the mark away.
    missing = select(WatchedFile.model_file_id).where(
        is_in(folder.id),
        WatchedFile.missing_since.is_not(None),
        WatchedFile.model_file_id.is_not(None),
    )

    for model_file_id in session.scalars(missing).all():
        if model_file_id is not None:
            library.mark_file_missing(session, model_file_id, False, record_event=False)

    session.execute(
        update(ImportRecord)
        .where(ImportRecord.folder_id == folder.id)
        .values(folder_id=None, displaced_file_id=None)
        .execution_options(synchronize_session=False)
    )

    for table in (WatchedFile, WatchedSubfolder, LeftOutFile):
        session.execute(
            delete(table)
            .where(table.folder_id == folder.id)
            .execution_options(synchronize_session=False)
        )

    session.execute(delete(Folder).where(Folder.id == folder.id))
    session.expire_all()


def _forget_first_look(session: Session, folder: Folder, look: FirstLook | None) -> None:
    """With the copies that were made for it."""
    if look is None:
        return

    if look.state in (FirstLookState.READING, FirstLookState.WAITING):
        copies = session.scalars(
            select(WatchedFile).where(
                is_in(folder.id),
                WatchedFile.state.in_([FileState.OBSERVED, FileState.PROPOSED]),
            )
        ).all()
        look_store.release_copies(session, list(copies))

        for row in copies:
            row.stored_file_id = None

    session.delete(look)
    session.flush()


def _end_alerts(session: Session, folder: Folder) -> None:
    now = utc_now()
    keep_alert(session, folder, folder, None, now)

    for share in session.scalars(select(WatchedSubfolder).where(shares_of(folder.id))):
        keep_alert(session, share, folder, None, now)

    session.flush()
