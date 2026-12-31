"""The owner's answer to the question about one share inside a watched folder."""

from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.imports import history, history_text
from filamentry.imports.models import WatchedSubfolder
from filamentry.imports.watched_alerts import keep_alert
from filamentry.imports.watched_disk_answer import closed_question
from filamentry.imports.watched_scope import (
    AnyFolder,
    id_of,
    lock,
    name_of,
    place_inside,
    request_check,
)
from filamentry.imports.watched_subfolders import SubfolderState, shares_of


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
    session: Session,
    actor: Actor,
    question_id: UUID,
    answer: SubfolderAnswer,
    folder_id: UUID | None = None,
) -> None:
    """Answers one question, and no other. No file is touched here.

    The check that follows treats files that aren't there like any others.
    """
    folder = lock(session, folder_id)
    record = session.scalar(
        select(WatchedSubfolder).where(
            shares_of(folder_id), WatchedSubfolder.question_id == question_id
        )
    )

    if record is None or _ANSWERS_TO.get(SubfolderState(record.state)) != answer:
        raise closed_question()

    is_other_disk = record.disk != record.other_disk

    if answer is SubfolderAnswer.GONE:
        _confirm_gone(session, record)
    else:
        record.is_empty_confirmed = answer is SubfolderAnswer.EMPTY
        record.disk = record.other_disk

    record.state = SubfolderState.CHECKING
    record.other_disk = None
    record.question_id = None
    keep_alert(session, record, folder, None, utc_now())
    request_check(session, id_of(folder), utc_now())
    _record_answer(session, actor, folder, record.path, answer, is_other_disk)


def _confirm_gone(session: Session, record: WatchedSubfolder) -> None:
    """Also the shares that were inside it: they went with it."""
    inside = WatchedSubfolder.path.startswith(record.path, autoescape=True)
    shares = select(WatchedSubfolder).where(shares_of(record.folder_id), inside)

    for one in session.scalars(shares):
        one.is_gone_confirmed = True


def _record_answer(
    session: Session,
    actor: Actor,
    folder: AnyFolder,
    path: str,
    answer: SubfolderAnswer,
    is_other_disk: bool,
) -> None:
    folder_name = name_of(folder)
    subfolder = place_inside(folder, path)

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
