"""Routes for the page of one model: the page, its files, Compare and deleting a revision."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from filamentry.auth.dependencies import OwnerDep
from filamentry.catalogue import compare, model_files, model_page
from filamentry.catalogue.schemas_model import ModelComparison, ModelFiles, ModelPage
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.library.plain_text import Text
from filamentry.library.schemas import Done

router = APIRouter()


@router.get("/models/{model_id}/page")
def get_model_page(
    session: SessionDep,
    model_id: UUID,
    rev: Annotated[Text | None, Query(max_length=300)] = None,
) -> ModelPage:
    """Everything above the prints and the files. ``rev`` only changes which revision is shown."""
    return model_page.model_page(session, model_id, rev)


@router.get("/models/{model_id}/files")
def get_model_files(session: SessionDep, model_id: UUID) -> ModelFiles:
    return model_files.model_files(session, model_id)


@router.get("/compare")
def compare_revisions(session: SessionDep, a: UUID, b: UUID) -> ModelComparison:
    """Two revisions, of one model or of two."""
    return compare.compare(session, a, b)


@router.delete("/revisions/{revision_id}")
def delete_revision(
    session: SessionDep, actor: OwnerDep, revision_id: UUID, key: IdempotencyKey
) -> Done:
    """Only without prints, without a place in the plan, and never the last one."""

    def delete() -> Done:
        model_page.delete_revision(session, actor, revision_id)

        return Done(id=revision_id)

    return run_once(
        session,
        scope=f"catalogue.delete_revision:{revision_id}",
        key=key,
        request={},
        result_type=Done,
        operation=delete,
    )
