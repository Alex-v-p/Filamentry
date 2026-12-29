"""Reserved for the quick flow. Replace these refusals in this module."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.core.database import SessionDep
from filamentry.core.errors import not_built_yet
from filamentry.core.idempotency import IdempotencyKey, change_once

router = APIRouter(prefix="/planner/runs", tags=["planner"])


@router.post("/{run_id}/record")
def record_run(session: SessionDep, key: IdempotencyKey, run_id: UUID) -> None:
    change_once(
        session, scope="unbuilt.record_run", key=key, request={}, operation=not_built_yet
    )
