"""A text file about the connection, for whoever helps with it: the last 24 hours, at most 5 MB.

It is built from the fields named here and nothing else, so what is added to a table later never
ends up in it. No address, access code, serial number, name of a print, model or picture, and no
text of the printer itself, because that could hold any of those.
"""

import re
from collections.abc import Iterable, Iterator
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone
from filamentry.printer import connection, service, signals
from filamentry.printer.contracts import PrinterStatus, StretchKind
from filamentry.printer.fact_schemas import StreamDetails
from filamentry.printer.models import Observation, Printer, Stretch

_COVERS = timedelta(hours=24)
_MAX_BYTES = 5 * 1024 * 1024

# Codes are numbers. Anything else that a printer sends in their place stays out.
_CODE = re.compile(r"[0-9?/, ]{1,60}")

_UNKNOWN = "-"


def make(session: Session, printer_id: UUID) -> tuple[str, bytes]:
    """The name of the file and what is in it."""
    printer = service.get_printer(session, printer_id)
    now = signals.printer_now(printer)
    day = now.astimezone(local_timezone()).date()

    return f"filamentry-diagnostics-{day.isoformat()}.txt", _limited(_lines(session, printer, now))


def _limited(lines: Iterable[str]) -> bytes:
    written = bytearray()

    for line in lines:
        encoded = f"{line}\n".encode()

        if len(written) + len(encoded) > _MAX_BYTES:
            break

        written += encoded

    return bytes(written)


def _lines(session: Session, printer: Printer, now: datetime) -> Iterator[str]:
    since = now - _COVERS
    found = connection.details(session, printer.id)

    yield "Filamentry diagnostics"
    yield f"Made at: {_moment(now)}"
    yield f"Since: {_moment(since)}"
    yield ""
    yield "Printer"
    yield f"provider: {printer.provider}"
    yield f"recorded demo: {_yes_no(printer.simulated)}"
    yield f"tested on real hardware: {_yes_no(printer.verified_hardware)}"
    yield f"monitoring paused: {_yes_no(printer.paused)}"
    yield f"times connected again: {printer.reconnect_count}"
    yield ""
    yield "What it can tell"

    for ability, state in found.support.items():
        yield f"{ability}: {state}"

    yield from _stream("Status", found.status)

    if found.camera is not None:
        yield from _stream("Camera", found.camera)

    yield ""
    yield "Gaps, pauses, changes and errors, newest first"
    yield "began\tended\tkind\tcode"

    for stretch in _stretches(session, printer, since):
        code = stretch.values.get("code") if stretch.kind == StretchKind.ERROR_CODE else None
        yield "\t".join(
            (
                _moment(stretch.began_at),
                _moment(stretch.ended_at),
                StretchKind(stretch.kind),
                _code(code),
            )
        )

    yield ""
    yield "Status reports, newest first"
    yield "received\tstatus\tcode\tprogress %\tleft s\tnozzle C\tbed C"

    for report in _reports(session, printer, since):
        yield "\t".join(
            (
                _moment(report.observed_at),
                _status(report.status),
                _code(report.raw_status),
                *(
                    _UNKNOWN if number is None else f"{number:g}"
                    for number in (
                        report.progress_pct,
                        report.remaining_s,
                        report.nozzle_c,
                        report.bed_c,
                    )
                ),
            )
        )


def _stream(title: str, stream: StreamDetails) -> Iterator[str]:
    yield ""
    yield title
    yield f"last received: {_moment(stream.last_received_at)}"
    yield f"last answer: {_moment(stream.last_answer_at)}"
    yield f"times lost today: {stream.lost_today}"
    yield f"tries since then: {stream.tries_since}"
    yield f"next try: {_moment(stream.next_try_at)}"
    yield f"unreadable: {stream.unreadable}"
    yield f"problem: {stream.problem or _UNKNOWN}"


def _stretches(session: Session, printer: Printer, since: datetime) -> Iterable[Stretch]:
    return session.scalars(
        select(Stretch)
        .where(
            Stretch.printer_id == printer.id,
            or_(Stretch.ended_at.is_(None), Stretch.ended_at >= since),
        )
        .order_by(Stretch.began_at.desc(), Stretch.id.desc())
    )


def _reports(session: Session, printer: Printer, since: datetime) -> Iterable[Observation]:
    return session.scalars(
        select(Observation)
        .where(Observation.printer_id == printer.id, Observation.observed_at >= since)
        .order_by(Observation.observed_at.desc())
        # A day of looks is tens of thousands of rows.
        .execution_options(yield_per=1000)
    )


# --- One value ------------------------------------------------------------------------------------


def _moment(at: datetime | None) -> str:
    return _UNKNOWN if at is None else at.astimezone(local_timezone()).isoformat(timespec="seconds")


def _yes_no(value: bool) -> str:
    return "yes" if value else "no"


def _status(value: str | None) -> str:
    return value if value in list(PrinterStatus) else _UNKNOWN


def _code(value: str | None) -> str:
    if value is None:
        return _UNKNOWN

    return value if _CODE.fullmatch(value) else "not a number"
