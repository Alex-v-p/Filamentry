"""The owner's answer to the question about one share inside the watched folder."""

from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.imports import history, history_text, watched, watched_preview
from filamentry.imports.models import WatchedSubfolder
from filamentry.imports.watched_alerts import keep_alert
from filamentry.imports.watched_subfolders import SubfolderState


class SubfolderAnswer(StrEnum):
    USE_FOLDER = "use_folder"  # "Yes, use this folder"
    EMPTY = "empty"  # "It really is empty"
    GONE = "gone"  # "Yes, it's gone"


_ANSWERS_TO = {
    SubfolderState.OTHER_DISK: SubfolderAnswer.USE_FOLDER,
    SubfolderState.EMPTY: SubfolderAnswer.EMPTY,
    SubfolderState.GONE: SubfolderAnswer.GONE,
}


def answer_subfolder_question(
    session: Session, actor: Actor, question_id: UUID, answer: SubfolderAnswer
) -> None:
    """Answers one question, and no other. No file is touched here.

    The check that follows treats files that aren't there like any others.
    """
    watched.lock_folder(session)
    record = session.scalar(
        select(WatchedSubfolder).where(WatchedSubfolder.question_id == question_id)
    )

    if record is None or _ANSWERS_TO.get(SubfolderState(record.state)) != answer:
        raise ConflictError(
            "The folder has changed since you were asked. Look at it again first.",
            code="disk_question_closed",
        )

    is_other_disk = record.disk != record.other_disk

    if answer is SubfolderAnswer.GONE:
        _confirm_gone(session, record)
    else:
        record.is_empty_confirmed = answer is SubfolderAnswer.EMPTY
        record.disk = record.other_disk

    record.state = SubfolderState.CHECKING
    record.other_disk = None
    record.question_id = None
    keep_alert(session, record, watched.folder_name(), None, utc_now())
    watched_preview.request_scan(session)
    _record_answer(session, actor, record.path.rstrip("/"), answer, is_other_disk)


def _confirm_gone(session: Session, record: WatchedSubfolder) -> None:
    """Also the shares that were inside it: they went with it."""
    inside = WatchedSubfolder.path.startswith(record.path, autoescape=True)

    for one in session.scalars(select(WatchedSubfolder).where(inside)):
        one.is_gone_confirmed = True


def _record_answer(
    session: Session, actor: Actor, subfolder: str, answer: SubfolderAnswer, is_other_disk: bool
) -> None:
    folder_name = watched.folder_name()

    if answer is SubfolderAnswer.GONE:
        action = "folder.part_gone"
        words = history_text.subfolder_gone(folder_name, subfolder)
    elif is_other_disk:
        action = "folder.trusted"
        words = history_text.folder_confirmed(folder_name, subfolder)
    else:
        action = "folder.part_empty"
        words = history_text.subfolder_emptied(folder_name, subfolder)

    history.log(
        session,
        actor,
        action,
        words.sentence,
        words.detail,
        target_type="watched_folder",
    )
