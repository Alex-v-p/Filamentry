"""HTTP routes of the alerts module. Thin: validation and calls to the service.

Nothing here reaches a printer or changes a print.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from filamentry.alerts import grouping, inbox, mutes, routes_pictures, views
from filamentry.alerts.contracts import AlertKind
from filamentry.alerts.schemas import (
    AlertDetail,
    AlertList,
    AlertReference,
    AlertSummary,
    AllSeenRequest,
    AllSeenResult,
    AnswerRequest,
    KindChoiceRequest,
    KindChoiceView,
    KindCount,
    MarksRequest,
    MarksResult,
    SeenRequest,
)
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.clock import utc_now
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.core.quantities import UtcInstant

router = APIRouter(prefix="/alerts", tags=["alerts"])
# Before ``/{alert_id}``, which would take its fixed paths for an ID.
router.include_router(routes_pictures.router)


@router.get("", response_model=AlertList)
def list_alerts(
    session: SessionDep,
    kind: Annotated[list[AlertKind] | None, Query()] = None,
    since: UtcInstant | None = None,
    until: UtcInstant | None = None,
    today: bool = False,
    new_only: bool = False,
    to_look_at: bool = False,
    q: Annotated[str, Query(max_length=100)] = "",
    attempt_id: UUID | None = None,
    limit: Limit = 24,
    offset: Offset = 0,
) -> AlertList:
    wanted = inbox.InboxFilter(
        kinds=tuple(kind or ()),
        since=since,
        until=until,
        today=today,
        new_only=new_only,
        to_look_at=to_look_at,
        text=q,
        attempt_id=attempt_id,
    )
    grouping.wait_for_uncommitted_alerts(session)
    as_of = utc_now()
    incidents, total = inbox.list_incidents(session, wanted, limit=limit, offset=offset)

    return AlertList(
        items=views.alert_views(session, incidents),
        total=total,
        limit=limit,
        offset=offset,
        kind_counts=[
            KindCount(kind=found, count=count)
            for found, count in inbox.kind_counts(session, wanted).items()
        ],
        as_of=as_of,
    )


@router.get("/summary", response_model=AlertSummary)
def get_alert_summary(session: SessionDep) -> AlertSummary:
    grouping.wait_for_uncommitted_alerts(session)
    as_of = utc_now()

    return AlertSummary(
        new_count=inbox.new_count(session),
        actionable_count=inbox.actionable_count(session),
        as_of=as_of,
        failures_while_muted=inbox.failures_while_muted(session),
    )


def _choice_page(session: SessionDep) -> Page[KindChoiceView]:
    items = views.choice_views(session)

    return Page(items=items, total=len(items), limit=len(items), offset=0)


@router.get("/kinds", response_model=Page[KindChoiceView])
def list_alert_kinds(session: SessionDep) -> Page[KindChoiceView]:
    return _choice_page(session)


@router.put("/kinds/{kind}", response_model=Page[KindChoiceView])
def set_alert_kind(
    session: SessionDep,
    actor: OwnerDep,
    kind: AlertKind,
    request: KindChoiceRequest,
    key: IdempotencyKey,
) -> Page[KindChoiceView]:
    change_once(
        session,
        scope=f"alerts.kind:{kind}",
        key=key,
        request=request,
        operation=lambda: mutes.set_choice(
            session,
            actor,
            kind,
            muted=request.muted,
            until=request.until,
            attempt_id=request.attempt_id,
            version=request.version,
        ),
    )

    return _choice_page(session)


@router.post("/seen", response_model=AllSeenResult, response_model_exclude_none=True)
def mark_all_alerts_seen(
    session: SessionDep, actor: OwnerDep, request: AllSeenRequest, key: IdempotencyKey
) -> AllSeenResult:
    def operation() -> AllSeenResult:
        changed, event_id = inbox.mark_all_seen_with_event(session, actor, as_of=request.as_of)
        return AllSeenResult(changed=changed, event_id=event_id)

    return run_once(
        session,
        scope="alerts.all_seen",
        key=key,
        request=request,
        result_type=AllSeenResult,
        operation=operation,
    )


@router.post("/marks", response_model=MarksResult)
def mark_alerts(
    session: SessionDep, actor: OwnerDep, request: MarksRequest, key: IdempotencyKey
) -> MarksResult:
    """Seen or new, for one, a selection or all. Takes the place of the two ``seen`` routes."""

    def operation() -> MarksResult:
        shown = {item.id: item.periods for item in request.items}
        marked = inbox.mark(session, actor, shown, seen=request.seen)

        return MarksResult(
            changed=marked.changed, left_alone=marked.left_alone, event_id=marked.event_id
        )

    return run_once(
        session,
        scope="alerts.marks",
        key=key,
        request=request,
        result_type=MarksResult,
        operation=operation,
    )


def _detail(session: SessionDep, incident_id: UUID) -> AlertDetail:
    return views.alert_detail(session, inbox.get_incident(session, incident_id))


@router.get("/{alert_id}", response_model=AlertDetail)
def get_alert(session: SessionDep, alert_id: UUID) -> AlertDetail:
    return _detail(session, alert_id)


@router.put("/{alert_id}/seen", response_model=AlertDetail)
def set_alert_seen(
    session: SessionDep, actor: OwnerDep, alert_id: UUID, request: SeenRequest
) -> AlertDetail:
    inbox.set_seen(session, actor, alert_id, seen=request.seen, shown_new_since=request.new_since)

    return _detail(session, alert_id)


@router.post("/{alert_id}/answer", response_model=AlertDetail)
def answer_alert(
    session: SessionDep,
    actor: OwnerDep,
    alert_id: UUID,
    request: AnswerRequest,
    key: IdempotencyKey,
) -> AlertDetail:
    def operation() -> AlertReference:
        inbox.answer(session, actor, alert_id, value=request.answer)

        return AlertReference(id=alert_id)

    run_once(
        session,
        scope=f"alerts.answer:{alert_id}",
        key=key,
        request=request,
        result_type=AlertReference,
        operation=operation,
    )

    return _detail(session, alert_id)
