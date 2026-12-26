"""HTTP routes of the activity module. History is never changed or deleted: an undo adds to it."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, StringConstraints

from filamentry.activity import service, undo_requests
from filamentry.activity.contracts import (
    ActivityFilter,
    ActivityResult,
    ActivityTopic,
    ActorType,
)
from filamentry.activity.schemas import (
    ActivityChoices,
    ActivityDaysOut,
    ActivityEventDetail,
    ActivityEventOut,
    ActivityGroupOut,
    ActorCount,
    KnownItemOut,
    NewActivityOut,
    UndoneEntry,
    UndoPreview,
)
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import FieldProblem, InvalidInputError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.core.undo import UndoRegistryDep

RELATED_LIMIT = 200
SUGGESTIONS_LIMIT = 5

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
    session: SessionDep,
    registry: UndoRegistryDep,
    wanted: FilterDep,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[ActivityEventOut]:
    """Single entries, newest first."""
    entries, total = service.list_events(
        session, wanted, limit=limit, offset=offset, registry=registry
    )

    return Page(
        items=[ActivityEventOut.model_validate(entry) for entry in entries],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/groups")
def list_groups(
    session: SessionDep,
    registry: UndoRegistryDep,
    wanted: FilterDep,
    limit: GroupLimit = 50,
    offset: Offset = 0,
) -> Page[ActivityGroupOut]:
    """Entries grouped per request; ``total``, ``limit`` and ``offset`` count groups."""
    groups, total = service.list_groups(
        session, wanted, limit=limit, offset=offset, registry=registry
    )

    return Page(
        items=[ActivityGroupOut.model_validate(group) for group in groups],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/days")
def list_activity_days(
    session: SessionDep,
    registry: UndoRegistryDep,
    wanted: FilterDep,
    before: Annotated[
        str | None, Query(max_length=200, pattern=r"^[0-9TZ:.+-]+~[\x20-\x7e]+$")
    ] = None,
) -> ActivityDaysOut:
    """The list of the Activity page: the newest 7 days that have something, at most 100 groups.

    ``before`` is ``older`` of the part above it.
    """
    return ActivityDaysOut.model_validate(
        service.list_days(session, wanted, registry, before=before)
    )


@router.get("/new")
def list_new_activity(
    session: SessionDep,
    registry: UndoRegistryDep,
    wanted: FilterDep,
    recorded_after: AwareDatetime | None = None,
) -> NewActivityOut:
    """What was written after ``newest_recorded_at`` of the list, whatever time it shows.

    Without ``recorded_after``: everything, because the history was empty.
    """
    return NewActivityOut.model_validate(
        service.new_groups(
            session, wanted, registry, since=_as_utc(recorded_after, "recorded_after")
        )
    )


@router.get("/choices")
def get_activity_choices(
    session: SessionDep, registry: UndoRegistryDep, wanted: FilterDep
) -> ActivityChoices:
    """The numbers behind "Who", with the other filters applied."""
    counts = service.count_per_actor(session, wanted, registry)

    return ActivityChoices(
        actor_types=[
            ActorCount(actor_type=actor_type, count=count) for actor_type, count in counts.items()
        ]
    )


@router.get("/suggestions")
def suggest_activity_items(
    session: SessionDep,
    registry: UndoRegistryDep,
    text: Annotated[str, Query(min_length=2, max_length=200, pattern=r"^[^\x00]*$")],
) -> list[KnownItemOut]:
    """Up to 5 things in the history with this in their name or code, for ``item_id``."""
    found = service.items_like(session, registry, text, limit=SUGGESTIONS_LIMIT)

    return [KnownItemOut.model_validate(item) for item in found]


@router.get("/{event_id}")
def get_event(
    event_id: UUID, session: SessionDep, registry: UndoRegistryDep
) -> ActivityEventDetail:
    entry = service.get_event(session, event_id, registry=registry)
    related = service.related_events(session, entry, limit=RELATED_LIMIT, registry=registry)

    return ActivityEventDetail(
        event=ActivityEventOut.model_validate(entry),
        related=[ActivityEventOut.model_validate(other) for other in related],
        related_total=service.count_related_events(session, entry),
    )


# --- Undo -----------------------------------------------------------------------------------------


@router.get("/{event_id}/undo")
def preview_activity_undo(
    event_id: UUID, session: SessionDep, registry: UndoRegistryDep
) -> UndoPreview:
    """What undoing this entry would do. A 409 has the reason, as ``undo`` of the entry has it."""
    effect = undo_requests.preview_undo(session, registry, event_id)

    return UndoPreview(changes=effect.changes, facts=effect.facts)


@router.post("/{event_id}/undo")
def undo_activity(
    event_id: UUID,
    session: SessionDep,
    registry: UndoRegistryDep,
    actor: OwnerDep,
    key: IdempotencyKey,
) -> UndoneEntry:
    """Undoes the entry with a new one. The present values are checked again."""

    def undo() -> UndoneEntry:
        effect = undo_requests.undo_entry(session, registry, actor, event_id)
        assert effect.event_id is not None  # noqa: S101 - only a preview has none

        return UndoneEntry(event_id=effect.event_id, changes=effect.changes, facts=effect.facts)

    return run_once(
        session,
        scope=f"activity.undo:{event_id}",
        key=key,
        request={"event_id": str(event_id)},
        result_type=UndoneEntry,
        operation=undo,
    )
