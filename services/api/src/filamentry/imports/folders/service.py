"""What the routes, the worker and other modules ask of the watched folders.

The signatures are the contract with the web app. A check itself is in ``imports/watched*.py``.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.pagination import Page
from filamentry.imports import watched_missing, watched_subfolder_answers
from filamentry.imports.folders import (
    checking,
    left_out,
    look_store,
    shown,
    taking_over,
    tree,
    watching,
)
from filamentry.imports.folders import first_look as looks
from filamentry.imports.folders.models import Folder
from filamentry.imports.folders.schemas import (
    ChangeFolderIn,
    FirstLookAddIn,
    FirstLookChoicesIn,
    FirstLookOut,
    FirstLookState,
    FolderAnswerIn,
    FolderFileOut,
    FolderFilePlaceOut,
    FolderOut,
    FolderTreeOut,
    GroupStanding,
    LeftOutOut,
    MissingFolderFileOut,
    NewFolderIn,
)
from filamentry.imports.models import WatchedFile, WatchedFolder, WatchedSubfolder
from filamentry.imports.watched_disk import FolderState
from filamentry.imports.watched_disk_answer import answer_disk_question, closed_question
from filamentry.imports.watched_scope import place_inside
from filamentry.imports.watched_scope import request_check as ask_for_check
from filamentry.imports.watched_states import FileState
from filamentry.imports.watched_subfolder_answers import SubfolderAnswer
from filamentry.imports.watched_subfolders import LOST_STATES, SubfolderState

_SHARE_ANSWERS = {
    "use_this_disk": SubfolderAnswer.USE_FOLDER,
    "really_empty": SubfolderAnswer.EMPTY,
    "gone_for_good": SubfolderAnswer.GONE,
}


def _folder(session: Session, folder_id: UUID) -> Folder:
    folder = session.get(Folder, folder_id)

    if folder is None:
        raise NotFoundError("This folder isn't watched any more.")

    return folder


# --- The folders ----------------------------------------------------------------------------------


def folder_tree(session: Session, under: str | None) -> FolderTreeOut:
    return tree.folder_tree(under, set(session.scalars(select(Folder.path))))


def list_folders(session: Session) -> list[FolderOut]:
    """Those out of reach first, then by name."""
    return shown.all_folders(session)


def get_folder(session: Session, folder_id: UUID) -> FolderOut:
    session.flush()

    return shown.one_folder(session, _folder(session, folder_id))


def watch(session: Session, actor: Actor, new: NewFolderIn) -> UUID:
    """Starts the first look. Nothing is added before the owner says so."""
    return watching.watch(session, actor, new)


def change(session: Session, actor: Actor, folder_id: UUID, changes: ChangeFolderIn) -> None:
    watching.change(session, actor, folder_id, changes)


def unwatch(session: Session, actor: Actor, folder_id: UUID) -> None:
    """Models and open imports stay; the list of what was left out goes."""
    watching.unwatch(session, actor, folder_id)


# --- Checks ---------------------------------------------------------------------------------------


def request_check(session: Session, folder_id: UUID | None) -> None:
    """None: every folder. Also for a paused one."""
    if folder_id is not None:
        _folder(session, folder_id)
        look = look_store.load(session, folder_id)

        if look is not None and look.state != FirstLookState.DONE:
            raise ConflictError(
                "The first look at this folder comes first.", code="first_look_waits"
            )

    ask_for_check(session, folder_id, utc_now())


def end_check(session: Session, folder_id: UUID) -> None:
    folder = watching.lock_folder(session, folder_id)

    if shown.is_being_checked(folder, utc_now()):
        folder.is_check_ending = True


def answer(session: Session, actor: Actor, folder_id: UUID, given: FolderAnswerIn) -> None:
    """One answer to one question, about the folder itself or about a share in it."""
    folder = watching.lock_folder(session, folder_id)

    if folder.disk_question_id == given.question_id:
        if given.answer == "gone_for_good":
            raise closed_question()

        is_empty = given.answer == "really_empty"
        answer_disk_question(session, actor, folder, given.question_id, is_empty=is_empty)
        return

    watched_subfolder_answers.answer_subfolder_question(
        session, actor, given.question_id, _SHARE_ANSWERS[given.answer], folder_id
    )


def check_due_folders(factory: sessionmaker[Session]) -> None:
    """The loop of the worker."""
    checking.check_due_folders(factory)


# --- Files ----------------------------------------------------------------------------------------


def new_files(session: Session, folder_id: UUID, *, limit: int, offset: int) -> Page[FolderFileOut]:
    return shown.new_files(session, _folder(session, folder_id).id, limit, offset)


def known_files(
    session: Session, folder_id: UUID, *, limit: int, offset: int
) -> Page[FolderFileOut]:
    return shown.known_files(session, _folder(session, folder_id).id, limit, offset)


def left_out_files(
    session: Session, folder_id: UUID, *, limit: int, offset: int
) -> Page[LeftOutOut]:
    return shown.left_out_files(session, _folder(session, folder_id).id, limit, offset)


def bring_back(session: Session, actor: Actor, folder_id: UUID, left_out_id: UUID) -> None:
    watching.lock_folder(session, folder_id)
    left_out.bring_back(session, actor, folder_id, left_out_id)


def missing_files(
    session: Session, folder_id: UUID, *, limit: int, offset: int
) -> Page[MissingFolderFileOut]:
    return shown.missing_files(session, _folder(session, folder_id).id, limit, offset)


def places_for(session: Session, folder_id: UUID, file_id: UUID) -> list[FolderFilePlaceOut]:
    """ "Find it"."""
    return shown.places_for(session, _folder(session, folder_id), file_id)


def set_place(session: Session, actor: Actor, folder_id: UUID, file_id: UUID, path: str) -> None:
    """Where a missing file is now ("Use new place", "Find it")."""
    folder = watching.lock_folder(session, folder_id)
    watched_missing.use_path(session, actor, file_id, path, folder)


def forget_file(session: Session, actor: Actor, folder_id: UUID, file_id: UUID) -> None:
    """ "Forget" only stops looking: the model and its copy of the file stay."""
    watching.lock_folder(session, folder_id)
    watched_missing.forget(session, actor, file_id, folder_id)


# --- The first look -------------------------------------------------------------------------------


def first_look(
    session: Session,
    folder_id: UUID,
    *,
    standing: GroupStanding | None,
    text: str | None,
    limit: int,
    offset: int,
) -> FirstLookOut:
    folder = _folder(session, folder_id)

    return looks.shown(session, folder, standing=standing, text=text, limit=limit, offset=offset)


def choose_in_first_look(session: Session, folder_id: UUID, choices: FirstLookChoicesIn) -> None:
    looks.choose(session, folder_id, choices)


def add_from_first_look(
    session: Session, actor: Actor, folder_id: UUID, choice: FirstLookAddIn
) -> None:
    """The worker adds the models one by one, as the owner."""
    taking_over.one_change_at_a_time(session)
    looks.start_adding(session, watching.lock_folder(session, folder_id), choice)


def drop_first_look(session: Session, actor: Actor, folder_id: UUID) -> None:
    """While files are still read: the folder isn't watched after all."""
    watching.drop_first_look(session, actor, folder_id)


