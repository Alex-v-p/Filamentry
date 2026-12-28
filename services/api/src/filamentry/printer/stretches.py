"""Times in which something was different: no status, no picture, a pause, nobody watching.

They are written while they happen and extended while they last, one row each. The caller holds the
printer's row lock and the beginning is part of the key, so a restart, a repeated look or a second
worker adds none. A gap starts at the last good moment. Rows stay when old observations go.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.errors import NotFoundError
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import (
    AttemptState,
    PrinterStatus,
    StretchKind,
    StretchOfPrint,
)
from filamentry.printer.merged_records import merged_into
from filamentry.printer.models import Attempt, Printer, Stretch
from filamentry.printer.print_identity import ACTIVE

type Values = Mapping[str, str | None]

_GAPS = (StretchKind.STATUS_GAP, StretchKind.CAMERA_GAP)


@dataclass(frozen=True)
class Seen:
    """What one look says about the time since the look before it."""

    at: datetime
    # None: this look says nothing about it.
    is_status_good: bool | None
    is_camera_good: bool | None
    # Nothing prints and nobody looks, so no picture is asked for.
    is_camera_idle: bool
    # The last good ones before this look. None: there was none, or it isn't known any more.
    last_status_at: datetime | None
    last_picture_at: datetime | None
    # Before it nobody looked, so nothing was missing then.
    watched_since: datetime
    # Only with a good status.
    status: PrinterStatus | None = None
    error_code: str | None = None


# --- Writing them ---------------------------------------------------------------------------------


def note_look(session: Session, printer: Printer, seen: Seen, settings: PrinterSettings) -> None:
    """Call it for every look that counts, after its print was followed."""
    is_open = _open_ones(session, printer)
    status_limit = timedelta(seconds=settings.telemetry_stale_s)

    if seen.is_status_good is not None:
        _follow_gap(
            session,
            printer,
            is_open,
            StretchKind.STATUS_GAP,
            seen.at,
            is_good=seen.is_status_good,
            # Without any status there is nothing that got lost.
            last_good_at=seen.last_status_at and max(seen.last_status_at, seen.watched_since),
            limit=status_limit,
        )

    if seen.is_camera_good is not None:
        _follow_gap(
            session,
            printer,
            is_open,
            StretchKind.CAMERA_GAP,
            seen.at,
            is_good=seen.is_camera_good,
            last_good_at=seen.last_picture_at or seen.watched_since,
            limit=timedelta(seconds=settings.camera_unavailable_s),
        )

    if seen.is_camera_idle:
        _end(is_open, StretchKind.CAMERA_GAP, seen.at)

    if seen.is_status_good:
        until = _last_certain_moment(printer, seen, status_limit)
        _follow_pause(session, printer, is_open, seen, until)
        _follow_error_code(session, printer, is_open, seen, until)

        if seen.status not in ACTIVE:
            _end(is_open, StretchKind.READING_CHANGE, until)

    session.flush()


def _follow_gap(
    session: Session,
    printer: Printer,
    is_open: dict[StretchKind, Stretch],
    kind: StretchKind,
    at: datetime,
    *,
    is_good: bool,
    last_good_at: datetime | None,
    limit: timedelta,
) -> None:
    if kind in is_open:
        if is_good:
            _end(is_open, kind, at)

        return

    if last_good_at is None or at - last_good_at <= limit:
        return

    # Two good steps of a recording can lie many minutes apart, and nothing was missed in between.
    if is_good and printer.has_recording_clock:
        return

    _begin(session, printer, kind, last_good_at, ended_at=at if is_good else None)


def _last_certain_moment(printer: Printer, seen: Seen, limit: timedelta) -> datetime:
    """Until when something that is over by now certainly lasted. Nobody knows about a gap, or about
    a time in which nobody looked."""
    if printer.has_recording_clock or seen.last_status_at is None:
        return seen.at

    return seen.at if seen.at - seen.last_status_at <= limit else seen.last_status_at


def _follow_pause(
    session: Session,
    printer: Printer,
    is_open: dict[StretchKind, Stretch],
    seen: Seen,
    until: datetime,
) -> None:
    if seen.status in (None, PrinterStatus.UNKNOWN):
        return

    if seen.status != PrinterStatus.PAUSED:
        _end(is_open, StretchKind.PAUSED, until)
    elif StretchKind.PAUSED not in is_open:
        _begin(session, printer, StretchKind.PAUSED, seen.at)


def _follow_error_code(
    session: Session,
    printer: Printer,
    is_open: dict[StretchKind, Stretch],
    seen: Seen,
    until: datetime,
) -> None:
    current = is_open.get(StretchKind.ERROR_CODE)

    if current is not None and current.values.get("code") == seen.error_code:
        return

    _end(is_open, StretchKind.ERROR_CODE, until)

    if seen.error_code is not None:
        code = {"code": seen.error_code}
        _begin(session, printer, StretchKind.ERROR_CODE, seen.at, values=code)


def stop_watching(session: Session, printer: Printer, at: datetime) -> None:
    """The owner paused the monitoring. Until the first look after it, nobody knows anything."""
    # A recording stands still while nobody reads it.
    if printer.has_recording_clock:
        return

    is_open = _open_ones(session, printer)

    for kind in _GAPS:
        _end(is_open, kind, at)

    if StretchKind.NOT_WATCHED not in is_open:
        _begin(session, printer, StretchKind.NOT_WATCHED, at)

    session.flush()


def watch_again(session: Session, printer: Printer, at: datetime) -> None:
    _end(_open_ones(session, printer), StretchKind.NOT_WATCHED, at)
    session.flush()


def was_not_watched(session: Session, printer: Printer, since: datetime, until: datetime) -> None:
    """Filamentry itself didn't run for a while, and only knows that afterwards."""
    is_open = _open_ones(session, printer)

    for kind in _GAPS:
        _end(is_open, kind, since)

    if StretchKind.NOT_WATCHED not in is_open:
        _begin(session, printer, StretchKind.NOT_WATCHED, since, ended_at=until)

    session.flush()


