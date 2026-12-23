"""What the owner sees and does in the inbox. Internal to the module: routes call it.

Owner actions never touch a print, a spool, the plan or the printer.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, Interval, and_, case, func, literal, not_, or_, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.alerts import grouping, mutes, service, sources
from filamentry.alerts.contracts import (
    KIND_OF_CATEGORY,
    AlertCategory,
    AlertKind,
)
from filamentry.alerts.models import Incident
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.settings import get_settings

CONFIRMED = "confirmed"  # "I saw it too": the incident stays open
DISMISSED = "dismissed"  # "Looks fine": closes it and keeps that problem quiet for the print

# These close when the problem ends, so an open one is still going on, however old it is.
_CLOSE_BY_THEMSELVES = (
    AlertCategory.CAMERA_INTERRUPTED,
    AlertCategory.TELEMETRY_INTERRUPTED,
    AlertCategory.NEEDS_ATTENTION,
    AlertCategory.TEMPERATURE,
    AlertCategory.FINISH_SHIFTED,
    AlertCategory.VISIT_MOVED,
    AlertCategory.LOW_STOCK,
)


@dataclass(frozen=True)
class InboxFilter:
    """Every field narrows the list; the defaults leave it open."""

    kinds: tuple[AlertKind, ...] = ()
    since: datetime | None = None
    until: datetime | None = None
    # Today in the owner's time zone, on the clock of the alert's source, plus everything older
    # that is still new or going on.
    today: bool = False
    new_only: bool = False
    to_look_at: bool = False
    text: str = ""
    attempt_id: UUID | None = None


def _start_of_day(now: datetime) -> datetime:
    zone = ZoneInfo(get_settings().timezone)

    return now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)


def _is_on_recording() -> ColumnElement[bool]:
    """Demo alerts are on the recording's clock, except those of a demo printer without one."""
    return and_(Incident.simulated, not_(sources.is_on_real_clock(Incident.printer_id)))


def _happened_today(clocks: sources.Clocks) -> ColumnElement[bool]:
    """Judged by the clock of the alert's source.

    A demo alert is never "today" while the recording is not the source.
    """
    since_real_midnight = Incident.last_observed_at >= _start_of_day(clocks.real)

    if clocks.recording is None:
        return and_(Incident.simulated.is_(False), since_real_midnight)

    since_recorded_midnight = Incident.last_observed_at >= _start_of_day(clocks.recording)

    return or_(
        and_(_is_on_recording(), since_recorded_midnight),
        and_(not_(_is_on_recording()), since_real_midnight),
    )


def _smallest_age_first(clocks: sources.Clocks) -> list[ColumnElement[Any]]:
    if clocks.recording is None:
        # Demo alerts have no age then: they follow the owner's own.
        return [Incident.simulated.asc(), Incident.started_at.desc(), Incident.id.desc()]

    # Puts both clocks at the same "now", so equal ages stand together.
    behind = literal(clocks.real - clocks.recording, Interval())
    started_at = case(
        (_is_on_recording(), Incident.started_at + behind),
        else_=Incident.started_at,
    )

    return [started_at.desc(), Incident.id.desc()]


def _still_going_on() -> ColumnElement[bool]:
    return and_(Incident.resolved_at.is_(None), Incident.category.in_(_CLOSE_BY_THEMSELVES))


def _needs_the_owner() -> ColumnElement[bool]:
    return and_(
        Incident.handled_at.is_(None),
        or_(
            and_(
                Incident.category == AlertCategory.VISUAL_FAILURE,
                Incident.answer.is_(None),
            ),
            and_(
                Incident.category == AlertCategory.PRINTER_FAILURE,
                Incident.result_noted_at.is_(None),
            ),
            and_(
                Incident.category == AlertCategory.NEEDS_ATTENTION,
                Incident.resolved_at.is_(None),
            ),
        ),
    )


