"""Reserved for the quick flow. Replace these refusals in this module."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.core.database import SessionDep
from filamentry.core.errors import not_built_yet
from filamentry.core.idempotency import IdempotencyKey, change_once

router = APIRouter(prefix="/planner/queue", tags=["planner"])


@router.get("")
def list_queue() -> None:
    not_built_yet()


@router.post("")
def add_to_queue(session: SessionDep, key: IdempotencyKey) -> None:
    change_once(
        session, scope="unbuilt.add_to_queue", key=key, request={}, operation=not_built_yet
    )


@router.patch("/{item_id}")
def change_queue_item(session: SessionDep, key: IdempotencyKey, item_id: UUID) -> None:
    change_once(
        session, scope="unbuilt.change_queue_item", key=key, request={}, operation=not_built_yet
    )
