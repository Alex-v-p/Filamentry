"""HTTP routes of the activity module. Read-only: history is never changed or deleted."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import AwareDatetime

from filamentry.activity import service
from filamentry.activity.contracts import ActivityFilter, ActivityOutcome, ActorType
from filamentry.activity.schemas import ActivityEventDetail, ActivityEventOut
from filamentry.core.database import SessionDep
from filamentry.core.errors import FieldProblem, InvalidInputError
from filamentry.core.pagination import Limit, Page

RELATED_LIMIT = 200

router = APIRouter(prefix="/activity", tags=["activity"])

# The names that actions and target types are made of.
Name = Annotated[str | None, Query(max_length=100, pattern=r"^[a-z0-9_.]+$")]
# PostgreSQL text cannot hold a NUL character.
SearchText = Annotated[str | None, Query(max_length=200, pattern=r"^[^\x00]*$")]
# core's Offset has no upper bound, and PostgreSQL takes at most a bigint.
BoundedOffset = Annotated[int, Query(ge=0, le=2**63 - 1)]


def _as_utc(instant: datetime | None, field: str) -> datetime | None:
    """An offset can push the first or last year outside what a date can hold."""
    if instant is None:
        return None

    try:
        return instant.astimezone(UTC)
    except OverflowError:
        raise InvalidInputError(
            "That date is outside the supported range.",
            errors=[FieldProblem(field=field, message="Date out of range")],
        ) from None


@router.get("")
def list_events(
    session: SessionDep,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    actor_type: ActorType | None = None,
    action: Name = None,
    target_type: Name = None,
    target_id: UUID | None = None,
    outcome: ActivityOutcome | None = None,
    correlation_id: UUID | None = None,
    q: SearchText = None,
    limit: Limit = 50,
    offset: BoundedOffset = 0,
) -> Page[ActivityEventOut]:
    wanted = ActivityFilter(
        since=_as_utc(since, "since"),
        until=_as_utc(until, "until"),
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
        related_total=service.count_related_events(session, entry),
    )
