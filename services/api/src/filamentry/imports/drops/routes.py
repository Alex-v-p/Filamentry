"""Reserved for the quick flow. Replace these refusals in this module."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.core.database import SessionDep
from filamentry.core.errors import not_built_yet
from filamentry.core.idempotency import IdempotencyKey, change_once

router = APIRouter(prefix="/imports/drops", tags=["imports"])


@router.get("/{drop_id}")
def get_drop(drop_id: UUID) -> None:
    not_built_yet()


@router.post("/{drop_id}/finish")
def finish_drop(session: SessionDep, key: IdempotencyKey, drop_id: UUID) -> None:
    change_once(
        session, scope="unbuilt.finish_drop", key=key, request={}, operation=not_built_yet
    )


@router.post("/{drop_id}/undo")
def undo_drop(session: SessionDep, key: IdempotencyKey, drop_id: UUID) -> None:
    change_once(
        session, scope="unbuilt.undo_drop", key=key, request={}, operation=not_built_yet
    )
