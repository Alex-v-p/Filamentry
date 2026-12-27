"""What the pages about watched folders show."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import ColumnElement, Function, func, or_, select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.pagination import Page
from filamentry.imports import watched_missing
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.folders import left_out, look_store
from filamentry.imports.folders.adding_look import model_of_copy
from filamentry.imports.folders.facts import LookFacts
from filamentry.imports.folders.models import Folder
from filamentry.imports.folders.schemas import (
    CheckInterval,
    FirstLookAnswerOut,
    FirstLookState,
    FolderFileOut,
    FolderFilePlaceOut,
    FolderOut,
    FolderQuestionOut,
    FolderState,
    LeftOutOut,
    LeftOutReason,
    MissingFolderFileOut,
)
from filamentry.imports.models import ImportRecord, WatchedFile, WatchedSubfolder
from filamentry.imports.receiving import BEING_READ, WAITING
from filamentry.imports.watched_disk import FolderState as CheckState
from filamentry.imports.watched_scope import is_in, place_inside
from filamentry.imports.watched_states import FileState
from filamentry.imports.watched_subfolders import LOST_STATES, SubfolderState, shares_of

# After this a check is over, whatever the row says: its worker was killed.
_LONGEST_CHECK = timedelta(hours=1)

_LOST = {
    CheckState.UNAVAILABLE: FolderState.OFFLINE,
    CheckState.EMPTY: FolderState.EMPTY,
    CheckState.OTHER_DISK: FolderState.OTHER_DISK,
}


def all_folders(session: Session) -> list[FolderOut]:
    """Those out of reach first, then by name."""
    lost = {
        FolderState.OFFLINE,
        FolderState.EMPTY,
        FolderState.OTHER_DISK,
        FolderState.PART_OFFLINE,
        FolderState.PART_OTHER_DISK,
    }
    folders = [one_folder(session, folder) for folder in session.scalars(select(Folder))]

    return sorted(folders, key=lambda one: (one.state not in lost, one.name.casefold(), one.path))


def one_folder(session: Session, folder: Folder) -> FolderOut:
    look = look_store.load(session, folder.id)
    look_state = FirstLookState(look.state) if look else None
    shares = _waiting_shares(session, folder)
    is_checking = is_being_checked(folder, utc_now())
    facts = look_store.facts_in(look) if look else LookFacts()

    return FolderOut(
        id=folder.id,
        version=folder.version,
        path=folder.path,
        name=folder.name,
        interval=CheckInterval(folder.interval),
        collection=folder.collection,
        state=_state(folder, look_state, shares, is_checking=is_checking),
        is_paused=folder.is_paused,
        is_demo=folder.is_demo,
        questions=_questions(folder, shares),
        first_look=look_state,
        models=_count(session, folder, func.count(WatchedFile.model_id.distinct())),
        new_files=session.scalar(
            select(func.count()).select_from(ImportRecord).where(*_is_new(folder.id))
        )
        or 0,
        missing_files=_count(session, folder, func.count(WatchedFile.missing_since)),
        left_out_files=left_out.count(session, folder.id),
        other_files=folder.other_files,
        skipped_links=folder.skipped_links,
        unreadable=facts.unreadable,
        unreadable_count=facts.unreadable_count,
        last_good_check_at=folder.last_good_check_at,
        next_check_at=folder.next_check_at,
        files_checked=folder.files_checked if is_checking else None,
        files_to_check=folder.files_to_check if is_checking else None,
    )


def _count(session: Session, folder: Folder, what: Function[int]) -> int:
    return session.scalar(select(what).select_from(WatchedFile).where(is_in(folder.id))) or 0


def is_being_checked(folder: Folder, now: datetime) -> bool:
    began_at = folder.check_started_at

    return began_at is not None and now - began_at < _LONGEST_CHECK


def _waiting_shares(session: Session, folder: Folder) -> list[WatchedSubfolder]:
    """Only the outer one of shares inside each other. None while the whole folder is lost."""
    if CheckState(folder.state) in _LOST:
        return []

    shown: list[WatchedSubfolder] = []

    for share in session.scalars(
        select(WatchedSubfolder)
        .where(shares_of(folder.id), WatchedSubfolder.state.in_(LOST_STATES))
        .order_by(WatchedSubfolder.path)
    ):
        if not share.path.startswith(tuple(one.path for one in shown)):
            shown.append(share)

    return shown


def _state(
    folder: Folder,
    look_state: FirstLookState | None,
    shares: Sequence[WatchedSubfolder],
    *,
    is_checking: bool,
) -> FolderState:
    if is_checking:
        return FolderState.CHECKING

    if (lost := _LOST.get(CheckState(folder.state))) is not None:
        return lost

    if look_state in (FirstLookState.READING, FirstLookState.WAITING):
        return FolderState.FIRST_LOOK

    if folder.is_paused:
        return FolderState.PAUSED

    if any(share.state == SubfolderState.OTHER_DISK for share in shares):
        return FolderState.PART_OTHER_DISK

    return FolderState.PART_OFFLINE if shares else FolderState.AVAILABLE


def _questions(folder: Folder, shares: Sequence[WatchedSubfolder]) -> list[FolderQuestionOut]:
    kinds = {CheckState.OTHER_DISK: "other_disk", CheckState.EMPTY: "empty"}
    about_folder = kinds.get(CheckState(folder.state))

    if folder.disk_question_id is not None and about_folder is not None:
        return [
            FolderQuestionOut.model_validate(
                {
                    "id": folder.disk_question_id,
                    "kind": about_folder,
                    "subfolder": None,
                    "last_good_check_at": folder.last_good_check_at,
                }
            )
        ]

    # One that can't be read asks nothing, and has only "Try again".
    return [
        FolderQuestionOut.model_validate(
            {
                "id": share.question_id or share.id,
                "kind": share.state,
                "subfolder": place_inside(folder, share.path),
                "last_good_check_at": folder.last_good_check_at,
            }
        )
        for share in shares
    ]


# --- Files ----------------------------------------------------------------------------------------


def _is_new(folder_id: UUID) -> tuple[ColumnElement[bool], ...]:
    return (
        ImportRecord.folder_id == folder_id,
        ImportRecord.goes_with_id.is_(None),
        ImportRecord.gone_at.is_(None),
        or_(
            ImportRecord.status.in_([*BEING_READ, *WAITING]),
            ImportRecord.status == ImportStatus.DUPLICATE,
        ),
    )


def new_files(session: Session, folder_id: UUID, limit: int, offset: int) -> Page[FolderFileOut]:
    """Imports that wait, newest first."""
    of_folder = select(ImportRecord).where(*_is_new(folder_id))
    total = session.scalar(select(func.count()).select_from(of_folder.subquery()))
    records = session.scalars(
        of_folder.order_by(ImportRecord.id.desc()).limit(limit).offset(offset)
    ).all()
    answers = _first_look_answers(session, folder_id)

    return Page(
        items=[
            FolderFileOut(
                id=record.id,
                path=record.watched_path or record.file_name,
                file_name=record.file_name,
                model_id=record.model_id,
                import_id=record.id,
                seen_at=record.created_at,
                first_look=answers.get(record.id),
            )
            for record in records
        ],
        total=total or 0,
        limit=limit,
        offset=offset,
    )


def _first_look_answers(session: Session, folder_id: UUID) -> dict[UUID, FirstLookAnswerOut]:
    """By import, so that what the owner answered isn't asked as if he never did."""
    look = look_store.load(session, folder_id)
    plan = look_store.choices_in(look).plan if look else None

    if plan is None:
        return {}

    return {
        file.import_id: FirstLookAnswerOut(
            group=group.group_name,
            role=file.role,
            part_name=file.part_name,
            revision_number=file.revision_number,
        )
        for group in (*plan.waiting, *plan.taken_over)
        for file in group.files
        if file.import_id is not None and file.is_chosen
    }


