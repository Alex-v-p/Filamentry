"""HTTP routes of the watched folder."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.imports import (
    views,
    watched_missing,
    watched_preview,
    watched_subfolder_answers,
)
from filamentry.imports.schemas import (
    AcceptPreviewIn,
    AcceptPreviewOut,
    GroupModel,
    MissingFileOut,
    NewPlaceIn,
    PreviewOut,
    SubfolderAnswerIn,
    TrustFolderIn,
    WatchedOut,
    WatchedPlaceOut,
)
from filamentry.imports.watched_states import file_name_of

router = APIRouter()


@router.get("/watched")
def get_watched_folder(session: SessionDep) -> WatchedOut:
    return views.watched_status(session)


@router.post("/watched/scan", status_code=202)
def scan_watched_folder(session: SessionDep, key: IdempotencyKey) -> WatchedOut:
    change_once(
        session,
        scope="imports.scan",
        key=key,
        request={},
        operation=lambda: watched_preview.request_scan(session),
    )

    return views.watched_status(session)


@router.get("/watched/preview")
def preview_watched_folder(session: SessionDep) -> PreviewOut:
    groups = watched_preview.proposed_groups(session)

    return PreviewOut(groups=[GroupModel.model_validate(group) for group in groups])


@router.post("/watched/preview/accept")
def accept_watched_preview(
    session: SessionDep, key: IdempotencyKey, choice: AcceptPreviewIn
) -> AcceptPreviewOut:
    groups = (
        None
        if choice.groups is None
        else [watched_preview.Group(g.name, tuple(g.paths)) for g in choice.groups]
    )

    return run_once(
        session,
        scope="imports.accept_preview",
        key=key,
        request=choice,
        result_type=AcceptPreviewOut,
        operation=lambda: AcceptPreviewOut(
            accepted_files=watched_preview.accept_preview(session, groups)
        ),
    )


@router.post("/watched/trust-root")
def trust_watched_folder(
    session: SessionDep, key: IdempotencyKey, answer: TrustFolderIn
) -> WatchedOut:
    """Yes to one question about another disk; 409 when that question isn't open any more."""
    change_once(
        session,
        scope="imports.trust_folder",
        key=key,
        request=answer,
        operation=lambda: watched_preview.answer_disk_question(
            session, OWNER, answer.disk_question_id
        ),
    )
    session.flush()

    return views.watched_status(session)


@router.post("/watched/subfolders/answer")
def answer_watched_subfolder(
    session: SessionDep, key: IdempotencyKey, answer: SubfolderAnswerIn
) -> WatchedOut:
    """The answer about one share; 409 when that question isn't open any more."""
    change_once(
        session,
        scope="imports.answer_subfolder",
        key=key,
        request=answer,
        operation=lambda: watched_subfolder_answers.answer_subfolder_question(
            session, OWNER, answer.question_id, answer.answer
        ),
    )
    session.flush()

    return views.watched_status(session)


@router.get("/watched/missing")
def list_missing_watched_files(
    session: SessionDep, limit: Limit = 50, offset: Offset = 0
) -> Page[MissingFileOut]:
    """The files that aren't in their place any more, newest first, with where they can be now."""
    rows, total = watched_missing.missing_files(session, limit=limit, offset=offset)
    places = watched_missing.new_places(session, rows)
    items = [
        MissingFileOut(
            id=row.id,
            path=row.path,
            file_name=file_name_of(row),
            model_id=row.model_id,
            missing_since=row.missing_since,
            places=[WatchedPlaceOut.model_validate(place) for place in places[row.id]],
        )
        for row in rows
        if row.missing_since is not None
    ]

    return Page(items=items, total=total, limit=limit, offset=offset)


@router.post("/watched/missing/{file_id}/use-place", status_code=204)
def use_new_watched_place(
    session: SessionDep, key: IdempotencyKey, file_id: UUID, choice: NewPlaceIn
) -> None:
    change_once(
        session,
        scope=f"imports.use_new_place:{file_id}",
        key=key,
        request=choice,
        operation=lambda: watched_missing.use_place(session, OWNER, file_id, choice.place_id),
    )


@router.post("/watched/missing/{file_id}/forget", status_code=204)
def forget_watched_file(session: SessionDep, key: IdempotencyKey, file_id: UUID) -> None:
    """Only stops looking: the model and its copy of the file stay."""
    change_once(
        session,
        scope=f"imports.forget_file:{file_id}",
        key=key,
        request={},
        operation=lambda: watched_missing.forget(session, OWNER, file_id),
    )
