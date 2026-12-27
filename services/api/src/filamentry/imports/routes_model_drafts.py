"""HTTP routes for adding files on the page of a model. The form there is the confirmation."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, UploadFile

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, hold_key, run_once
from filamentry.imports import model_drafts, receiving
from filamentry.imports.receiving import HandedIn
from filamentry.imports.schemas import CreatedId
from filamentry.imports.schemas_adding import (
    DraftChangeIn,
    ModelDraftOut,
    NewModelDraftIn,
    SavedDraftOut,
    SaveModelDraftIn,
)

router = APIRouter()


@router.post("/model-drafts", status_code=201)
def create_model_draft(
    session: SessionDep, key: IdempotencyKey, new: NewModelDraftIn
) -> ModelDraftOut:
    created = run_once(
        session,
        scope="imports.create_model_draft",
        key=key,
        request=new,
        result_type=CreatedId,
        operation=lambda: CreatedId(id=model_drafts.create(session, new)),
    )

    return model_drafts.show(session, created.id)


@router.get("/model-drafts/{draft_id}")
def get_model_draft(session: SessionDep, draft_id: UUID) -> ModelDraftOut:
    return model_drafts.show(session, draft_id)


@router.post("/uploads/model-drafts/{draft_id}", status_code=201)
def upload_to_model_draft(
    session: SessionDep,
    key: IdempotencyKey,
    draft_id: UUID,
    file: Annotated[UploadFile, File()],
) -> ModelDraftOut:
    """One file per request. A refused one is a 422 with the code of the reason."""
    hold_key(session, key)
    found = receiving.look_at(file.file, file.filename)
    run_once(
        session,
        scope=f"imports.model_draft_file:{draft_id}",
        key=key,
        request={"file": [found.name, found.sha256]},
        result_type=HandedIn,
        operation=lambda: model_drafts.add_file(session, draft_id, file.file, found),
    )
    session.flush()

    return model_drafts.show(session, draft_id)


@router.patch("/model-drafts/{draft_id}")
def change_model_draft(
    session: SessionDep, key: IdempotencyKey, draft_id: UUID, change: DraftChangeIn
) -> ModelDraftOut:
    change_once(
        session,
        scope=f"imports.change_model_draft:{draft_id}",
        key=key,
        request=change.model_dump(mode="json", exclude_unset=True),
        operation=lambda: model_drafts.change(session, draft_id, change),
    )
    session.flush()

    return model_drafts.show(session, draft_id)


@router.post("/model-drafts/{draft_id}/save")
def save_model_draft(
    session: SessionDep, key: IdempotencyKey, draft_id: UUID, choice: SaveModelDraftIn
) -> SavedDraftOut:
    """409 `outcome_changed` when saving would do something else than the page showed."""
    return run_once(
        session,
        scope=f"imports.save_model_draft:{draft_id}",
        key=key,
        request=choice,
        result_type=SavedDraftOut,
        operation=lambda: model_drafts.save(session, OWNER, draft_id, choice),
    )


@router.delete("/model-drafts/{draft_id}", status_code=204)
def drop_model_draft(session: SessionDep, key: IdempotencyKey, draft_id: UUID) -> None:
    """The form was closed: its files go."""
    change_once(
        session,
        scope=f"imports.drop_model_draft:{draft_id}",
        key=key,
        request={},
        operation=lambda: model_drafts.drop(session, draft_id),
    )
