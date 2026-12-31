"""Alerts about the plan: the hours, a spool that runs short, a reminder and room for a plate.

The planner decides when to call these (D5); here is only what becomes an alert, and what is the
same one. Nothing here changes a plan, a spool or a print.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import LinkedItem
from filamentry.alerts import grouping, reporting, telling
from filamentry.alerts.config import get_alert_settings
from filamentry.alerts.contracts import (
    AlertCategory,
    AlertCode,
    AlertSignal,
    ReminderEnd,
    RoomEnd,
    Severity,
    SpoolSubject,
    VisitForecast,
)
from filamentry.alerts.models import FinishReference, Incident

# How many finishes of one print are kept for its details. The first always is.
_MOST_FINISHES = 10


# --- The finish of a print, and visits ------------------------------------------------------------


def finish_key(attempt_id: UUID) -> str:
    """One alert per print, whether the printer moved its finish or the plan says it won't fit."""
    return f"{AlertCategory.FINISH_SHIFTED}:{attempt_id}"


def finish_reference(session: Session, attempt_id: UUID) -> datetime | None:
    """The finish a new one of this print is compared with; None before the first."""
    reference = session.get(FinishReference, attempt_id)

    return None if reference is None else reference.finish_at


def keep_finish_reference(session: Session, attempt_id: UUID, finish_at: datetime) -> None:
    reference = session.get(FinishReference, attempt_id)

    if reference is None:
        session.add(FinishReference(attempt_id=attempt_id, finish_at=finish_at))
    else:
        reference.finish_at = finish_at

    session.flush()


def finishes_with(
    evidence: dict[str, Any] | None, finish_at: datetime, seen_at: datetime, *, first_at: datetime
) -> list[dict[str, str | None]]:
    """The finishes that the alert names, oldest first. ``first_at`` is what it was before."""
    known: list[dict[str, str | None]] = [
        *(
            (evidence or {}).get("finishes")
            or [{"finish_at": first_at.isoformat(), "seen_at": None}]
        )
    ]
    newest = finish_at.isoformat()

    if known[-1]["finish_at"] != newest:
        known.append({"finish_at": newest, "seen_at": seen_at.isoformat()})

    return [known[0], *known[1:][-(_MOST_FINISHES - 1) :]]


def _is_same_forecast(evidence: dict[str, Any], forecast: VisitForecast) -> bool:
    """The same window, and needed at about the time the alert already shows."""
    window = (forecast.window_start_at.isoformat(), forecast.window_end_at.isoformat())

    if (evidence.get("window_start_at"), evidence.get("window_end_at")) != window:
        return False

    moved = abs(forecast.needed_at - datetime.fromisoformat(evidence["needed_at"]))

    return moved < timedelta(seconds=get_alert_settings().visit_moved_s)


def _hours(forecast: VisitForecast, *, fits: bool) -> dict[str, Any]:
    return {
        "needed_at": forecast.needed_at.isoformat(),
        "window_start_at": forecast.window_start_at.isoformat(),
        "window_end_at": forecast.window_end_at.isoformat(),
        "fits": fits,
    }


def report_visit(session: Session, forecast: VisitForecast) -> None:
    """Raises when the next needed visit moves out of its window; closes when it fits again.

    With ``attempt_id`` the visit is the end of that print. It then shares its alert with a finish
    that the printer moved, which counts as new once it falls outside the hours.
    """
    of_print = forecast.attempt_id is not None
    incident_key = (
        finish_key(forecast.attempt_id)
        if forecast.attempt_id is not None
        else f"visit:{forecast.visit_key}"
    )
    reporting.lock_incident_key(session, incident_key)
    latest = grouping.latest_incident(session, incident_key)

    # Delivered late: a newer forecast has already been judged.
    if latest is not None and forecast.observed_at < latest.last_observed_at:
        return

    was_outside = latest is not None and latest.evidence.get("fits") is False
    is_open = latest is not None and latest.resolved_at is None

    if forecast.window_start_at <= forecast.needed_at <= forecast.window_end_at:
        if latest is not None and is_open and not was_outside:
            # A finish that only moved: the alert stays, and now says that the plan still works.
            latest.evidence = {**latest.evidence, **_hours(forecast, fits=True)}
            telling.retell(session, latest)
        else:
            fits_again = {"fits": True, "fits_at": forecast.needed_at.isoformat()}
            reporting.resolve(session, incident_key, forecast.observed_at, facts=fits_again)

        return

    # About the same forecast again adds nothing, also after the owner closed its alert.
    if (
        latest is not None
        and was_outside
        and _is_same_forecast(latest.evidence, forecast)
        and reporting.is_still_there(session, incident_key)
    ):
        latest.last_observed_at = forecast.observed_at
        session.flush()
        return

    evidence = _hours(forecast, fits=False)

    if forecast.attempt_id is not None:
        before = finish_reference(session, forecast.attempt_id) or forecast.needed_at
        evidence["finishes"] = finishes_with(
            latest.evidence if latest is not None else None,
            forecast.needed_at,
            forecast.observed_at,
            first_at=before,
        )

    reporting.report(
        session,
        AlertSignal(
            finding_key=(
                f"{incident_key}:{forecast.observed_at.isoformat()}"
                f":needed:{forecast.needed_at.isoformat()}"
            ),
            incident_key=incident_key,
            category=AlertCategory.FINISH_SHIFTED if of_print else AlertCategory.VISIT_MOVED,
            severity=Severity.WARNING,
            title="",
            detail="",
            observed_at=forecast.observed_at,
            printer_id=forecast.printer_id,
            attempt_id=forecast.attempt_id,
            simulated=forecast.simulated,
            evidence=evidence,
            # An alert that the printer opened already names the models of the print too.
            about=forecast.about if latest is None else (),
            code=AlertCode.FINISH_MOVED if of_print else AlertCode.VISIT_MOVED,
        ),
    )

    if latest is not None and is_open and not was_outside:
        _count_as_news(session, latest, forecast.observed_at)


