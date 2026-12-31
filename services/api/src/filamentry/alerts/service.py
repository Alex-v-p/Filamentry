"""Public functions of the alerts module. Other modules call these, never the tables.

Alerts calls nobody: it records what is reported and shows it in the local inbox.
"""

from collections.abc import Callable, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.alerts import (
    history,
    mutes,
    pictures,
    plan_alerts,
    reporting,
    searching,
    sources,
    words,
)
from filamentry.alerts.contracts import (
    AlertCategory,
    AlertFacts,
    AlertNames,
    AlertPicture,
    PictureForTrial,
    PrinterSource,
)
from filamentry.alerts.models import Incident, NotedResult
from filamentry.core.clock import utc_now
from filamentry.core.errors import NotFoundError

# --- Reporting a problem and its end --------------------------------------------------------------
report = reporting.report
resolve = reporting.resolve
recovering = reporting.recovering
stop_watching = reporting.stop_watching
was_not_watched = reporting.was_not_watched
is_still_there = reporting.is_still_there
note_facts = reporting.note_facts
open_alert = reporting.open_alert
unfinished_alert = reporting.unfinished_alert
lock_incident_key = reporting.lock_incident_key
lock_all_incidents = reporting.lock_all_incidents

# --- About the hours and the plan; ``planner`` decides when ---------------------------------------
report_visit = plan_alerts.report_visit
close_other_visits = plan_alerts.close_other_visits
stop_watching_visits = plan_alerts.stop_watching_visits
finish_key = plan_alerts.finish_key
finish_reference = plan_alerts.finish_reference
keep_finish_reference = plan_alerts.keep_finish_reference
finishes_with = plan_alerts.finishes_with
finish_moved = plan_alerts.finish_moved
report_short_spool = plan_alerts.report_short_spool
spool_fits_again = plan_alerts.spool_fits_again
report_reminder = plan_alerts.report_reminder
reminder_done = plan_alerts.reminder_done
reminder_withdrawn = plan_alerts.reminder_withdrawn
report_room = plan_alerts.report_room
room_gone = plan_alerts.room_gone

# --- What ``inbox`` reads -------------------------------------------------------------------------
find = searching.find
details = searching.details
texts_for_search = searching.texts_for_search
muted_until = searching.muted_until


def words_of(facts: AlertFacts, names: AlertNames) -> tuple[str, str]:
    """The title and the text of an alert with the names that its things have now."""
    return words.words(facts, names)


# --- Pictures -------------------------------------------------------------------------------------


def add_picture(session: Session, incident_id: UUID, picture: AlertPicture) -> None:
    """ "Picture after the alert": the next picture of that print. Call it for every new picture.

    It is kept once, and only for an alert that was seen in a single picture.
    """
    incident = session.get(Incident, incident_id)

    if incident is None:
        return

    reporting.lock_incident_key(session, incident.incident_key)
    session.refresh(incident)
    pictures.add_after(session, incident, picture)


def pictures_for_trial(session: Session, incident_id: UUID) -> list[PictureForTrial]:
    """The pictures of an alert that are still there, with where they came from. The caller makes
    its own copy, and decides by the origin whether it may."""
    found = []

    for picture in pictures.pictures_of(session, [incident_id]).get(incident_id, ()):
        if picture.gone_at is not None:
            continue

        try:
            path, _ = pictures.file_of(session, picture.id)
            data = path.read_bytes()
        except NotFoundError, FileNotFoundError:
            continue

        found.append(
            PictureForTrial(
                data=data,
                media_type=picture.media_type,
                taken_at=picture.taken_at,
                origin=picture.origin,
                sha256=picture.sha256,
            )
        )

    return found


def count_trial_copies_with(count: Callable[[Session, Sequence[str]], int]) -> None:
    """``ai`` knows which pictures are in a trial, by their SHA-256. It gives its answer here once,
    at the start, so this module needs no import of it."""
    pictures.count_trial_copies_with(count)


