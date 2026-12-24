"""Turns stored incidents into what the inbox shows."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.alerts import mutes, sources
from filamentry.alerts.contracts import KIND_OF_CATEGORY, AlertCategory, AlertKind, Severity
from filamentry.alerts.models import Finding, Incident, Period
from filamentry.alerts.schemas import (
    AlertAnswer,
    AlertDetail,
    AlertFinding,
    AlertPeriod,
    AlertState,
    AlertView,
    ClosedBy,
    KindChoiceView,
)

FINDING_LIMIT = 100
PERIOD_LIMIT = 100


def _periods(session: Session, incidents: list[Incident]) -> dict[object, list[Period]]:
    periods: dict[object, list[Period]] = {incident.id: [] for incident in incidents}
    rows = session.scalars(
        select(Period).where(Period.incident_id.in_(periods)).order_by(Period.started_at, Period.id)
    )

    for period in rows:
        periods[period.incident_id].append(period)

    return periods


def _state(incident: Incident, current: Period) -> AlertState:
    if incident.resolved_at is not None:
        return AlertState.CLOSED

    return AlertState.OPEN if current.ended_at is None else AlertState.BACK


def _view(incident: Incident, periods: list[Period], muted: set[AlertKind]) -> AlertView:
    category = AlertCategory(incident.category)
    state = _state(incident, periods[-1])

    return AlertView(
        id=incident.id,
        kind=KIND_OF_CATEGORY[category],
        category=category,
        severity=Severity(incident.severity),
        title=incident.title,
        detail=incident.detail,
        evidence=incident.evidence,
        printer_id=incident.printer_id,
        attempt_id=incident.attempt_id,
        simulated=incident.simulated,
        is_demo=incident.simulated,
        first_observed_at=incident.first_observed_at,
        started_at=incident.started_at,
        last_observed_at=incident.last_observed_at,
        resolved_at=incident.resolved_at,
        state=state,
        back_since=periods[-1].ended_at if state is AlertState.BACK else None,
        closed_by=None if incident.closed_by is None else ClosedBy(incident.closed_by),
        is_new=incident.handled_at is None,
        new_since=incident.new_since,
        answer=None if incident.answer is None else AlertAnswer(incident.answer),
        is_muted=KIND_OF_CATEGORY[category] in muted,
        period_count=len(periods),
    )


def alert_views(session: Session, incidents: list[Incident]) -> list[AlertView]:
    periods = _periods(session, incidents)
    muted = mutes.muted_kinds(session)

    return [_view(incident, periods[incident.id], muted) for incident in incidents]


def alert_detail(session: Session, incident: Incident) -> AlertDetail:
    (summary,) = alert_views(session, [incident])
    periods = _periods(session, [incident])[incident.id]
    of_incident = Finding.incident_id == incident.id
    finding_count = session.scalar(select(func.count(Finding.id)).where(of_incident)) or 0
    newest = session.scalars(
        select(Finding)
        .where(of_incident)
        .order_by(Finding.observed_at.desc(), Finding.id.desc())
        .limit(FINDING_LIMIT)
    ).all()

    return AlertDetail(
        **summary.model_dump(),
        periods=[
            AlertPeriod(started_at=period.started_at, ended_at=period.ended_at)
            for period in periods[-PERIOD_LIMIT:]
        ],
        finding_count=finding_count,
        findings=[
            AlertFinding(
                id=finding.id,
                observed_at=finding.observed_at,
                detail=finding.detail,
                evidence=finding.evidence,
            )
            for finding in reversed(newest)
        ],
    )


def choice_views(session: Session) -> list[KindChoiceView]:
    stored = mutes.choices(session)
    clocks = sources.clocks(session)
    views = []

    for kind in AlertKind:
        choice = stored.get(kind)
        muted = mutes.is_muted(choice, clocks)
        views.append(
            KindChoiceView(
                kind=kind,
                muted=muted,
                muted_until=choice.muted_until if choice and muted else None,
                until_attempt_id=choice.until_attempt_id if choice and muted else None,
                version=choice.version if choice else 0,
            )
        )

    return views
