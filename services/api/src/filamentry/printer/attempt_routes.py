"""Routes for attempts: the records of prints, never the printer."""

from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, Response

from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep, unit_of_work
from filamentry.core.errors import InvalidInputError, NotFoundError
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.core.quick_contracts import UndoRef
from filamentry.imports.parsing.reader import photo_preview
from filamentry.library import service as library
from filamentry.printer import (
    attempts,
    estimates,
    form_facts,
    frames,
    merging,
    print_acts,
    print_edits,
    views,
)
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import UndoStep
from filamentry.printer.requests import confirmation_of, new_attempt_of
from filamentry.printer.schemas import (
    AcceptEstimatesRequest,
    AcceptEstimatesResult,
    AttemptReference,
    AttemptView,
    ConfirmRequest,
    ContentsRequest,
    LogAttemptRequest,
    MatchRequest,
    MergeRequest,
    SkippedAttempt,
    VersionRequest,
)

router = APIRouter()

_HASH_CHUNK_BYTES = 1024 * 1024


def view_of(session: SessionDep, attempt_id: UUID, undo_id: UUID | None = None) -> AttemptView:
    session.flush()
    attempt = attempts.get_attempt(session, attempts.present_id(session, attempt_id))
    [view] = views.attempt_views(session, [attempt])

    undo = UndoRef(kind="printer", id=undo_id) if undo_id else None
    step = session.get(UndoStep, undo_id) if undo_id else None
    return view.model_copy(
        update={"undo_id": undo_id, "undo": undo, "event_id": step.event_id if step else None}
    )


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


@router.post("/attempts/accept-estimates", response_model=AcceptEstimatesResult)
def accept_estimates(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey, request: AcceptEstimatesRequest
) -> AcceptEstimatesResult:
    def operation() -> AcceptEstimatesResult:
        wishes = [estimates.Wish(one.attempt_id, one.version, one.basis) for one in request.prints]
        done = estimates.accept_estimates(session, actor, wishes, key)

        return AcceptEstimatesResult(
            accepted=done.accepted,
            skipped=[
                SkippedAttempt(attempt_id=attempt_id, reason=reason)
                for attempt_id, reason in done.skipped
            ],
            undo_id=done.undo_id,
        )

    return run_once(
        session,
        scope="printer.accept_estimates",
        key=key,
        request=request,
        result_type=AcceptEstimatesResult,
        operation=operation,
    )


@router.post("/attempts", response_model=AttemptView, status_code=201)
def log_attempt(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey, request: LogAttemptRequest
) -> AttemptView:
    def operation() -> AttemptReference:
        done = print_acts.log(session, actor, new_attempt_of(session, request), key)

        return AttemptReference(id=done.attempt.id, undo_id=done.undo_id)

    reference = run_once(
        session,
        scope="printer.log_attempt",
        key=key,
        request=request,
        result_type=AttemptReference,
        operation=operation,
    )

    return view_of(session, reference.id, reference.undo_id)


@router.get("/attempts/{attempt_id}", response_model=AttemptView)
def get_attempt(session: SessionDep, attempt_id: UUID) -> AttemptView:
    return view_of(session, attempt_id)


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

    def match() -> AttemptReference:
        done = print_acts.link(
            session,
            actor,
            attempt_id,
            request.version,
            plate_id=request.plate_id,
            planned_run_id=request.planned_run_id,
        )
        print_acts.note_kept_values(session, actor, attempt_id, request.not_used)

        return AttemptReference(id=attempt_id, undo_id=done.undo_id)

    reference = run_once(
        session,
        scope=f"printer.match:{attempt_id}",
        key=key,
        request=request,
        result_type=AttemptReference,
        operation=match,
    )

    return view_of(session, attempt_id, reference.undo_id)


@router.post("/attempts/{attempt_id}/match/undo", response_model=AttemptView)
def undo_match(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: VersionRequest,
) -> AttemptView:
    def unlink() -> AttemptReference:
        done = print_acts.unlink(session, actor, attempt_id, request.version)

        return AttemptReference(id=attempt_id, undo_id=done.undo_id)

    reference = run_once(
        session,
        scope=f"printer.undo_match:{attempt_id}",
        key=key,
        request=request,
        result_type=AttemptReference,
        operation=unlink,
    )

    return view_of(session, attempt_id, reference.undo_id)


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

        print_edits.edit_contents(
            session,
            actor,
            attempt_id,
            request.version,
            copies,
            is_everything=request.is_everything,
        )
        print_acts.note_kept_values(session, actor, attempt_id, request.not_used)

    change_once(
        session,
        scope=f"printer.contents:{attempt_id}",
        key=key,
        request=request,
        operation=edit,
    )

    return view_of(session, attempt_id)


@router.post("/attempts/{attempt_id}/confirm", response_model=AttemptView)
def confirm_attempt(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: ConfirmRequest,
) -> AttemptView:
    def operation() -> AttemptReference:
        # Judged with the version and under the lock: an old form is refused with the new facts.
        attempt = attempts.for_edit(session, attempt_id, request.version)
        form_facts.check_basis(session, attempt, request.basis)
        done = print_acts.save_result(
            session,
            actor,
            attempt_id,
            request.version,
            confirmation_of(session, attempt, request),
            key,
        )
        print_acts.note_kept_values(session, actor, attempt_id, request.not_used)

        return AttemptReference(id=attempt_id, undo_id=done.undo_id)

    reference = run_once(
        session,
        scope=f"printer.confirm:{attempt_id}",
        partial=request.patch,
        key=key,
        request=request,
        result_type=AttemptReference,
        operation=operation,
    )

    return view_of(session, attempt_id, reference.undo_id)


@router.post("/attempts/{attempt_id}/merge", response_model=AttemptView)
def merge_attempts(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: MergeRequest,
) -> AttemptView:
    def merge() -> AttemptReference:
        done = merging.merge(
            session,
            actor,
            attempt_id,
            request.other_attempt_id,
            request.version,
            other_version=request.other_version,
            keep_result=request.keep_result,
            request_key=key,
        )

        return AttemptReference(id=done.attempt.id, undo_id=done.undo_id)

    reference = run_once(
        session,
        scope=f"printer.merge:{attempt_id}",
        key=key,
        request=request,
        result_type=AttemptReference,
        operation=merge,
    )

    return view_of(session, reference.id, reference.undo_id)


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
        operation=lambda: print_edits.add_photo(session, actor, attempt_id, version, photo.file),
    )

    return view_of(session, attempt_id)


@router.get("/attempts/{attempt_id}/photo", response_class=FileResponse)
def get_attempt_photo(attempt_id: UUID) -> Response:
    with unit_of_work() as session:
        attempt = attempts.get_attempt(session, attempts.present_id(session, attempt_id))

        if attempt.photo_file_id is None:
            raise NotFoundError("This print has no photo.")

        path = library.stored_file_path(session, attempt.photo_file_id)
        media_type = attempt.photo_media_type

    if media_type == frames.SVG:
        return FileResponse(
            path,
            media_type=media_type,
            headers=frames.safe_headers(media_type, "private, no-cache"),
        )

    preview = photo_preview(
        path,
        longest_side=2400,
        max_pixels=51_000_000,
        max_bytes=get_printer_settings().max_photo_bytes,
    )

    if preview is None:
        raise NotFoundError("This photo has no preview.", code="no_picture")

    data, media_type = preview
    return Response(
        data,
        media_type=media_type,
        headers=frames.safe_headers(media_type, "private, no-cache"),
    )