def _conditions(wanted: InboxFilter, clocks: sources.Clocks) -> list[ColumnElement[bool]]:
    """Every filter except the kinds, which the counts per kind must not narrow by."""
    conditions: list[ColumnElement[bool]] = []

    if wanted.since is not None:
        conditions.append(or_(Incident.last_observed_at >= wanted.since, _still_going_on()))

    if wanted.until is not None:
        conditions.append(Incident.started_at < wanted.until)

    if wanted.today:
        conditions.append(
            or_(
                _happened_today(clocks),
                Incident.handled_at.is_(None),
                _still_going_on(),
            )
        )

    if wanted.new_only:
        conditions.append(Incident.handled_at.is_(None))

    if wanted.to_look_at:
        conditions.append(_needs_the_owner())

    for word in wanted.text.split():
        conditions.append(
            or_(
                Incident.title.icontains(word, autoescape=True),
                Incident.detail.icontains(word, autoescape=True),
            )
        )

    if wanted.attempt_id is not None:
        conditions.append(Incident.attempt_id == wanted.attempt_id)

    return conditions


def _not_muted(session: Session) -> ColumnElement[bool]:
    return Incident.category.not_in(mutes.muted_categories(mutes.muted_kinds(session)))


def list_incidents(
    session: Session, wanted: InboxFilter, *, limit: int, offset: int
) -> tuple[list[Incident], int]:
    """Newest first, each by its own clock. A muted kind shows only when the owner asks for it."""
    clocks = sources.clocks(session)
    conditions = _conditions(wanted, clocks)

    if wanted.kinds:
        conditions.append(Incident.category.in_(mutes.muted_categories(set(wanted.kinds))))
    else:
        conditions.append(_not_muted(session))

    total = session.scalar(select(func.count(Incident.id)).where(*conditions)) or 0
    incidents = session.scalars(
        select(Incident)
        .where(*conditions)
        .order_by(*_smallest_age_first(clocks))
        .limit(limit)
        .offset(offset)
    )

    return list(incidents), total


def kind_counts(session: Session, wanted: InboxFilter) -> dict[AlertKind, int]:
    """How many alerts each kind would give with the other filters as they are."""
    rows = session.execute(
        select(Incident.category, func.count(Incident.id))
        .where(*_conditions(wanted, sources.clocks(session)))
        .group_by(Incident.category)
    )
    counts = dict.fromkeys(AlertKind, 0)

    for category, count in rows:
        counts[KIND_OF_CATEGORY[AlertCategory(category)]] += count

    return counts


def _counts_on_the_bell() -> ColumnElement[bool]:
    """New, and not of the demo while the owner's own printer is the source."""
    is_new = Incident.handled_at.is_(None)

    if sources.printer_source() is sources.PrinterSource.OWN:
        return and_(is_new, Incident.simulated.is_(False))

    return is_new


def new_count(session: Session) -> int:
    """The number on the bell."""
    return (
        session.scalar(
            select(func.count(Incident.id)).where(_counts_on_the_bell(), _not_muted(session))
        )
        or 0
    )


def failures_while_muted(session: Session) -> int:
    """Failures the bell holds back. They come back as new when the muting ends."""
    if AlertKind.PRINTER_FAILURE not in mutes.muted_kinds(session):
        return 0

    return (
        session.scalar(
            select(func.count(Incident.id)).where(
                _counts_on_the_bell(),
                Incident.category == AlertCategory.PRINTER_FAILURE,
            )
        )
        or 0
    )


def get_incident(session: Session, incident_id: UUID) -> Incident:
    incident = session.get(Incident, incident_id)

    if incident is None:
        raise NotFoundError("This alert does not exist.")

    return incident


def _locked(session: Session, incident_id: UUID) -> Incident:
    """The incident as it is now, with reports about the same problem held back."""
    incident = get_incident(session, incident_id)
    service.lock_incident_key(session, incident.incident_key)
    session.refresh(incident)

    return incident


