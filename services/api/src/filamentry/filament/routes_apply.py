"""Reserved for the quick flow. Replace these refusals in this module."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.core.database import SessionDep
from filamentry.core.errors import not_built_yet
from filamentry.core.idempotency import IdempotencyKey, change_once

router = APIRouter(prefix="/filament/weigh-ins", tags=["filament"])


@router.post("/{weigh_in_id}/apply")
def apply_weigh_in(session: SessionDep, key: IdempotencyKey, weigh_in_id: UUID) -> None:
    change_once(
        session, scope="unbuilt.apply_weigh_in", key=key, request={}, operation=not_built_yet
    )
