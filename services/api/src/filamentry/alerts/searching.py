"""Finding alerts for the inbox: the period, the filters, the order and the counts (D7, "Inbox
order"). Names of prints and spools come from others, so ``inbox`` looks for words in those."""

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, false, func, not_, or_, select, true
from sqlalchemy.orm import Session

from filamentry.activity.contracts import LinkedItem
from filamentry.alerts import grouping, inbox, mutes, pictures, sources, telling
from filamentry.alerts.contracts import (
    KIND_OF_CATEGORY,
    AlertCategory,
    AlertDetails,
    AlertGroup,
    AlertKind,
    AlertRecord,
    AlertSearch,
    AlertText,
    FoundAlerts,
    KeptPicture,
    MutedUntil,
    PrinterSource,
    Stretch,
)
from filamentry.alerts.models import Incident, PrinterLook
from filamentry.core.clock import local_timezone, utc_now

# The most important "to look at" comes first and is shown large.
_IMPORTANCE = case(
    (Incident.category == AlertCategory.PRINTER_FAILURE, 0),
    (Incident.category == AlertCategory.VISUAL_FAILURE, 1),
    else_=2,
)


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, local_timezone())


def _in_last_days(clocks: sources.Clocks, days: int) -> ColumnElement[bool]:
    """By the time that the row shows, on the clock of the alert's source."""

    def since(now: datetime) -> datetime:
        return _midnight(now.astimezone(local_timezone()).date() - timedelta(days=days - 1))

    if clocks.recording is None:
        return Incident.started_at >= since(clocks.real)

    return or_(
        and_(inbox.is_on_recording(), Incident.started_at >= since(clocks.recording)),
        and_(not_(inbox.is_on_recording()), Incident.started_at >= since(clocks.real)),
    )


def _period(wanted: AlertSearch, clocks: sources.Clocks) -> ColumnElement[bool]:
    conditions: list[ColumnElement[bool]] = [true()]

    if wanted.today:
        conditions.append(
            or_(
                inbox.happened_today(clocks),
                Incident.handled_at.is_(None),
                inbox.still_going_on(),
            )
        )

    if wanted.last_days is not None:
        conditions.append(_in_last_days(clocks, wanted.last_days))

    if wanted.first_day is not None:
        conditions.append(Incident.started_at >= _midnight(wanted.first_day))

    if wanted.last_day is not None and wanted.last_day < date.max:
        conditions.append(Incident.started_at < _midnight(wanted.last_day + timedelta(days=1)))

    return and_(*conditions)


def _count(session: Session, *conditions: ColumnElement[bool]) -> int:
    return session.scalar(select(func.count(Incident.id)).where(*conditions)) or 0


def find(session: Session, wanted: AlertSearch) -> FoundAlerts:
    grouping.wait_for_uncommitted_alerts(session)
    as_of = utc_now()
    clocks = sources.clocks(session)
    muted = mutes.muted_kinds(session)
    period = _period(wanted, clocks)
    matching = true() if wanted.matching is None else Incident.id.in_(wanted.matching)
    actionable = inbox.actionable(session)
    to_look_at = actionable if wanted.to_look_at else true()

    # A muted kind shows only when the owner asks for it.
    not_muted = Incident.category.not_in(mutes.muted_categories(muted))
    of_kinds = (
        Incident.category.in_(mutes.muted_categories(set(wanted.kinds)))
        if wanted.kinds
        else not_muted
    )
    conditions = [period, matching, of_kinds, to_look_at]
    # The full inbox keeps its history order. To check narrows those rows before grouping.
    large_id = _large_one(session, conditions, clocks) if wanted.is_grouped else None
    order = inbox.smallest_age_first(clocks)

    if wanted.is_grouped:
        group = case(
            (Incident.id == large_id, 0),
            (_stands_below(session), 1),
            (Incident.resolved_at.is_not(None), 2),
            else_=1,
        )
        needs_the_owner_first = case((inbox.needs_the_owner(), 0), else_=1)
        order = [group, *_own_ones_first(clocks), needs_the_owner_first, *order]

    incidents = session.scalars(
        select(Incident)
        .where(*conditions)
        .order_by(*order)
        .limit(wanted.limit)
        .offset(wanted.offset)
    ).all()

    return FoundAlerts(
        alerts=tuple(_records(session, incidents, clocks, muted, large_id=large_id)),
        total=_count(session, *conditions),
        kind_counts=_kind_counts(session, period, matching, to_look_at),
        muted_kinds=frozenset(muted),
        to_look_at_count=_count(session, period, matching, of_kinds, actionable),
        all_count=_count(session, period, matching, of_kinds),
        new_count=inbox.new_count(session),
        failures_while_muted=inbox.failures_while_muted(session),
        period_total=_count(session, period, not_muted),
        has_any=session.scalar(select(Incident.id).limit(1)) is not None,
        as_of=as_of,
    )