def _count_as_news(session: Session, incident: Incident, at: datetime) -> None:
    # Opened or reopened by this same reading: it is new already.
    if grouping.latest_period(session, incident).started_at < at:
        grouping.is_news(session, incident, at)

    telling.retell(session, incident)


def finish_moved(
    session: Session, attempt_id: UUID, finish_at: datetime, observed_at: datetime
) -> None:
    """After the printer moved the finish of a print, compares it with the hours the plan gave."""
    incident = grouping.latest_incident(session, finish_key(attempt_id))

    if incident is None or incident.resolved_at is not None:
        return

    if incident.evidence.get("window_start_at") is None:
        return

    report_visit(
        session,
        VisitForecast(
            visit_key=str(attempt_id),
            window_start_at=datetime.fromisoformat(incident.evidence["window_start_at"]),
            window_end_at=datetime.fromisoformat(incident.evidence["window_end_at"]),
            needed_at=finish_at,
            observed_at=observed_at,
            printer_id=incident.printer_id,
            attempt_id=attempt_id,
            simulated=incident.simulated,
        ),
    )


def close_other_visits(
    session: Session, printer_id: UUID | None, visit_key: str | None, at: datetime
) -> None:
    """Another visit is the next one now, so nobody follows the earlier ones any more. None: the end
    of a print is next, or nothing is."""
    incident_keys = session.scalars(
        select(Incident.incident_key)
        .where(
            Incident.printer_id == printer_id,
            Incident.category == AlertCategory.VISIT_MOVED,
            Incident.incident_key != f"visit:{visit_key}",
            Incident.resolved_at.is_(None),
        )
        .order_by(Incident.incident_key)
    ).all()

    for incident_key in incident_keys:
        reporting.resolve(session, incident_key, at)


def stop_watching_visits(session: Session, printer_id: UUID, at: datetime) -> None:
    """The printer is no longer watched, so its visits that left their window close too (D7).

    They are kept per visit, not per print, so the caller cannot name them.
    """
    incident_keys = session.scalars(
        select(Incident.incident_key)
        .where(
            Incident.printer_id == printer_id,
            Incident.category == AlertCategory.VISIT_MOVED,
            Incident.resolved_at.is_(None),
        )
        .order_by(Incident.incident_key)
    ).all()

    for incident_key in incident_keys:
        reporting.stop_watching(session, incident_key, at, printer_removed=True)


# --- Filament for the plan ------------------------------------------------------------------------


def _spool_item(about: SpoolSubject) -> LinkedItem:
    return LinkedItem("spool", about.spool_id, about.name, about.code)


def _short_key(spool_id: UUID) -> str:
    return f"spool_short:{spool_id}"


