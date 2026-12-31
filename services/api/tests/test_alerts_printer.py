"""What the printer's readings raise and close: temperature, pause and print ends (I134)."""

from uuid import UUID

import pytest
from sqlalchemy import select

from filamentry.activity.contracts import OWNER
from filamentry.alerts import mutes
from filamentry.alerts.contracts import AlertCategory, AlertKind
from filamentry.alerts.models import Period
from filamentry.core.errors import InvalidInputError
from filamentry.printer import alerting
from filamentry.printer import service as printers
from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.models import Printer
from tests.test_alerts_support import close_by_owner
from tests.test_printer_support import (
    Bench,
    Others,
    attempts_of,
    bench,
    incidents_of,
    look,
    others,
    printer_settings,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]


def _close_the_alert(bench: Bench, category: AlertCategory) -> None:
    (incident,) = incidents_of(bench.factory, category)

    with bench.factory.begin() as session:
        close_by_owner(session, incident.id)


def _printer_ids(bench: Bench) -> list[UUID]:
    with bench.factory() as session:
        return list(session.scalars(select(Printer.id)))


def test_a_nozzle_back_near_its_value_closes_after_a_while(bench: Bench, others: Others) -> None:
    for seconds, nozzle in ((0, 230), (10, 200), (20, 228), (45, 229), (70, 229)):
        bench.see(look(seconds, nozzle=nozzle))

    (still_open,) = incidents_of(bench.factory, AlertCategory.TEMPERATURE)
    assert still_open.resolved_at is None

    bench.see(look(85, nozzle=229))

    (closed,) = incidents_of(bench.factory, AlertCategory.TEMPERATURE)
    assert closed.resolved_at is not None


def test_a_pause_the_owner_closed_stays_closed_until_it_printed_again(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.PAUSED))
    _close_the_alert(bench, AlertCategory.NEEDS_ATTENTION)

    bench.see(look(20, PrinterStatus.PAUSED))
    bench.see(look(30, PrinterStatus.PAUSED))

    (paused,) = incidents_of(bench.factory, AlertCategory.NEEDS_ATTENTION)
    assert paused.resolved_at is not None

    bench.see(look(40))
    bench.see(look(50, PrinterStatus.PAUSED))

    assert len(incidents_of(bench.factory, AlertCategory.NEEDS_ATTENTION)) == 2


def test_a_second_drop_does_not_lower_what_counts_as_recovered(
    bench: Bench, others: Others
) -> None:
    for seconds, nozzle in ((0, 230), (10, 200), (20, 170), (30, 195), (100, 195)):
        bench.see(look(seconds, nozzle=nozzle))

    (still_open,) = incidents_of(bench.factory, AlertCategory.TEMPERATURE)
    assert still_open.resolved_at is None
    assert still_open.evidence["before_c"] == 230


def test_noting_the_result_of_a_paused_print_closes_what_only_mattered_while_it_ran(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.PAUSED))
    (attempt,) = attempts_of(bench.factory)

    for _ in range(2):
        with bench.factory.begin() as session:
            alerting.print_result_noted(session, OWNER, attempt)

    (paused,) = incidents_of(bench.factory, AlertCategory.NEEDS_ATTENTION)
    assert paused.resolved_at is not None and paused.closed_by == "problem"


def test_pausing_monitoring_closes_an_outage_without_claiming_it_ended(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(200, None))
    (printer_id,) = _printer_ids(bench)

    with bench.factory.begin() as session:
        printers.set_monitoring(session, OWNER, printer_id, paused=True)

    (outage,) = incidents_of(bench.factory, AlertCategory.TELEMETRY_INTERRUPTED)

    with bench.factory() as session:
        period = session.scalars(select(Period).where(Period.incident_id == outage.id)).one()

    assert outage.closed_by == "monitoring_paused" and period.ended_at is None


def test_muting_until_a_print_that_already_ended_is_refused(bench: Bench, others: Others) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.FINISHED))
    (attempt,) = attempts_of(bench.factory)

    with bench.factory() as session, pytest.raises(InvalidInputError) as refused:
        mutes.set_choice(
            session,
            OWNER,
            AlertKind.NEEDS_ATTENTION,
            muted=True,
            until=None,
            attempt_id=attempt.id,
            version=0,
        )

    assert refused.value.code == "print_already_ended"


def test_a_pause_is_one_alert_that_closes_when_printing_resumes(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.PAUSED))
    bench.see(look(20, PrinterStatus.PAUSED))

    (paused,) = incidents_of(bench.factory, AlertCategory.NEEDS_ATTENTION)
    assert paused.resolved_at is None

    bench.see(look(30))

    (resumed,) = incidents_of(bench.factory, AlertCategory.NEEDS_ATTENTION)
    assert resumed.resolved_at is not None


@pytest.mark.parametrize(
    ("end", "category", "is_new"),
    [
        (PrinterStatus.IDLE, AlertCategory.PRINT_ENDED_UNKNOWN, True),
        (PrinterStatus.CANCELLED, AlertCategory.PRINT_CANCELLED, False),
    ],
)
def test_every_end_leaves_an_alert_and_a_cancel_is_not_a_failure(
    bench: Bench, others: Others, end: PrinterStatus, category: AlertCategory, is_new: bool
) -> None:
    bench.see(look(0))
    bench.see(look(10, end))

    (ended,) = incidents_of(bench.factory, category)
    assert (ended.handled_at is None) is is_new
    assert incidents_of(bench.factory, AlertCategory.PRINTER_FAILURE) == []
