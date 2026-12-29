"""Reserved for the quick flow. Replace these refusals in this module."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.core.database import SessionDep
from filamentry.core.errors import not_built_yet
from filamentry.core.idempotency import IdempotencyKey, change_once

router = APIRouter(prefix="/filament/slot-reviews", tags=["filament"])


@router.get("")
def list_slot_reviews() -> None:
    not_built_yet()


@router.post("/{review_id}/answer")
def answer_slot_review(session: SessionDep, key: IdempotencyKey, review_id: UUID) -> None:
    change_once(
        session, scope="unbuilt.answer_slot_review", key=key, request={}, operation=not_built_yet
    )