def report_short_spool(
    session: Session,
    about: SpoolSubject,
    short_g: Decimal,
    plates: Sequence[LinkedItem],
    observed_at: datetime,
    *,
    waste_unknown: bool = False,
) -> None:
    """Accepted plates no longer fit their spool. Safe to repeat.

    One open alert per spool. More grams short updates its text; another plate counts as new. Short
    again after it closed is a new alert. ``waste_unknown``: the grams of a plate that still fits
    come from a file that may leave out the filament of a colour change (I186). It is a fact of the
    alert, for the page that lists those plates.
    """
    incident_key = _short_key(about.spool_id)
    reporting.lock_incident_key(session, incident_key)
    latest = grouping.latest_incident(session, incident_key)
    current = latest if latest is not None and latest.resolved_at is None else None
    named: list[dict[str, Any]] = [
        {"id": str(plate.id), "name": plate.name}
        for plate in sorted(plates, key=lambda plate: (plate.name or "", str(plate.id)))
    ]
    evidence = {"short_g": str(short_g), "plates": named, "waste_unknown": waste_unknown}
    known_plates: set[str] = set()

    # Delivered late: something newer has already been judged, also when that was "it fits".
    if latest is not None and observed_at < (latest.resolved_at or latest.last_observed_at):
        return

    if current is not None:
        known_plates = {plate["id"] for plate in current.evidence["plates"]}

        if current.evidence["plates"] == named and Decimal(current.evidence["short_g"]) == short_g:
            reporting.note_facts(session, incident_key, {"waste_unknown": waste_unknown})
            return

    plate_ids = ",".join(plate["id"] for plate in named)
    reporting.report(
        session,
        AlertSignal(
            finding_key=f"{incident_key}:{observed_at.isoformat()}:{short_g}:{plate_ids}",
            incident_key=incident_key,
            category=AlertCategory.LOW_STOCK,
            severity=Severity.WARNING,
            title="",
            detail="",
            observed_at=observed_at,
            evidence=evidence,
            about=(_spool_item(about), *plates),
            simulated=about.simulated,
            code=AlertCode.SPOOL_SHORT,
            spool_id=about.spool_id,
        ),
    )

    if current is not None and {plate["id"] for plate in named} - known_plates:
        _count_as_news(session, current, observed_at)


def spool_fits_again(
    session: Session, spool_id: UUID, at: datetime, *, waste_unknown: bool = False
) -> None:
    """``waste_unknown``: a plate only fits by the grams of a file that may leave out the filament
    of a colour change, and the alert says so (I186)."""
    reporting.resolve(session, _short_key(spool_id), at, facts={"waste_unknown": waste_unknown})


# How the alert of a reminder ended when it can still come again.
_WITHDRAWN = "withdrawn"


def _reminder_key(reminder_id: UUID) -> str:
    return f"weigh_spool:{reminder_id}"


def report_reminder(
    session: Session,
    reminder_id: UUID,
    about: SpoolSubject,
    attempt_id: UUID | None,
    observed_at: datetime,
) -> None:
    """ "Weigh White W-02 now": the print that the owner's reminder waited for has ended.

    One alert per reminder, however often this is called. Only after ``reminder_withdrawn`` it is
    news again.
    """
    incident_key = _reminder_key(reminder_id)
    reporting.lock_incident_key(session, incident_key)
    latest = grouping.latest_incident(session, incident_key)

    if latest is not None and latest.evidence.get("ended") != _WITHDRAWN:
        return

    of_print = () if about.print is None else (about.print,)
    reporting.report(
        session,
        AlertSignal(
            finding_key=f"{incident_key}:{observed_at.isoformat()}",
            incident_key=incident_key,
            category=AlertCategory.LOW_STOCK,
            severity=Severity.INFO,
            title="",
            detail="",
            observed_at=observed_at,
            attempt_id=attempt_id,
            about=(_spool_item(about), *of_print),
            simulated=about.simulated,
            code=AlertCode.WEIGH_SPOOL,
            spool_id=about.spool_id,
            subject_id=reminder_id,
        ),
    )


def reminder_done(session: Session, reminder_id: UUID, how: ReminderEnd, at: datetime) -> None:
    reporting.resolve(session, _reminder_key(reminder_id), at, facts={"ended": how})


def reminder_withdrawn(session: Session, reminder_id: UUID, at: datetime) -> None:
    """The owner took the reminder away, or its print hasn't ended after all."""
    reporting.resolve(session, _reminder_key(reminder_id), at, facts={"ended": _WITHDRAWN})


def _room_key(plate_id: UUID) -> str:
    return f"room_in_plan:{plate_id}"


def report_room(
    session: Session,
    plate_id: UUID,
    plate: LinkedItem,
    observed_at: datetime,
    *,
    simulated: bool = False,
    waste_unknown: bool = False,
) -> None:
    """ "There is room in your plan": a plate that was left out fits now. The plan doesn't change.

    One alert ever per left-out plate, also after it closed. ``waste_unknown``: its grams come from
    a file that may leave out the filament of a colour change, and the alert says so (I186).
    """
    incident_key = _room_key(plate_id)
    reporting.report(
        session,
        AlertSignal(
            finding_key=incident_key,
            incident_key=incident_key,
            category=AlertCategory.LOW_STOCK,
            severity=Severity.INFO,
            title="",
            detail="",
            observed_at=observed_at,
            evidence={"waste_unknown": waste_unknown},
            about=(plate,),
            simulated=simulated,
            code=AlertCode.ROOM_IN_PLAN,
            subject_id=plate_id,
        ),
    )


def room_gone(session: Session, plate_id: UUID, how: RoomEnd, at: datetime) -> None:
    reporting.resolve(session, _room_key(plate_id), at, facts={"ended": how})