def _stands_below(session: Session) -> ColumnElement[bool]:
    """A demo alert while the owner's own printer is the source: always under "Also", after the
    owner's own ones, and never the large one (D7, "Which clock"). With Off it still counts."""
    return and_(Incident.simulated) if _is_own_printer_on(session) else false()


def _is_own_printer_on(session: Session) -> bool:
    return sources.printer_source(session) is PrinterSource.CC2


def _own_ones_first(clocks: sources.Clocks) -> list[ColumnElement[Any]]:
    return [Incident.simulated.asc()] if clocks.recording is None else []


def _large_one(
    session: Session, conditions: Sequence[ColumnElement[bool]], clocks: sources.Clocks
) -> UUID | None:
    return session.scalar(
        select(Incident.id)
        .where(*conditions, inbox.needs_the_owner(), not_(_stands_below(session)))
        .order_by(*_own_ones_first(clocks), _IMPORTANCE, *inbox.smallest_age_first(clocks))
        .limit(1)
    )


def _kind_counts(session: Session, *conditions: ColumnElement[bool]) -> dict[AlertKind, int]:
    rows = session.execute(
        select(Incident.category, func.count(Incident.id))
        .where(*conditions)
        .group_by(Incident.category)
    )
    counts = dict.fromkeys(AlertKind, 0)

    for category, count in rows:
        counts[KIND_OF_CATEGORY[AlertCategory(category)]] += count

    return counts


# --- As the inbox shows them ----------------------------------------------------------------------


def _records(
    session: Session,
    incidents: Sequence[Incident],
    clocks: sources.Clocks,
    muted: set[AlertKind],
    *,
    large_id: UUID | None = None,
) -> list[AlertRecord]:
    if not incidents:
        return []

    ids = [incident.id for incident in incidents]
    facts = telling.facts_of(session, incidents)
    stretches = telling.stretches_of(session, incidents)
    kept = pictures.pictures_of(session, ids)
    to_look_at = set(
        session.scalars(select(Incident.id).where(Incident.id.in_(ids), inbox.actionable(session)))
    )
    real_clock_printers = set(
        session.scalars(select(PrinterLook.printer_id).where(PrinterLook.recorded_at.is_(None)))
    )
    seen_in = telling.times_seen(session, ids)
    is_own_printer_on = _is_own_printer_on(session)

    def record(incident: Incident) -> AlertRecord:
        is_on_recording = incident.simulated and incident.printer_id not in real_clock_printers
        its_clock = clocks.recording if is_on_recording else clocks.real

        # While another source is on, nothing of the demo is of today.
        if incident.simulated and clocks.recording is None:
            its_clock = None

        return _record(
            incident,
            stretches=stretches[incident.id],
            facts=facts.get(incident.id),
            kept=kept.get(incident.id, ()),
            is_today=its_clock is not None and incident.started_at >= inbox.start_of_day(its_clock),
            is_to_look_at=incident.id in to_look_at,
            is_muted=KIND_OF_CATEGORY[AlertCategory(incident.category)] in muted,
            is_large=incident.id == large_id,
            # As ``_stands_below``.
            stands_below=incident.simulated and is_own_printer_on,
            seen_in=seen_in.get(incident.id, 0),
        )

    return [record(incident) for incident in incidents]


