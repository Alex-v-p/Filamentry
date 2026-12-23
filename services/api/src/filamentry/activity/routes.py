"""HTTP routes of the activity module. Read-only: history is never changed or deleted."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import AwareDatetime

from filamentry.activity import service
from filamentry.activity.contracts import ActivityFilter, ActivityOutcome, ActorType
from filamentry.activity.schemas import ActivityEventDetail, ActivityEventOut
from filamentry.core.database import SessionDep
from filamentry.core.pagination import Limit, Offset, Page

RELATED_LIMIT = 200

router = APIRouter(prefix="/activity", tags=["activity"])


@router.get("")
def list_events(
    session: SessionDep,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    actor_type: ActorType | None = None,
    action: str | None = None,
    target_type: str | None = None,
    target_id: UUID | None = None,
    outcome: ActivityOutcome | None = None,
    correlation_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[ActivityEventOut]:
    wanted = ActivityFilter(
        since=since,
        until=until,
        actor_type=actor_type,
        action=action,
        target_type=target_type,
        target_id=target_id,
        outcome=outcome,
        correlation_id=correlation_id,
        text=q,
    )
    entries, total = service.list_events(session, wanted, limit=limit, offset=offset)

    return Page(
        items=[ActivityEventOut.model_validate(entry) for entry in entries],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{event_id}")
def get_event(event_id: UUID, session: SessionDep) -> ActivityEventDetail:
    entry = service.get_event(session, event_id)
    related = service.related_events(session, entry, limit=RELATED_LIMIT)

    return ActivityEventDetail(
        event=ActivityEventOut.model_validate(entry),
        related=[ActivityEventOut.model_validate(other) for other in related],
    )
