"""An outage that spans a stop of Filamentry, and a server clock that goes back (N2, m5)."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.alerts.contracts import AlertCategory
from filamentry.alerts.models import Incident, Period, PrinterLook
from filamentry.printer import service as printers
from filamentry.printer.alerting import CLOCK_WENT_BACK
from filamentry.printer.models import Printer
from tests.test_alerts_support import close_by_owner
from tests.test_printer_support import (
    START,
    Bench,
    Others,
    bench,
    incidents_of,
    look,
    others,
    printer_settings,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]

STATUS = AlertCategory.TELEMETRY_INTERRUPTED
NO_ANSWER = httpx.ConnectError("synthetic")


@pytest.fixture(autouse=True)
def other_modules(others: Others) -> Others:
    return others


def _is_off_for(bench: Bench, seconds: float) -> None:
    """As if Filamentry looked for the last time that much longer ago."""
    with bench.factory.begin() as session:
        for last_look in session.scalars(select(PrinterLook)):
            last_look.looked_at -= timedelta(seconds=seconds)


def _outage(bench: Bench) -> Incident:
    (outage,) = incidents_of(bench.factory, STATUS)

    return outage


def _periods(bench: Bench) -> list[tuple[float, float | None]]:
    """Start and end of each period of the status alert, in seconds after the first look."""
    outage_id = _outage(bench).id

    def seconds(at: datetime | None) -> float | None:
        return None if at is None else (at - START).total_seconds()

    with bench.factory() as session:
        rows = session.scalars(
            select(Period).where(Period.incident_id == outage_id).order_by(Period.started_at)
        ).all()

        return [((row.started_at - START).total_seconds(), seconds(row.ended_at)) for row in rows]


def _said_when_back(bench: Bench) -> str:
    with bench.factory() as session:
        entry = session.scalars(
            select(ActivityRecord).where(ActivityRecord.action == "alert.closed")
        ).one()

        return entry.summary


def _good_minute_from(bench: Bench, seconds: int) -> None:
    for later in (0, 30, 61):
        bench.see(look(seconds + later))


def _not_watched_s(outage: Incident) -> list[int]:
    gaps: list[dict[str, Any]] = outage.evidence["not_watched"]

    return [
        round(
            (
                datetime.fromisoformat(gap["until"]) - datetime.fromisoformat(gap["from"])
            ).total_seconds()
        )
        for gap in gaps
    ]


def test_a_return_seen_before_filamentry_stopped_stays_the_end_of_the_outage(bench: Bench) -> None:
    bench.see(look(0))
    bench.see(look(200, None))
    bench.see(look(210))
    _is_off_for(bench, 3600)

    _good_minute_from(bench, 3810)

    assert _outage(bench).resolved_at == START + timedelta(seconds=3871)
    assert _periods(bench) == [(0, 210)]
    # The time off came after the end, so nothing is left out of the duration.
    assert "There was none for 4 minutes, from" in _said_when_back(bench)
    assert "wasn't running" not in _said_when_back(bench)


@pytest.mark.parametrize("unanswered_looks", [1, 3])
def test_a_return_seen_before_the_stop_survives_a_first_look_without_an_answer(
    bench: Bench, unanswered_looks: int
) -> None:
    bench.see(look(0))
    bench.see(look(200, None))
    bench.see(look(210))
    _is_off_for(bench, 3600)

    for number in range(unanswered_looks):
        bench.see(look(3810 + 2 * number, None))

    _good_minute_from(bench, 3820)

    assert _outage(bench).resolved_at is not None
    assert _periods(bench) == [(0, 210)]


def test_time_off_during_an_outage_is_left_out_of_its_duration_and_named(bench: Bench) -> None:
    bench.see(look(0))
    bench.see(look(600, None))
    _is_off_for(bench, 3600)

    _good_minute_from(bench, 4200)

    outage = _outage(bench)
    assert outage.resolved_at is not None
    assert _periods(bench) == [(0, 4200)]
    # The next look was planned a few seconds after the last one.
    assert _not_watched_s(outage) == [pytest.approx(3600, abs=5)]
    said = _said_when_back(bench)
    assert "There was none for 10 minutes, from 18:00 to 19:10." in said
    assert "Filamentry wasn't running from 18:10 to 19:10, not counted." in said


def test_the_time_off_stays_known_when_the_status_is_lost_again(bench: Bench) -> None:
    bench.see(look(0))
    bench.see(look(200, None))
    _is_off_for(bench, 600)
    bench.see(look(800))
    bench.see(look(810, None))
    bench.see(look(900, None))

    assert [start for start, _ in _periods(bench)] == [0, 800]
    assert len(_not_watched_s(_outage(bench))) == 1


def test_a_short_loss_after_the_restart_counts_from_the_last_return(bench: Bench) -> None:
    bench.see(look(0))
    bench.see(look(200, None))
    _is_off_for(bench, 600)
    bench.see(look(800, None))

    _good_minute_from(bench, 830)

    assert _periods(bench) == [(0, 830)]


def test_time_the_owner_paused_the_watching_is_not_time_filamentry_was_off(bench: Bench) -> None:
    bench.see(look(0))
    bench.see(look(200, None))

    with bench.factory.begin() as session:
        close_by_owner(session, _outage(bench).id)
        printer_id: UUID = session.scalars(select(Printer.id)).one()

        for paused in (True, False):
            printers.set_monitoring(session, OWNER, printer_id, paused=paused)

    _is_off_for(bench, 3600)
    bench.see(look(3800))

    assert "not_watched" not in _outage(bench).evidence


def test_a_server_clock_that_goes_back_is_named(bench: Bench) -> None:
    def diagnostics() -> list[str]:
        with bench.factory() as session:
            return session.scalars(select(Printer)).one().diagnostics

    bench.see(look(3600))
    bench.see(look(3610))
    assert CLOCK_WENT_BACK not in diagnostics()

    bench.see(look(10))
    assert diagnostics() == [CLOCK_WENT_BACK]

    bench.see(look(3620))
    assert diagnostics() == []
