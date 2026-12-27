"""The owner's answer to the question about a whole folder: another disk, or really empty."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.imports import history, history_text
from filamentry.imports.folders import history_words
from filamentry.imports.folders.models import Folder
from filamentry.imports.watched_alerts import keep_alert
from filamentry.imports.watched_disk import FolderState, ask_about_disk, set_state
from filamentry.imports.watched_scope import AnyFolder, id_of, name_of, request_check


def closed_question() -> ConflictError:
    return ConflictError(
        "The folder has changed since you were asked. Look at it again first.",
        code="disk_question_closed",
    )


def answer_disk_question(
    session: Session, actor: Actor, folder: AnyFolder, question_id: UUID, *, is_empty: bool = False
) -> None:
    """Yes to one question, and to no other. Call with the folder locked.

    A check can find yet another disk, or the known one, while the page still shows the question.
    Exactly the asked disk is confirmed: when yet another one is there at the next check,
    Filamentry asks again. No file is touched here; the check that follows treats absent files
    like any others.
    """
    asked = FolderState.EMPTY if is_empty else FolderState.OTHER_DISK

    # Only an open question has an ID; it closes when the known disk is back.
    if folder.disk_question_id != question_id or folder.other_identity is None:
        raise closed_question()

    if isinstance(folder, Folder) and folder.state != asked:
        raise closed_question()

    if isinstance(folder, Folder):
        folder.is_empty_confirmed = is_empty

    folder.root_identity = folder.other_identity
    ask_about_disk(folder, None)
    set_state(folder, FolderState.CHECKING, utc_now())
    keep_alert(session, folder, folder, None, utc_now())
    request_check(session, id_of(folder), utc_now())

    name = name_of(folder)
    words = history_words.is_empty(name) if is_empty else history_text.folder_confirmed(name)
    history.log(
        session,
        actor,
        "folder.trusted",
        words.sentence,
        words.detail,
        target_type="watched_folder",
    )
