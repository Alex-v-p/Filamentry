"""Routes for the result of a print: the form, what a save would do, removing and undoing.

They change the app's own records of prints, never the printer.
"""

from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import APIRouter, File, UploadFile

from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once
from filamentry.printer.fact_routes import NotBuiltYetError
from filamentry.printer.result_contracts import ResultEffect, ResultFormFacts
from filamentry.printer.schemas import (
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


def _not_built_yet() -> NoReturn:
    raise NotBuiltYetError("This part of the printer isn't there yet.")


def _save_nothing(session: SessionDep, key: IdempotencyKey, scope: str) -> NoReturn:
    change_once(session, scope=scope, key=key, request={}, operation=_not_built_yet)
    _not_built_yet()


@router.post("/attempts/draft-form", response_model=ResultFormFacts)
def get_draft_form(session: SessionDep, request: LogAttemptRequest) -> ResultFormFacts:
    """The form for a print that is being logged. Writes nothing."""
    _not_built_yet()


@router.post("/attempts/preview", response_model=ResultEffect)
def preview_log(session: SessionDep, request: LogAttemptRequest) -> ResultEffect:
    _not_built_yet()


@router.get("/attempts/{attempt_id}/form", response_model=ResultFormFacts)
def get_result_form(session: SessionDep, attempt_id: UUID) -> ResultFormFacts:
    _not_built_yet()


@router.post("/attempts/{attempt_id}/confirm/preview", response_model=ResultEffect)
def preview_confirm(session: SessionDep, attempt_id: UUID, request: ConfirmRequest) -> ResultEffect:
    _not_built_yet()


@router.put("/attempts/{attempt_id}/folded", response_model=AttemptView)
def fold_form(
    session: SessionDep, key: IdempotencyKey, attempt_id: UUID, request: FoldedRequest
) -> AttemptView:
    _save_nothing(session, key, "printer.folded")


@router.post("/attempts/{attempt_id}/not-the-same", response_model=AttemptView)
def keep_apart(
    session: SessionDep, key: IdempotencyKey, attempt_id: UUID, request: OtherPrintRequest
) -> AttemptView:
    _save_nothing(session, key, "printer.keep_apart")


@router.post("/attempts/{attempt_id}/remove", response_model=AttemptView)
def remove_print(
    session: SessionDep, key: IdempotencyKey, attempt_id: UUID, request: VersionRequest
) -> AttemptView:
    _save_nothing(session, key, "printer.remove")


@router.post("/attempts/{attempt_id}/put-back", response_model=AttemptView)
def put_print_back(
    session: SessionDep, key: IdempotencyKey, attempt_id: UUID, request: VersionRequest
) -> AttemptView:
    _save_nothing(session, key, "printer.put_back")


@router.post("/undo", response_model=UndoResult)
def undo_change(session: SessionDep, key: IdempotencyKey, request: UndoRequest) -> UndoResult:
    _save_nothing(session, key, "printer.undo")


# Under "uploads" so the proxy accepts a large body.
@router.post("/uploads/print-photos", response_model=LoosePhotoView, status_code=201)
def upload_print_photo(
    session: SessionDep, key: IdempotencyKey, photo: Annotated[UploadFile, File()]
) -> LoosePhotoView:
    """For a form that isn't saved yet. Saving the form attaches it."""
    _save_nothing(session, key, "printer.upload_photo")


@router.delete("/uploads/print-photos/{photo_id}", status_code=204)
def discard_print_photo(session: SessionDep, key: IdempotencyKey, photo_id: UUID) -> None:
    _save_nothing(session, key, "printer.discard_photo")