# --- For other modules ----------------------------------------------------------------------------


def offline_folders(session: Session) -> list[tuple[str, datetime | None]]:
    """The name of every folder, or share in one, that can't be reached, and since when."""
    offline: list[tuple[str, datetime | None]] = []

    for folder in session.scalars(select(Folder).order_by(Folder.name)):
        if folder.state in (FolderState.UNAVAILABLE, FolderState.EMPTY):
            offline.append((folder.name, folder.state_since))
            continue

        shares = select(WatchedSubfolder).where(
            WatchedSubfolder.folder_id == folder.id,
            WatchedSubfolder.state.in_(LOST_STATES - {SubfolderState.OTHER_DISK}),
        )
        offline += [
            (place_inside(folder, share.path), share.reason_since)
            for share in session.scalars(shares.order_by(WatchedSubfolder.path))
        ]

    return offline


def offline_since(session: Session, model_ids: Sequence[UUID]) -> Mapping[UUID, datetime]:
    """The models with a file in a folder that is out of reach, and since when.

    The whole location counts as a folder too, for the files from before folders were chosen in it.
    """
    is_lost_location = and_(
        WatchedFile.folder_id.is_(None),
        WatchedFolder.state.in_([FolderState.UNAVAILABLE, FolderState.OTHER_DISK]),
    )
    rows = session.execute(
        select(WatchedFile.model_id, func.coalesce(Folder.state_since, WatchedFolder.state_since))
        .outerjoin(Folder, Folder.id == WatchedFile.folder_id)
        .outerjoin(WatchedFolder, is_lost_location)
        .where(
            or_(
                Folder.state.in_([FolderState.UNAVAILABLE, FolderState.EMPTY]),
                WatchedFolder.id.is_not(None),
            ),
            WatchedFile.model_id.in_(model_ids),
            WatchedFile.model_file_id.is_not(None),
            WatchedFile.state != FileState.FORGOTTEN,
        )
    )
    found: dict[UUID, datetime] = {}

    for model_id, since in rows:
        if model_id is not None and since is not None:
            found[model_id] = min(since, found.get(model_id, since))

    return found