def _record(
    session: Session,
    actor: Actor,
    incident: Incident,
    action: str,
    summary: str,
    changes: dict[str, object],
) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="alert",
            target_id=incident.id,
            target_label=incident.title,
            summary=summary,
            changes=changes,
        ),
    )


def set_seen(
    session: Session, actor: Actor, incident_id: UUID, *, seen: bool, shown_new_since: datetime
) -> None:
    """Takes the dot away or puts it back. The answer and the closing stay as they are.

    ``shown_new_since`` is the ``new_since`` on the owner's page. An alert that became new again
    after that was not seen yet, so an old page or a late retry leaves it new.
    """
    incident = _locked(session, incident_id)

    if (incident.handled_at is not None) == seen:
        return

    if seen and incident.new_since > shown_new_since:
        return

    incident.handled_by_answer = False
    incident.handled_at = utc_now() if seen else None
    session.flush()
    _record(
        session,
        actor,
        incident,
        "alert.seen" if seen else "alert.marked_new",
        "An alert was marked as seen." if seen else "An alert was marked as new.",
        {"seen": {"from": not seen, "to": seen}},
    )


def mark_all_seen(session: Session, actor: Actor, *, as_of: datetime) -> int:
    """Only what was already new when the owner's page was read; muted kinds are left alone."""
    # A page cannot have held what had not happened yet.
    as_of = min(as_of, utc_now())
    # Locked in one fixed order, so two requests can never wait for each other.
    changed = session.scalars(
        select(Incident)
        .where(Incident.handled_at.is_(None), Incident.new_since <= as_of, _not_muted(session))
        .order_by(Incident.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    handled_at = utc_now()

    for incident in changed:
        incident.handled_at = handled_at

    session.flush()

    if changed:
        activity.record(
            session,
            ActivityEvent(
                actor=actor,
                action="alerts.all_seen",
                target_type="alert",
                target_id=None,
                summary=f"{len(changed)} alerts were marked as seen.",
            ),
        )

    return len(changed)


def _close_by_owner(incident: Incident) -> None:
    incident.resolved_at = utc_now()
    incident.closed_by = grouping.OWNER


def _can_reopen(session: Session, incident: Incident) -> bool:
    """Only a closing by "Looks fine" is taken back, and only while no newer alert took over."""
    latest = grouping.latest_incident(session, incident.incident_key)

    return (
        incident.answer == DISMISSED
        and incident.closed_by == grouping.OWNER
        and latest is not None
        and latest.id == incident.id
    )


def answer(session: Session, actor: Actor, incident_id: UUID, *, value: str | None) -> None:
    """The owner's judgement of a possible problem; None takes it back."""
    incident = _locked(session, incident_id)

    if incident.category != AlertCategory.VISUAL_FAILURE:
        raise ConflictError(
            "Only a possible problem seen by the camera can be answered.", code="not_answerable"
        )

    previous = incident.answer

    if previous == value:
        return

    if _can_reopen(session, incident):
        incident.resolved_at = None
        incident.closed_by = None

    incident.answer = value

    if value is not None:
        incident.handled_by_answer = incident.handled_by_answer or incident.handled_at is None
        incident.handled_at = utc_now()
    elif incident.handled_by_answer:
        incident.handled_by_answer = False
        incident.handled_at = None

    if value == DISMISSED and incident.resolved_at is None:
        _close_by_owner(incident)

    session.flush()
    _record(
        session,
        actor,
        incident,
        "alert.answered",
        "A possible problem was answered. The print was not changed.",
        {"answer": {"from": previous, "to": value}},
    )


def close(session: Session, actor: Actor, incident_id: UUID) -> None:
    """The owner closes an alert. When the problem ended stays unknown if nobody saw it."""
    incident = _locked(session, incident_id)

    if incident.resolved_at is not None:
        return

    _close_by_owner(incident)
    incident.handled_at = incident.handled_at or utc_now()
    session.flush()
    _record(
        session,
        actor,
        incident,
        "alert.resolved",
        "An alert was closed.",
        {"open": {"from": True, "to": False}},
    )