def known_files(session: Session, folder_id: UUID, limit: int, offset: int) -> Page[FolderFileOut]:
    """Files that are in the folder and in the library, newest first."""
    of_folder = select(WatchedFile).where(
        is_in(folder_id),
        ~WatchedFile.is_displaced,
        ~WatchedFile.is_gone,
        or_(WatchedFile.state == FileState.DUPLICATE, WatchedFile.model_file_id.is_not(None)),
    )
    total = session.scalar(select(func.count()).select_from(of_folder.subquery()))
    rows = session.scalars(
        of_folder.order_by(WatchedFile.unchanged_since.desc(), WatchedFile.path)
        .limit(limit)
        .offset(offset)
    ).all()

    return Page(
        items=[
            FolderFileOut(
                id=row.id,
                path=row.path,
                file_name=_name(row.path),
                model_id=model_of_copy(session, row),
                import_id=None,
                seen_at=row.unchanged_since,
            )
            for row in rows
        ],
        total=total or 0,
        limit=limit,
        offset=offset,
    )


def left_out_files(session: Session, folder_id: UUID, limit: int, offset: int) -> Page[LeftOutOut]:
    return Page(
        items=[
            LeftOutOut(
                id=one.id,
                path=one.path,
                file_name=_name(one.path),
                reason=LeftOutReason(one.reason),
                is_gone=one.is_gone,
                left_out_at=one.created_at,
            )
            for one in left_out.newest(session, folder_id, limit=limit, offset=offset)
        ],
        total=left_out.count(session, folder_id),
        limit=limit,
        offset=offset,
    )


def missing_files(
    session: Session, folder_id: UUID, limit: int, offset: int
) -> Page[MissingFolderFileOut]:
    rows, total = watched_missing.missing_files(session, folder_id, limit=limit, offset=offset)
    places = watched_missing.new_places(session, rows, folder_id)

    return Page(
        items=[
            MissingFolderFileOut(
                id=row.id,
                path=row.path,
                file_name=_name(row.path),
                model_id=row.model_id,
                missing_since=row.missing_since,
                places=[place.path for place in places[row.id]],
            )
            for row in rows
            if row.missing_since is not None
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


def places_for(session: Session, folder: Folder, file_id: UUID) -> list[FolderFilePlaceOut]:
    missing = watched_missing.missing_file(session, file_id, folder.id)
    same = {one.id for one in watched_missing.new_places(session, [missing], folder.id)[missing.id]}

    return [
        FolderFilePlaceOut(
            path=place.path, file_name=_name(place.path), has_same_content=place.id in same
        )
        for place in watched_missing.places_of_kind(session, folder, missing)
    ]


def _name(path: str) -> str:
    return PurePosixPath(path).name