def _record(
    incident: Incident,
    *,
    stretches: tuple[Stretch, ...],
    facts: Any,
    kept: tuple[KeptPicture, ...],
    is_today: bool,
    is_to_look_at: bool,
    is_muted: bool,
    is_large: bool,
    stands_below: bool,
    seen_in: int,
) -> AlertRecord:
    is_closed = incident.resolved_at is not None
    group = AlertGroup.CLOSED if is_closed and not stands_below else AlertGroup.ALSO

    return AlertRecord(
        id=incident.id,
        category=AlertCategory(incident.category),
        title=incident.title,
        text=incident.detail,
        facts=facts,
        evidence=incident.evidence,
        about=tuple(
            LinkedItem(item["kind"], UUID(item["id"]), item["name"], item["code"])
            for item in incident.about
        ),
        printer_id=incident.printer_id,
        attempt_id=incident.attempt_id,
        spool_id=incident.spool_id,
        subject_id=incident.subject_id,
        simulated=incident.simulated,
        is_scripted=incident.is_scripted,
        started_at=incident.started_at,
        stretches=stretches,
        periods=len(stretches),
        is_closed=is_closed,
        closed_by=incident.closed_by,
        is_back=not is_closed and stretches[-1].ended_at is not None,
        not_watched_from=incident.not_watched_from,
        is_today=is_today,
        is_new=incident.handled_at is None,
        is_to_look_at=is_to_look_at,
        is_muted=is_muted,
        answer=incident.answer,
        is_result_noted=incident.result_noted_at is not None,
        group=AlertGroup.LARGE if is_large else group,
        pictures=kept,
        seen_in=seen_in,
    )


def details(session: Session, alert_id: UUID) -> AlertDetails:
    incident = inbox.get_incident(session, alert_id)
    clocks = sources.clocks(session)
    muted = mutes.muted_kinds(session)
    [alert] = _records(session, [incident], clocks, muted)
    earlier = _records(session, _seen_before(session, incident), clocks, muted)
    hashes = [picture.sha256 for picture in alert.pictures if picture.gone_at is None]

    return AlertDetails(
        alert=alert,
        pictures_kept_until=pictures.kept_until_of(session, incident),
        pictures_in_trial=pictures.trial_copies_of(session, hashes),
        earlier=earlier[0] if earlier else None,
    )


def _seen_before(session: Session, incident: Incident) -> Sequence[Incident]:
    if incident.category != AlertCategory.PRINTER_FAILURE or incident.attempt_id is None:
        return []

    return session.scalars(
        select(Incident)
        .where(
            Incident.attempt_id == incident.attempt_id,
            Incident.category == AlertCategory.VISUAL_FAILURE,
        )
        .order_by(Incident.started_at.desc(), Incident.id.desc())
        .limit(1)
    ).all()


def texts_for_search(session: Session) -> list[AlertText]:
    """Of every alert. There is one per problem, so even years of prints are a short list."""
    rows = session.execute(
        select(Incident.id, Incident.title, Incident.detail, Incident.attempt_id, Incident.spool_id)
    )

    return [AlertText(*row) for row in rows]


def muted_until(session: Session) -> list[MutedUntil]:
    """The kinds that are muted now, and until when."""
    clocks = sources.clocks(session)

    return [
        MutedUntil(kind, choice.muted_until, choice.until_attempt_id)
        for kind, choice in sorted(mutes.choices(session).items())
        if mutes.is_muted(choice, clocks)
    ]