# --- A sudden change ------------------------------------------------------------------------------


def nozzle_dropped(
    session: Session,
    attempt: Attempt,
    at: datetime,
    *,
    before_c: float,
    now_c: float,
    goes_on: bool,
) -> None:
    """``goes_on``: the same drop got deeper."""
    values = {"nozzle_before_c": f"{before_c:g}", "nozzle_now_c": f"{now_c:g}"}
    current = _open_change(session, attempt) if goes_on else None

    if current is not None:
        current.values = {**current.values, **values}
        return

    # The nozzle fell again before it was back for long enough: that is a change of its own.
    nozzle_is_back(session, attempt, at)
    _begin_change(session, attempt, at, values, ended_at=None)


def nozzle_before_drop(session: Session, attempt: Attempt) -> float | None:
    """How warm it was before the drop that still goes on. None: there is no such drop."""
    current = _open_change(session, attempt)
    before_c = None if current is None else current.values.get("nozzle_before_c")

    return None if before_c is None else float(before_c)


def nozzle_is_back(session: Session, attempt: Attempt, at: datetime) -> None:
    current = _open_change(session, attempt)

    if current is not None:
        current.ended_at = at


def finish_moved(
    session: Session, attempt: Attempt, at: datetime, *, before_at: datetime, now_at: datetime
) -> None:
    """One moment. Together with a drop of the nozzle at that moment it is one change."""
    values = {"finish_before_at": before_at.isoformat(), "finish_now_at": now_at.isoformat()}
    _begin_change(session, attempt, at, values, ended_at=at)


def _open_change(session: Session, attempt: Attempt) -> Stretch | None:
    return session.scalars(
        select(Stretch).where(
            Stretch.attempt_id == attempt.id,
            Stretch.kind == StretchKind.READING_CHANGE,
            Stretch.ended_at.is_(None),
        )
    ).first()


