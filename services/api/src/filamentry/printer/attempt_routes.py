"""Routes for attempts: the records of prints, never the printer."""

from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse

from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import InvalidInputError, NotFoundError
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.library import service as library
from filamentry.printer import attempts, completion, estimates, matching, merging, views
from filamentry.printer.contracts import AttemptState
from filamentry.printer.schemas import (
    AcceptEstimatesResult,
    AttemptReference,
    AttemptView,
    ConfirmRequest,
    ContentsRequest,
    LogAttemptRequest,
    MatchCandidateView,
    MatchRequest,
    MergeRequest,
    SkippedAttempt,
    VersionRequest,
)
from filamentry.spools.contracts import UsageLine

router = APIRouter()

_HASH_CHUNK_BYTES = 1024 * 1024

_LOGGED_STATES = {
    None: AttemptState.SUCCEEDED,
    "started": AttemptState.RUNNING,
    "finished": AttemptState.SUCCEEDED,
    "failed": AttemptState.FAILED,
}


def _view(session: SessionDep, attempt_id: UUID) -> AttemptView:
    session.flush()

    return views.attempt_views(session, [attempts.get_attempt(session, attempt_id)])[0]


@router.get("/attempts", response_model=Page[AttemptView])
def list_attempts(
    session: SessionDep,
    state: AttemptState | None = None,
    printer_id: UUID | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[AttemptView]:
    query = attempts.listing(state=state, printer_id=printer_id)
    rows, total = attempts.page(session, query, limit=limit, offset=offset)

    return Page(items=views.attempt_views(session, rows), total=total, limit=limit, offset=offset)


@router.get("/attempts/to-confirm", response_model=Page[AttemptView])
def list_attempts_to_confirm(
    session: SessionDep, limit: Limit = 50, offset: Offset = 0
) -> Page[AttemptView]:
    rows, total = attempts.page(session, completion.to_confirm(), limit=limit, offset=offset)

    return Page(items=views.attempt_views(session, rows), total=total, limit=limit, offset=offset)


@router.post("/attempts/accept-estimates", response_model=AcceptEstimatesResult)
def accept_estimates(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> AcceptEstimatesResult:
    def operation() -> AcceptEstimatesResult:
        accepted, skipped = estimates.accept_estimates(session, actor, key)

        return AcceptEstimatesResult(
            accepted=accepted,
            skipped=[
                SkippedAttempt(attempt_id=attempt_id, reason=reason)
                for attempt_id, reason in skipped
            ],
        )

    return run_once(
        session,
        scope="printer.accept_estimates",
        key=key,
        request={},
        result_type=AcceptEstimatesResult,
        operation=operation,
    )


@router.post("/attempts", response_model=AttemptView, status_code=201)
def log_attempt(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey, request: LogAttemptRequest
) -> AttemptView:
    def operation() -> AttemptReference:
        new = attempts.NewAttempt(
            state=_LOGGED_STATES[request.status],
            **request.model_dump(
                exclude={
                    "status",
                    "result",
                    "lines",
                    "contents",
                    "photo",
                    "revision_id",
                    "copies",
                }
            ),
        )

        return AttemptReference(id=attempts.log(session, actor, new).id)

    reference = run_once(
        session,
        scope="printer.log_attempt",
        key=key,
        request=request,
        result_type=AttemptReference,
        operation=operation,
    )

    return _view(session, reference.id)


@router.get("/attempts/{attempt_id}", response_model=AttemptView)
def get_attempt(session: SessionDep, attempt_id: UUID) -> AttemptView:
    return _view(session, attempt_id)


@router.get("/attempts/{attempt_id}/candidates", response_model=list[MatchCandidateView])
def list_match_candidates(session: SessionDep, attempt_id: UUID) -> list[MatchCandidateView]:
    attempt = attempts.get_attempt(session, attempt_id)
    found = matching.candidates(session, attempt)
    names = views.plate_names(session, [candidate.plate_id for candidate in found])

    return [
        MatchCandidateView(
            plate_id=candidate.plate_id,
            plate_name=names.get(candidate.plate_id),
            score=candidate.score,
            exact=candidate.exact,
            reasons=list(candidate.reasons),
        )
        for candidate in found
    ]


@router.put("/attempts/{attempt_id}/match", response_model=AttemptView)
def match_attempt(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: MatchRequest,
) -> AttemptView:
    if (request.plate_id is None) != request.not_in_library:
        raise InvalidInputError("Choose a plate, or say that it is not in the library.")

    def match() -> None:
        matching.apply_match(
            session,
            actor,
            attempts.for_edit(session, attempt_id, request.version),
            plate_id=request.plate_id,
            method=matching.NOT_IN_LIBRARY if request.not_in_library else matching.BY_OWNER,
            planned_run_id=request.planned_run_id,
        )

    change_once(
        session,
        scope=f"printer.match:{attempt_id}",
        key=key,
        request=request,
        operation=match,
    )

    return _view(session, attempt_id)


@router.post("/attempts/{attempt_id}/match/undo", response_model=AttemptView)
def undo_match(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: VersionRequest,
) -> AttemptView:
    def undo() -> None:
        attempt = attempts.for_edit(session, attempt_id, request.version)
        matching.undo_match(session, actor, attempt)

    change_once(
        session,
        scope=f"printer.undo_match:{attempt_id}",
        key=key,
        request=request,
        operation=undo,
    )

    return _view(session, attempt_id)


@router.put("/attempts/{attempt_id}/contents", response_model=AttemptView)
def edit_attempt_contents(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: ContentsRequest,
) -> AttemptView:
    def edit() -> None:
        copies = {item.revision_id: item.copies for item in request.contents}

        if len(copies) != len(request.contents):
            raise InvalidInputError("The same part is listed twice.", code="duplicate_part")

        attempts.edit_contents(
            session,
            actor,
            attempt_id,
            request.version,
            copies,
            is_everything=request.is_everything,
        )

    change_once(
        session,
        scope=f"printer.contents:{attempt_id}",
        key=key,
        request=request,
        operation=edit,
    )

    return _view(session, attempt_id)


@router.post("/attempts/{attempt_id}/confirm", response_model=AttemptView)
def confirm_attempt(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: ConfirmRequest,
) -> AttemptView:
    def operation() -> AttemptReference:
        attempt = attempts.for_edit(session, attempt_id, request.version)
        form = completion.Confirmation(
            outcome=None if request.outcome is None else AttemptState(request.outcome),
            lines=None
            if request.lines is None
            else tuple(UsageLine(**line.model_dump()) for line in request.lines),
            contents=tuple(
                completion.ContentResult(**item.model_dump()) for item in request.contents
            ),
            notes=request.notes,
            elapsed_s=request.elapsed_s,
            corrects=request.corrects,
        )
        completion.confirm(session, actor, attempt, form, key)

        return AttemptReference(id=attempt.id)

    run_once(
        session,
        scope=f"printer.confirm:{attempt_id}",
        key=key,
        request=request,
        result_type=AttemptReference,
        operation=operation,
    )

    return _view(session, attempt_id)


@router.post("/attempts/{attempt_id}/merge", response_model=AttemptView)
def merge_attempts(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: MergeRequest,
) -> AttemptView:
    def merge() -> AttemptReference:
        survivor = merging.merge(
            session, actor, attempt_id, request.other_attempt_id, request.version
        )

        return AttemptReference(id=survivor.id)

    reference = run_once(
        session,
        scope=f"printer.merge:{attempt_id}",
        key=key,
        request=request,
        result_type=AttemptReference,
        operation=merge,
    )

    return _view(session, reference.id)


# Under "uploads" so the proxy accepts a large body.
@router.put("/uploads/attempts/{attempt_id}/photo", response_model=AttemptView)
def add_attempt_photo(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    version: Annotated[int, Form()],
    photo: Annotated[UploadFile, File()],
) -> AttemptView:
    content_hash = sha256()

    while chunk := photo.file.read(_HASH_CHUNK_BYTES):
        content_hash.update(chunk)

    photo.file.seek(0)

    change_once(
        session,
        scope=f"printer.photo:{attempt_id}",
        key=key,
        request={"version": version, "sha256": content_hash.hexdigest()},
        operation=lambda: attempts.attach_photo(session, actor, attempt_id, version, photo.file),
    )

    return _view(session, attempt_id)


@router.get("/attempts/{attempt_id}/photo", response_class=FileResponse)
def get_attempt_photo(session: SessionDep, attempt_id: UUID) -> FileResponse:
    attempt = attempts.get_attempt(session, attempt_id)

    if attempt.photo_file_id is None:
        raise NotFoundError("This print has no photo.")

    return FileResponse(
        library.stored_file_path(session, attempt.photo_file_id),
        media_type=attempt.photo_media_type,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-cache"},
    )
