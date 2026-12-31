"""Routes for the result of a print: the form, what a save would do, removing and undoing.

They change the app's own records of prints, never the printer.
"""

from dataclasses import replace
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, UploadFile

from filamentry.activity.contracts import OWNER
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.listeners import announce
from filamentry.printer import (
    attempts,
    completion,
    effects,
    form_facts,
    photos,
    print_acts,
    proposals,
    removing,
    to_confirm,
    undoing,
)
from filamentry.printer.attempt_routes import view_of
from filamentry.printer.models import Attempt
from filamentry.printer.requests import confirmation_of, new_attempt_of
from filamentry.printer.result_contracts import (
    PrintsToConfirm,
    ResultEffect,
    ResultFormFacts,
    ReviewsAsked,
)
from filamentry.printer.saved_form import submitted
from filamentry.printer.schemas import (
    AttemptReference,
    AttemptView,
    ConfirmRequest,
    FoldedRequest,
    LogAttemptRequest,
    LoosePhotoView,
    OtherPrintRequest,
    UndoRequest,
    UndoResult,
    VersionRequest,
)

router = APIRouter()

_HASH_CHUNK_BYTES = 1024 * 1024
_PREVIEW = "preview"


@router.get("/attempts/to-confirm", response_model=PrintsToConfirm)
def list_prints_to_confirm(session: SessionDep) -> PrintsToConfirm:
    return to_confirm.prints_to_confirm(session)


# --- The form, and what saving it would do --------------------------------------------------------


@router.post("/attempts/draft-form", response_model=ResultFormFacts)
def get_draft_form(session: SessionDep, request: LogAttemptRequest) -> ResultFormFacts:
    """The form for a print that is being logged. Writes nothing."""
    tried = session.begin_nested()

    try:
        # No provisional result can be mistaken for an earlier owner answer.
        new = new_attempt_of(session, request, preview_tokens=[])
        # A caller naming extra spools still needs their weighing questions.
        if request.lines is None:
            new = replace(new, form=None)
        attempt = attempts.log(session, OWNER, replace(new, basis=None))
        return form_facts.form_of(session, attempt, is_draft=True)
    finally:
        tried.rollback()


@router.post("/attempts/preview", response_model=ResultEffect)
def preview_log(session: SessionDep, request: LogAttemptRequest) -> ResultEffect:
    tokens: list[str] = []

    def save() -> Attempt:
        return attempts.log(session, OWNER, new_attempt_of(session, request, preview_tokens=tokens))

    return effects.effect_of(session, save, tokens)


@router.get("/attempts/{attempt_id}/form", response_model=ResultFormFacts)
def get_result_form(session: SessionDep, attempt_id: UUID) -> ResultFormFacts:
    present_id = attempts.present_id(session, attempt_id)

    facts = form_facts.form_of(session, attempts.get_attempt(session, present_id))
    asked = ReviewsAsked(attempt_id=present_id)
    announce(session, asked)
    facts.reviews = asked.reviews
    return facts


@router.post("/attempts/{attempt_id}/confirm/preview", response_model=ResultEffect)
def preview_confirm(session: SessionDep, attempt_id: UUID, request: ConfirmRequest) -> ResultEffect:
    tokens: list[str] = []

    def save() -> Attempt:
        attempt = attempts.for_edit(session, attempt_id, request.version)
        form = confirmation_of(session, attempt, request, preview_tokens=tokens)
        with submitted(attempt, form) as answer:
            if not proposals.keep_if_disputed(session, OWNER, attempt, answer):
                completion.confirm(session, OWNER, attempt, answer, _PREVIEW)

        return attempt

    return effects.effect_of(session, save, tokens)


@router.put("/attempts/{attempt_id}/folded", response_model=AttemptView)
def fold_form(
    session: SessionDep, key: IdempotencyKey, attempt_id: UUID, request: FoldedRequest
) -> AttemptView:
    change_once(
        session,
        scope=f"printer.folded:{attempt_id}",
        key=key,
        request=request,
        operation=lambda: print_acts.fold_form(session, attempt_id, is_folded=request.is_folded),
    )

    return view_of(session, attempt_id)


# --- One print or two, removing and putting back --------------------------------------------------


@router.post("/attempts/{attempt_id}/not-the-same", response_model=AttemptView)
def keep_apart(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: OtherPrintRequest,
) -> AttemptView:
    """ "They're two prints", or "It's a new print"."""

    def operation() -> AttemptReference:
        done = print_acts.keep_apart(
            session, actor, attempt_id, request.version, request.other_attempt_id, key
        )

        return AttemptReference(id=attempt_id, undo_id=done.undo_id)

    reference = run_once(
        session,
        scope=f"printer.keep_apart:{attempt_id}",
        key=key,
        request=request,
        result_type=AttemptReference,
        operation=operation,
    )

    return view_of(session, attempt_id, reference.undo_id)


@router.post("/attempts/{attempt_id}/remove", response_model=AttemptView)
def remove_print(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: VersionRequest,
) -> AttemptView:
    def operation() -> AttemptReference:
        done = removing.remove(session, actor, attempt_id, request.version, key)

        return AttemptReference(id=attempt_id, undo_id=done.undo_id)

    reference = run_once(
        session,
        scope=f"printer.remove:{attempt_id}",
        key=key,
        request=request,
        result_type=AttemptReference,
        operation=operation,
    )

    return view_of(session, attempt_id, reference.undo_id)


@router.post("/attempts/{attempt_id}/put-back", response_model=AttemptView)
def put_print_back(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: VersionRequest,
) -> AttemptView:
    def operation() -> None:
        removing.put_back(session, actor, attempt_id, request.version, key)

    change_once(
        session,
        scope=f"printer.put_back:{attempt_id}",
        key=key,
        request=request,
        operation=operation,
    )

    return view_of(session, attempt_id)


@router.post("/undo", response_model=UndoResult)
def undo_change(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey, request: UndoRequest
) -> UndoResult:
    """Takes back everything that one change did, for every print it was about or for none."""
    return run_once(
        session,
        scope="printer.undo",
        key=key,
        request=request,
        result_type=UndoResult,
        operation=lambda: UndoResult(attempt_ids=undoing.undo(session, actor, request.undo_id)),
    )


# --- Photos of a form that isn't saved yet --------------------------------------------------------


# Under "uploads" so the proxy accepts a large body.
@router.post("/uploads/print-photos", response_model=LoosePhotoView, status_code=201)
def upload_print_photo(
    session: SessionDep, key: IdempotencyKey, photo: Annotated[UploadFile, File()]
) -> LoosePhotoView:
    """Saving the form attaches it."""
    content_hash = sha256()

    while chunk := photo.file.read(_HASH_CHUNK_BYTES):
        content_hash.update(chunk)

    return run_once(
        session,
        scope="printer.upload_photo",
        key=key,
        request={"sha256": content_hash.hexdigest()},
        result_type=LoosePhotoView,
        operation=lambda: LoosePhotoView(id=photos.keep_loose(session, photo.file)),
    )


@router.delete("/uploads/print-photos/{photo_id}", status_code=204)
def discard_print_photo(session: SessionDep, key: IdempotencyKey, photo_id: UUID) -> None:
    change_once(
        session,
        scope=f"printer.discard_photo:{photo_id}",
        key=key,
        request={},
        operation=lambda: photos.discard_loose(session, photo_id),
    )