def _begin_change(
    session: Session, attempt: Attempt, at: datetime, values: Values, *, ended_at: datetime | None
) -> None:
    session.flush()
    added = insert(Stretch).values(
        printer_id=attempt.printer_id,
        attempt_id=attempt.id,
        kind=StretchKind.READING_CHANGE,
        began_at=at,
        ended_at=ended_at,
        values=dict(values),
    )
    session.execute(
        added.on_conflict_do_update(
            index_elements=[Stretch.printer_id, Stretch.kind, Stretch.began_at],
            set_={"values": Stretch.values.op("||")(added.excluded["values"])},
        )
    )


# --- Rows -----------------------------------------------------------------------------------------


def _open_ones(session: Session, printer: Printer) -> dict[StretchKind, Stretch]:
    rows = session.scalars(
        select(Stretch)
        .where(Stretch.printer_id == printer.id, Stretch.ended_at.is_(None))
        .order_by(Stretch.began_at)
    )

    return {StretchKind(row.kind): row for row in rows}


def _end(is_open: dict[StretchKind, Stretch], kind: StretchKind, at: datetime) -> None:
    row = is_open.pop(kind, None)

    if row is not None:
        row.ended_at = max(at, row.began_at)


def _begin(
    session: Session,
    printer: Printer,
    kind: StretchKind,
    began_at: datetime,
    *,
    ended_at: datetime | None = None,
    values: Values | None = None,
) -> None:
    session.execute(
        insert(Stretch)
        .values(
            printer_id=printer.id,
            attempt_id=_print_at(session, printer, began_at),
            kind=kind,
            began_at=began_at,
            ended_at=ended_at,
            values=dict(values or {}),
        )
        .on_conflict_do_nothing(index_elements=[Stretch.printer_id, Stretch.kind, Stretch.began_at])
    )


def _print_at(session: Session, printer: Printer, at: datetime) -> UUID | None:
    """The print that ran then, possibly up to an end that nobody saw."""
    return session.scalar(
        select(Attempt.id)
        .where(
            Attempt.printer_id == printer.id,
            Attempt.observed_job_id.is_not(None),
            Attempt.merged_into_id.is_(None),
            Attempt.started_at <= at,
            or_(Attempt.state == AttemptState.RUNNING, Attempt.ended_by > at),
        )
        .order_by(Attempt.started_at.desc())
        .limit(1)
    )


# --- Reading them ---------------------------------------------------------------------------------


def stretches_of(session: Session, attempt_id: UUID) -> tuple[StretchOfPrint, ...]:
    """Everything during this print, in order, those of the records merged into it included."""
    rows, _ = page_of(session, attempt_id, limit=None, offset=0)

    return rows


def page_of(
    session: Session, attempt_id: UUID, *, limit: int | None, offset: int
) -> tuple[tuple[StretchOfPrint, ...], int]:
    attempt = session.get(Attempt, attempt_id)

    if attempt is None:
        raise NotFoundError("This print does not exist.")

    record_ids = [attempt.id, *(one.id for one in merged_into(session, attempt.id))]
    of_print = Stretch.attempt_id.in_(record_ids)
    total = session.scalar(select(func.count(Stretch.id)).where(of_print)) or 0
    rows = session.scalars(
        select(Stretch)
        .where(of_print)
        .order_by(Stretch.began_at, Stretch.id)
        .limit(limit)
        .offset(offset)
    )
    is_running = attempt.state == AttemptState.RUNNING
    print_ended_at = None if is_running else attempt.ended_by

    return tuple(_as_seen_in(row, print_ended_at) for row in rows), total


def _as_seen_in(row: Stretch, print_ended_at: datetime | None) -> StretchOfPrint:
    """What lasts longer than the print is cut off at its end."""
    ends = [one for one in (row.ended_at, print_ended_at) if one is not None]

    return StretchOfPrint(
        id=row.id,
        kind=StretchKind(row.kind),
        began_at=row.began_at,
        ended_at=min(ends, default=None),
        values=dict(row.values),
    )


def lost_since(session: Session, printer: Printer, kind: StretchKind, since: datetime) -> int:
    """How many times it was lost, the present one included."""
    return (
        session.scalar(
            select(func.count(Stretch.id)).where(
                Stretch.printer_id == printer.id, Stretch.kind == kind, Stretch.began_at >= since
            )
        )
        or 0
    )
