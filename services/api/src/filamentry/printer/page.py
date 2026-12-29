"""What the Printer page shows: which row of "What the Printer page shows per state" (D6) applies,
and the facts for it. Codes and numbers only; the web app has the words.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.orm import Session

from filamentry.core.plan_port import plan
from filamentry.core.plan_schemas import PlannedPrintOut
from filamentry.core.signals import SignalState
from filamentry.printer import service, signals, views
from filamentry.printer.completion import to_confirm
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    ConnectionProblem,
    OwnerResult,
    PrinterStatus,
    SourceKind,
)
from filamentry.printer.fact_schemas import LastReadings, PageState, PrinterPage
from filamentry.printer.form_facts import end_view
from filamentry.printer.form_lines import spool_ref
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.printer.print_list import NEWEST_FIRST, is_shown
from filamentry.printer.result_contracts import SpoolRef
from filamentry.printer.results import is_counted
from filamentry.printer.saved_form import as_usage
from filamentry.spools import service as spools

# How long an ended print keeps the headline when nobody confirms it.
_HEADLINE_STAYS = timedelta(hours=24)

_EARLIER_PRINTS = 5

_ENDED = {
    AttemptState.FAILED: PageState.FAILED,
    AttemptState.CANCELLED: PageState.CANCELLED,
    AttemptState.SUCCEEDED: PageState.FINISHED,
    AttemptState.ENDED_UNKNOWN: PageState.ENDED_UNKNOWN,
}

_RUNNING = {
    PrinterStatus.PREPARING: PageState.PREPARING,
    PrinterStatus.PRINTING: PageState.PRINTING,
    PrinterStatus.PAUSED: PageState.PAUSED,
}

# The printer still shows the end of a print that the app never saw running.
_ENDED_UNSEEN = {
    PrinterStatus.FAILED: PageState.FAILED,
    PrinterStatus.CANCELLED: PageState.CANCELLED,
    PrinterStatus.FINISHED: PageState.FINISHED,
}


# Nothing prints, as far as the printer says.
_NOTHING_PRINTS = {PageState.IDLE, *_ENDED.values()}


def followed(session: Session) -> Printer | None:
    return service.followed_printer(session, service.source_state(session).kind)


def current(session: Session) -> PrinterPage:
    source = service.source_state(session)
    printer = service.followed_printer(session, source.kind)

    if printer is None:
        is_set_up = source.kind is not SourceKind.OFF
        state = PageState.CONNECTING if is_set_up else PageState.NO_PRINTER

        return _page(session, state, None, None, None)

    last = _last_print(session, printer)

    if printer.paused:
        return _page(session, PageState.PAUSED_BY_OWNER, printer, None, last)

    now = signals.printer_now(printer)
    headline = last if last is not None and _keeps_the_headline(last, now) else None

    if headline is not None and headline.state != AttemptState.RUNNING:
        state = _ENDED[AttemptState(headline.state)]
    else:
        state = _state_of(printer, now, has_prints=last is not None)

    return _page(session, state, printer, headline, last)


# --- The state ------------------------------------------------------------------------------------


def _last_print(session: Session, printer: Printer) -> Attempt | None:
    """The one that this printer reported last, running or not."""
    return session.scalars(
        select(Attempt)
        .where(
            Attempt.printer_id == printer.id,
            Attempt.origin == AttemptOrigin.OBSERVED,
            Attempt.merged_into_id.is_(None),
        )
        .order_by(
            # A print that goes on is never behind one that ended.
            (Attempt.state == AttemptState.RUNNING).desc(),
            Attempt.started_at.desc(),
            Attempt.id.desc(),
        )
        .limit(1)
    ).first()


def _keeps_the_headline(attempt: Attempt, now: datetime) -> bool:
    """A running print has it. An ended one until it is confirmed, also with an open spool or as
    "Don't know yet", or until a day has passed."""
    if attempt.state == AttemptState.RUNNING:
        return True

    ended_at = attempt.ended_by or attempt.ended_after

    return not is_counted(attempt) and ended_at is not None and now - ended_at < _HEADLINE_STAYS


def _state_of(printer: Printer, now: datetime, *, has_prints: bool) -> PageState:
    """The first row that applies while watching without an ended print in the headline."""
    if signals.last_received_at(printer, "status") is None:
        return PageState.CONNECTING

    status = signals.read_signal(printer, "status", now, get_printer_settings(), supported=True)

    if status.state not in (SignalState.FRESH, SignalState.UNKNOWN):
        is_full = printer.last_problem == ConnectionProblem.NO_FREE_CONNECTION

        return PageState.NO_FREE_CONNECTION if is_full else PageState.STATUS_LOST

    if status.value in (None, PrinterStatus.UNKNOWN):
        return PageState.STATE_UNKNOWN

    value = PrinterStatus(status.value)

    # Without any print to look at, a failure that the printer still shows never reads as idle.
    if not has_prints and value in _ENDED_UNSEEN:
        return _ENDED_UNSEEN[value]

    return _RUNNING.get(value, PageState.IDLE)


# --- The facts ------------------------------------------------------------------------------------


def _page(
    session: Session,
    state: PageState,
    printer: Printer | None,
    headline: Attempt | None,
    last: Attempt | None,
) -> PrinterPage:
    waiting = _still_needs_you(session, headline)
    only_one = waiting[0] if len(waiting) == 1 else None
    earlier = _earlier(session)
    shown = [one for one in (headline, only_one, *earlier) if one is not None]
    seen = {view.id: view for view in views.attempt_views(session, shown)}

    return PrinterPage(
        state=state,
        printer=None if printer is None else views.printer_view(session, printer),
        watching_paused_until=printer.paused_until if printer and printer.paused else None,
        headline=seen[headline.id] if headline else None,
        progress_pct=_progress(session, printer, headline),
        last_known=None if printer is None else _last_readings(printer),
        error_code=None if printer is None else _error_code(printer),
        last_end=end_view(last) if last and last.state != AttemptState.RUNNING else None,
        needs_you=len(waiting),
        needs_you_print=seen[only_one.id] if only_one else None,
        needs_you_spools=_open_spools(session, only_one),
        next_in_plan=_next_in_plan(session) if state in _NOTHING_PRINTS else None,
        earlier=[seen[one.id] for one in earlier],
    )


def _next_in_plan(session: Session) -> PlannedPrintOut | None:
    found = plan().next_planned(session)

    return None if found is None else PlannedPrintOut.model_validate(found)


def _result_open() -> ColumnElement[bool]:
    # Known results with an open allocation are in optional stock review.
    return or_(Attempt.owner_result.is_(None), Attempt.owner_result == OwnerResult.UNKNOWN)


def _still_needs_you(session: Session, headline: Attempt | None) -> Sequence[Attempt]:
    """Every print that waits, except the one of which the form is open on the page itself."""
    query = to_confirm().where(_result_open()).order_by(*NEWEST_FIRST)

    if headline is not None and headline.form_folded_at is None:
        query = query.where(Attempt.id != headline.id)

    return session.scalars(query).all()


def _earlier(session: Session) -> Sequence[Attempt]:
    """Prints that are done. One that needs the owner stands in the note above them."""
    waiting = to_confirm().where(_result_open()).with_only_columns(Attempt.id)

    return session.scalars(
        select(Attempt)
        .where(is_shown(), Attempt.id.not_in(waiting))
        .order_by(*NEWEST_FIRST)
        .limit(_EARLIER_PRINTS)
    ).all()


def _open_spools(session: Session, attempt: Attempt | None) -> list[SpoolRef]:
    """Of a confirmed print, the spools of which the grams are still open."""
    if attempt is None or not attempt.usage_confirmed:
        return []

    open_ids = [
        line.spool_id
        for line in as_usage(attempt.usage_lines)
        if line.grams is None and line.spool_id is not None
    ]

    if not open_ids:
        return []

    return [spool_ref(stock) for stock in spools.list_stock(session, open_ids)]


def _progress(session: Session, printer: Printer | None, headline: Attempt | None) -> float | None:
    """How far it is now, or how far it came. Unknown without a fresh status."""
    if printer is None or headline is None or headline.observed_job_id is None:
        return None

    if headline.state != AttemptState.RUNNING:
        return session.get_one(Job, headline.observed_job_id).last_progress_pct

    reading = _fresh(printer, "progress")

    return None if reading is None else float(reading)


def _error_code(printer: Printer) -> str | None:
    code = _fresh(printer, "error_code")

    return None if code is None else str(code)


def _fresh(printer: Printer, name: str) -> Any:
    reading = signals.read_signal(
        printer, name, signals.printer_now(printer), get_printer_settings(), supported=True
    )

    return reading.value if reading.state is SignalState.FRESH else None


def _last_readings(printer: Printer) -> LastReadings | None:
    """What was last received, for beside a status that is lost. None while the status is fresh."""
    received_at = signals.last_received_at(printer, "status")

    if received_at is None or _fresh(printer, "status") is not None:
        return None

    def value(name: str) -> Any:
        entry = printer.signals.get(name) or {}

        return None if entry.get("reported") == SignalState.UNKNOWN else entry.get("value")

    remaining_s = value("remaining")
    finish_from = signals.last_received_at(printer, "remaining")
    channels = value("channels") or ()

    return LastReadings(
        received_at=received_at,
        progress_pct=value("progress"),
        finish_at=None
        if remaining_s is None or finish_from is None
        else finish_from + timedelta(seconds=remaining_s),
        nozzle_c=value("nozzle"),
        bed_c=value("bed"),
        active_channel=next((one["channel"] for one in channels if one.get("active")), None),
    )