# --- Prints ---------------------------------------------------------------------------------------

_RESULT_CATEGORIES = (
    AlertCategory.PRINTER_FAILURE,
    AlertCategory.PRINT_FINISHED,
    AlertCategory.PRINT_ENDED_UNKNOWN,
)


def printer_source(session: Session) -> PrinterSource:
    """Which printer is on, the same answer the alerts themselves go by."""
    return sources.printer_source(session)


def note_look(
    session: Session,
    printer_id: UUID,
    *,
    recorded_at: datetime | None,
    next_look_after_s: float,
) -> datetime | None:
    """Tells that a printer was looked at. Returns when this look was planned; None for the first.

    ``recorded_at`` is how far a recording was read, None for a printer on the real clock. The
    answer is on the server's clock.
    """
    return sources.note_look(
        session, printer_id, recorded_at=recorded_at, next_look_after_s=next_look_after_s
    )


def answer_running_prints_with(is_running: Callable[[Session, UUID], bool]) -> None:
    """The printer module knows which prints run. It gives its answer here once, at the start, so
    this module needs no import of it."""
    mutes.answer_running_prints_with(is_running)


def _end_alerts_without_result(session: Session, attempt_id: UUID) -> list[Incident]:
    return list(
        session.scalars(
            select(Incident).where(
                Incident.attempt_id == attempt_id,
                Incident.category.in_(_RESULT_CATEGORIES),
                Incident.result_noted_at.is_(None),
            )
        )
    )


def values_changed_by_result(session: Session, attempt_id: UUID) -> tuple[str, ...]:
    """What ``handle_print_result`` is going to change, so ask before calling it.

    It writes no entry itself. The entry about the result lists these in ``ends_undo``, or an older
    "Marked the alert as new" or "Muted" would still offer an undo.
    """
    new_alerts = [
        incident
        for incident in _end_alerts_without_result(session, attempt_id)
        if incident.handled_at is None
    ]
    kinds = mutes.kinds_muted_until_end_of(session, attempt_id)

    return (
        *(history.seen_value(incident.id) for incident in new_alerts),
        *(history.muted_value(kind) for kind in kinds),
    )


def handle_print_result(session: Session, actor: Actor, attempt_id: UUID) -> None:
    """The owner noted how a print ended: its end alerts are handled. Camera alerts stay.

    A mute that waited for the end of this print ends too: the printer may never report it.
    The entry about that result says it all, so the alerts add none (``values_changed_by_result``).
    """
    reporting.hold_off_changes_to_all(session)
    noted_at = utc_now()
    session.execute(
        insert(NotedResult)
        .values(attempt_id=attempt_id, noted_at=noted_at)
        .on_conflict_do_nothing()
    )
    mutes.end_print_mutes(session, attempt_id)

    for incident in _end_alerts_without_result(session, attempt_id):
        incident.result_noted_at = noted_at

        incident.handled_at = incident.handled_at or noted_at


def print_result_taken_back(session: Session, attempt_id: UUID) -> None:
    """The noted result is undone or removed: its alerts are as they were, each with its dot (D7,
    "Review"). The other side of ``handle_print_result``. Safe to repeat, and it adds no entry.

    Not for a result that changed into another one: that stays noted.
    """
    reporting.hold_off_changes_to_all(session)
    session.execute(delete(NotedResult).where(NotedResult.attempt_id == attempt_id))
    noted = session.scalars(
        select(Incident)
        .where(Incident.attempt_id == attempt_id, Incident.result_noted_at.is_not(None))
        .order_by(Incident.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()

    for incident in noted:
        # Noting the result took the dot away at that same moment. An alert that was seen before,
        # or marked by the owner since, has another one, and stays seen.
        if incident.handled_at == incident.result_noted_at:
            incident.handled_at = None

        incident.result_noted_at = None

    session.flush()
