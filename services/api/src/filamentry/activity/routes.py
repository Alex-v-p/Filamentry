"""HTTP routes of the activity module. Read-only: history is never changed or deleted."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, StringConstraints

from filamentry.activity import service
from filamentry.activity.contracts import (
    ActivityFilter,
    ActivityResult,
    ActivityTopic,
    ActorType,
)
from filamentry.activity.schemas import ActivityEventDetail, ActivityEventOut, ActivityGroupOut
from filamentry.core.database import SessionDep
from filamentry.core.errors import FieldProblem, InvalidInputError
from filamentry.core.pagination import Limit, Offset, Page

RELATED_LIMIT = 200

router = APIRouter(prefix="/activity", tags=["activity"])

# The names that actions and target types are made of.
Name = Annotated[str, StringConstraints(max_length=100, pattern=r"^[a-z0-9_.]+$")]
CHOICES = Query(max_length=50)
# PostgreSQL text cannot hold a NUL character.
SearchText = Annotated[str | None, Query(max_length=200, pattern=r"^[^\x00]*$")]
# Every group brings its steps, so a page holds fewer of them.
GroupLimit = Annotated[int, Query(ge=1, le=100)]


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


def activity_filter(
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    actor_type: Annotated[list[ActorType] | None, CHOICES] = None,
    action: Annotated[list[Name] | None, CHOICES] = None,
    topic: Annotated[list[ActivityTopic] | None, CHOICES] = None,
    target_type: Annotated[list[Name] | None, CHOICES] = None,
    item_id: Annotated[list[UUID] | None, CHOICES] = None,
    result: Annotated[list[ActivityResult] | None, CHOICES] = None,
    correlation_id: Annotated[list[UUID] | None, CHOICES] = None,
    q: SearchText = None,
) -> ActivityFilter:
    """Repeat a parameter to widen it (``result=failed&result=cancelled``)."""
    return ActivityFilter(
        since=_as_utc(since, "since"),
        until=_as_utc(until, "until"),
        actor_types=tuple(actor_type or ()),
        actions=tuple(action or ()),
        topics=tuple(topic or ()),
        target_types=tuple(target_type or ()),
        item_ids=tuple(item_id or ()),
        results=tuple(result or ()),
        correlation_ids=tuple(correlation_id or ()),
        text=q,
    )


FilterDep = Annotated[ActivityFilter, Depends(activity_filter)]


@router.get("")
def list_events(
    session: SessionDep, wanted: FilterDep, limit: Limit = 50, offset: Offset = 0
) -> Page[ActivityEventOut]:
    """Single entries, newest first."""
    entries, total = service.list_events(session, wanted, limit=limit, offset=offset)

    return Page(
        items=[ActivityEventOut.model_validate(entry) for entry in entries],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/groups")
def list_groups(
    session: SessionDep, wanted: FilterDep, limit: GroupLimit = 50, offset: Offset = 0
) -> Page[ActivityGroupOut]:
    """Entries grouped per request; ``total``, ``limit`` and ``offset`` count groups."""
    groups, total = service.list_groups(session, wanted, limit=limit, offset=offset)

    return Page(
        items=[ActivityGroupOut.model_validate(group) for group in groups],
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
