"""Starting, changing and stopping to watch a folder. Nothing here opens a file of the owner."""

from collections.abc import Sequence
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import ColumnElement, delete, or_, select, update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, Issue, NotFoundError
from filamentry.core.settings import get_settings
from filamentry.imports import history
from filamentry.imports.filled_in import DEFAULT_COLLECTION
from filamentry.imports.folder_reading import folder_inside
from filamentry.imports.folders import history_words, look_store, reading, taking_over
from filamentry.imports.folders.facts import LookChoices, LookFacts
from filamentry.imports.folders.intervals import next_check
from filamentry.imports.folders.models import FirstLook, Folder, LeftOutFile
from filamentry.imports.folders.schemas import (
    ChangeFolderIn,
    FirstLookState,
    NewFolderIn,
)
from filamentry.imports.history_text import Words
from filamentry.imports.models import ImportRecord, WatchedFile, WatchedSubfolder
from filamentry.imports.watched_alerts import keep_alert
from filamentry.imports.watched_disk import FolderState, ask_about_disk, set_state
from filamentry.imports.watched_scope import (
    FolderGone,
    is_in,
    lock_chosen,
    lock_location,
    prefix_of,
)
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
    taking_over.one_change_at_a_time(session)
    path = PurePosixPath(new.path)
    place = str(path)

    if place == "." and not new.include_root:
        detail = "Choose a folder, or choose Entire model folder."
        raise NotFoundError(
            detail,
            code="folder_not_found",
            issues=[Issue(code="folder_path", field="path", message=detail)],
        )

    if path.is_absolute() or ".." in path.parts:
        raise NotFoundError("Choose a folder inside the location.", code="folder_not_found")

    if folder_inside(get_settings().watched_dir, place) is None:
        raise NotFoundError("This folder isn't there any more.", code="folder_not_found")

    inner = _check_others(session, place)
    folder = Folder(
        path=place,
        name="Entire model folder" if place == "." else path.name,
        automatic=new.automatic,
        interval=new.interval,
        collection=DEFAULT_COLLECTION,
        # Also those that it replaces, until "Add" or "Not now": see ``taking_over.py``.
        skips=[one.path for one in inner],
        state=FolderState.NOT_SCANNED,
        skipped_links=[],
    )
    session.add(folder)
    session.flush()
    choices = LookChoices()

    inner_choice = new.inner_folders
    if not new.automatic and "inner_folders" not in new.model_fields_set:
        # Keep the existing default in the explicit first-look workflow.
        inner_choice = "replace"

    if inner_choice == "replace":
        if new.automatic:
            _require_finished_reviews(session, inner)

        choices.replaces = [one.path for one in inner]

        if len(inner) == 1:
            choices.collection = folder.collection = inner[0].collection

    _take_over_location(session, folder)
    state = FirstLookState.DONE if new.automatic else FirstLookState.READING
    look = FirstLook(folder_id=folder.id, state=state, groups={}, choices={})
    look_store.save_facts(look, LookFacts())
    look_store.save_choices(look, choices)
    session.add(look)
    if new.automatic:
        taking_over.take_over(session, folder, choices)
        look_store.save_choices(look, choices)
        folder.next_check_at = utc_now()
        look.finished_at = folder.next_check_at
    else:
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

        if place != "." and place.startswith(prefix_of(other)) and not is_apart:
            raise ConflictError(
                "This folder is inside one that is watched already.",
                code="inside_watched_folder",
                context={"folder_id": str(other.id)},
            )

        if place == "." or other.path.startswith(f"{place}/"):
            inner.append(other)

    return inner


def _require_finished_reviews(session: Session, folders: Sequence[Folder]) -> None:
    for folder in folders:
        look = look_store.load(session, folder.id, lock=True)

        if look is not None and look.state != FirstLookState.DONE:
            detail = f"Finish the review for {folder.name}, or choose Keep both."
            raise ConflictError(
                detail,
                code="inner_review_pending",
                issues=[Issue(code="inner_review_pending", field="inner_folders", message=detail)],
            )


def _take_over_location(session: Session, folder: Folder) -> None:
    """What was found here while the whole location was watched as one folder. That ends now, for
    good. What was only seen is left to the first look."""
    _stop_location(session, folder)
    session.flush()
    prefix = prefix_of(folder)
    is_inside = WatchedFile.path.startswith(prefix, autoescape=True)
    of_folder = (is_in(None), is_inside, ~_is_under(folder.skips))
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
        .values(folder_id=folder.id)
        .execution_options(synchronize_session=False)
    )
    session.execute(
        update(ImportRecord)
        .where(
            ImportRecord.source == "watched",
            ImportRecord.folder_id.is_(None),
            ImportRecord.watched_path.startswith(prefix, autoescape=True),
            ~_is_under(folder.skips, ImportRecord.watched_path.expression),
        )
        .values(folder_id=folder.id)
        .execution_options(synchronize_session=False)
    )
    session.expire_all()


def _stop_location(session: Session, folder: Folder) -> None:
    """Its shares inside this folder go along: they can be out of reach at this moment."""
    location = lock_location(session)
    now = utc_now()

    if folder.path == ".":
        folder.root_identity = location.root_identity

    ask_about_disk(location, None)
    keep_alert(session, location, location, None, now)
    set_state(location, FolderState.RESTS, now)

    for share in session.scalars(select(WatchedSubfolder).where(shares_of(None))).all():
        keep_alert(session, share, location, None, now)
        prefix = prefix_of(folder)
        is_inside = share.path.startswith(prefix) and share.path != prefix

        if is_inside and not share.path.startswith(tuple(f"{one}/" for one in folder.skips)):
            share.folder_id = folder.id
        else:
            session.delete(share)


def _is_under(
    places: Sequence[str],
    path: ColumnElement[str] | ColumnElement[str | None] = WatchedFile.path.expression,
) -> ColumnElement[bool]:
    return or_(False, *(path.startswith(f"{place}/", autoescape=True) for place in places))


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
        raise taking_over.being_added()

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
        look_store.take_back_copies(session, list(copies))

    session.delete(look)
    session.flush()


def _end_alerts(session: Session, folder: Folder) -> None:
    now = utc_now()
    keep_alert(session, folder, folder, None, now)

    for share in session.scalars(select(WatchedSubfolder).where(shares_of(folder.id))):
        keep_alert(session, share, folder, None, now)

    session.flush()
