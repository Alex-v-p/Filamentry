"""Pausing the monitoring, a creeping finish, gaps and restarts (I409, I410, I411)."""

from datetime import datetime, timedelta
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from filamentry.activity.contracts import OWNER
from filamentry.alerts import inbox
from filamentry.alerts.contracts import AlertCategory
from filamentry.alerts.models import Incident, Period, PrinterLook
from filamentry.core.clock import utc_now
from filamentry.printer import service as printers
from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.models import Printer
from tests.test_printer_support import (
    START,
    Bench,
    Others,
    bench,
    incidents_of,
    look,
    others,
    picture,
    printer_settings,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]

NEEDS_YOU = AlertCategory.NEEDS_ATTENTION
TEMPERATURE = AlertCategory.TEMPERATURE
FINISH = AlertCategory.FINISH_SHIFTED
STATUS = AlertCategory.TELEMETRY_INTERRUPTED
CAMERA = AlertCategory.CAMERA_INTERRUPTED

NO_ANSWER = httpx.ConnectError("synthetic")


@pytest.fixture(autouse=True)
def other_modules(others: Others) -> Others:
    return others


def _set_monitoring(bench: Bench, *, paused: bool) -> None:
    with bench.factory.begin() as session:
        printer_id = session.scalars(select(Printer.id)).one()
        printers.set_monitoring(session, OWNER, printer_id, paused=paused)


def _periods(bench: Bench, incident_id: UUID) -> list[tuple[datetime, datetime | None]]:
    with bench.factory() as session:
        rows = session.scalars(
            select(Period).where(Period.incident_id == incident_id).order_by(Period.started_at)
        )

        return [(row.started_at, row.ended_at) for row in rows]


def _close_by_owner(bench: Bench, incident: Incident) -> None:
    with bench.factory.begin() as session:
        inbox.close(session, OWNER, incident.id)


def _time_passes(bench: Bench, seconds: float) -> None:
    """As if the last look was that much longer ago, on every clock the app keeps."""
    earlier = timedelta(seconds=seconds)

    with bench.factory.begin() as session:
        for printer in session.scalars(select(Printer)):
            if printer.clock_wall_at is not None:
                printer.clock_wall_at -= earlier

        for last_look in session.scalars(select(PrinterLook)):
            last_look.looked_at -= earlier


def _keeps_failing(bench: Bench, seconds: int) -> None:
    """A look every 10 seconds, and none of them gets an answer."""
    for _ in range(seconds // 10):
        _time_passes(bench, 10)
        bench.see(NO_ANSWER)


def _finishes(bench: Bench, *finishes: tuple[int, int]) -> None:
    """Looks at these seconds, each expecting the finish at the second number."""
    for seconds, finish in finishes:
        bench.see(look(seconds, remaining=finish - seconds))


# ── Pausing the monitoring (I409) ───────────────────────────────────────────────────────────────


def test_pausing_monitoring_closes_a_pause_and_a_temperature_without_an_end(bench: Bench) -> None:
    bench.see(look(0, nozzle=230))
    bench.see(look(10, nozzle=190))
    bench.see(look(20, PrinterStatus.PAUSED, nozzle=190))

    _set_monitoring(bench, paused=True)

    for category in (NEEDS_YOU, TEMPERATURE):
        (closed,) = incidents_of(bench.factory, category)
        ((_, ended_at),) = _periods(bench, closed.id)

        assert closed.resolved_at is not None and closed.closed_by == "monitoring_paused"
        assert ended_at is None


def test_a_printer_still_paused_after_the_monitoring_resumed_needs_the_owner_again(
    bench: Bench,
) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.PAUSED))
    _set_monitoring(bench, paused=True)
    _set_monitoring(bench, paused=False)

    bench.see(look(60, PrinterStatus.PAUSED))
    bench.see(look(70, PrinterStatus.PAUSED))

    (paused,) = incidents_of(bench.factory, NEEDS_YOU)
    assert paused.resolved_at is None and paused.handled_at is None
    assert len(_periods(bench, paused.id)) == 2


def test_a_pause_the_owner_closed_stays_closed_after_the_monitoring_was_paused(
    bench: Bench,
) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.PAUSED))
    (incident,) = incidents_of(bench.factory, NEEDS_YOU)
    _close_by_owner(bench, incident)
    _set_monitoring(bench, paused=True)
    _set_monitoring(bench, paused=False)

    bench.see(look(60, PrinterStatus.PAUSED))

    (incident,) = incidents_of(bench.factory, NEEDS_YOU)
    assert incident.closed_by == "owner"


def test_an_outage_the_owner_closed_can_come_back_after_monitoring_was_paused(
    bench: Bench,
) -> None:
    bench.see(look(0))
    bench.see(look(200, None))
    (outage,) = incidents_of(bench.factory, STATUS)
    _close_by_owner(bench, outage)
    _set_monitoring(bench, paused=True)
    _set_monitoring(bench, paused=False)

    # A minute of good status ends the first one, so a later loss is a new alert.
    for seconds in (300, 330, 361):
        bench.see(look(seconds))

    bench.see(look(600, None))

    assert len(incidents_of(bench.factory, STATUS)) == 2


# ── A finish that moves (I410, D7 criterion 25) ─────────────────────────────────────────────────


def test_a_finish_that_creeps_two_minutes_at_a_time_gives_one_alert(bench: Bench) -> None:
    _finishes(bench, *((10 * step, 3600 + 120 * step) for step in range(5)))
    assert incidents_of(bench.factory, FINISH) == []

    _finishes(bench, (50, 4200))

    (moved,) = incidents_of(bench.factory, FINISH)
    assert moved.evidence["shift_s"] == 600


def test_a_finish_going_to_and_fro_within_ten_minutes_gives_none(bench: Bench) -> None:
    _finishes(bench, (0, 3600), (10, 4140), (20, 3600), (30, 3060), (40, 3600))

    assert incidents_of(bench.factory, FINISH) == []


def test_a_finish_that_moves_back_updates_the_same_alert(bench: Bench) -> None:
    _finishes(bench, (0, 3600), (10, 4500), (20, 3850))

    (moved,) = incidents_of(bench.factory, FINISH)
    assert moved.evidence["shift_s"] == -650
    assert moved.evidence["finish_at"] == (START + timedelta(seconds=3850)).isoformat()


def test_the_reference_of_a_finish_survives_a_gap_and_a_pause(bench: Bench) -> None:
    _finishes(bench, (0, 3600))
    bench.see(look(10, PrinterStatus.PAUSED, remaining=9000))
    bench.see(NO_ANSWER)
    assert incidents_of(bench.factory, FINISH) == []

    _finishes(bench, (400, 4300))

    (moved,) = incidents_of(bench.factory, FINISH)
    assert moved.evidence["shift_s"] == 700


def test_another_print_is_not_compared_with_the_one_before(bench: Bench) -> None:
    bench.see(look(0, job="first", nozzle=260, remaining=3600))
    bench.see(look(10, job="second", nozzle=210, remaining=9000))

    assert incidents_of(bench.factory, FINISH) == []
    assert incidents_of(bench.factory, TEMPERATURE) == []


# ── The nozzle is only compared with the status right before it (I410) ──────────────────────────


def test_a_nozzle_from_before_failed_looks_is_not_compared(bench: Bench) -> None:
    bench.see(look(0, nozzle=230))
    bench.see(NO_ANSWER)
    bench.see(look(20, nozzle=190))
    assert incidents_of(bench.factory, TEMPERATURE) == []

    bench.see(look(30, nozzle=160))
    assert len(incidents_of(bench.factory, TEMPERATURE)) == 1


def test_a_nozzle_from_before_unwatched_time_is_not_compared(bench: Bench) -> None:
    bench.see(look(0, nozzle=230))
    bench.see(look(600, nozzle=190))

    assert incidents_of(bench.factory, TEMPERATURE) == []


def test_a_nozzle_from_before_the_monitoring_was_paused_is_not_compared(bench: Bench) -> None:
    bench.see(look(0, nozzle=230))
    _set_monitoring(bench, paused=True)
    _set_monitoring(bench, paused=False)
    bench.see(look(20, nozzle=190))

    assert incidents_of(bench.factory, TEMPERATURE) == []


def test_a_gap_starts_the_wait_for_a_normal_temperature_again(bench: Bench) -> None:
    for seconds, nozzle in ((0, 230), (10, 190), (20, 228)):
        bench.see(look(seconds, nozzle=nozzle))

    bench.see(NO_ANSWER)
    bench.see(look(100, nozzle=228))

    (still_open,) = incidents_of(bench.factory, TEMPERATURE)
    assert still_open.resolved_at is None


def test_a_further_drop_leaves_a_temperature_the_owner_closed_closed(bench: Bench) -> None:
    bench.see(look(0, nozzle=230))
    bench.see(look(10, nozzle=200))
    (dropped,) = incidents_of(bench.factory, TEMPERATURE)
    _close_by_owner(bench, dropped)

    bench.see(look(20, nozzle=170))
    (dropped,) = incidents_of(bench.factory, TEMPERATURE)
    assert dropped.closed_by == "owner"

    # Back at its value, so the next drop is another one.
    bench.see(look(30, nozzle=229))
    bench.see(look(40, nozzle=190))
    assert len(incidents_of(bench.factory, TEMPERATURE)) == 2


# ── Time in which Filamentry itself was off (I411) ──────────────────────────────────────────────


def test_time_filamentry_was_off_is_never_part_of_an_outage(bench: Bench) -> None:
    bench.see(look(0))
    _time_passes(bench, 8 * 3600)

    bench.see(NO_ANSWER)
    assert incidents_of(bench.factory, STATUS) == []
    assert incidents_of(bench.factory, CAMERA) == []

    # Watching began again, and so did the two minutes.
    _keeps_failing(bench, 110)
    assert incidents_of(bench.factory, STATUS) == []

    _keeps_failing(bench, 20)

    (outage,) = incidents_of(bench.factory, STATUS)
    assert outage.started_at >= START + timedelta(hours=8)


def test_an_outage_open_across_a_restart_needs_a_new_minute_of_good_status(bench: Bench) -> None:
    bench.see(look(0))
    bench.see(look(200, None))
    bench.see(look(210))
    _time_passes(bench, 3600)

    # One good look before and one after the restart are not a minute of good status.
    bench.see(look(3810))
    (outage,) = incidents_of(bench.factory, STATUS)
    assert outage.resolved_at is None

    for seconds in (3840, 3871):
        bench.see(look(seconds))

    (outage,) = incidents_of(bench.factory, STATUS)
    assert outage.resolved_at is not None


def test_failing_looks_without_a_restart_still_open_an_outage_since_the_last_good_one(
    bench: Bench,
) -> None:
    bench.see(look(0), picture(0, "a"))
    _keeps_failing(bench, 130)

    for category in (STATUS, CAMERA):
        (outage,) = incidents_of(bench.factory, category)
        assert outage.started_at == START


@pytest.mark.parametrize("stopped_s", [40, 60, 75, 90])
def test_a_short_stop_is_not_part_of_an_outage_either(bench: Bench, stopped_s: int) -> None:
    bench.see(look(0), picture(0, "a"))
    _time_passes(bench, stopped_s)
    bench.see(NO_ANSWER)
    _keeps_failing(bench, 50)

    assert incidents_of(bench.factory, CAMERA) == []

    _keeps_failing(bench, 60)
    assert incidents_of(bench.factory, STATUS) == []

    _keeps_failing(bench, 20)

    for category in (STATUS, CAMERA):
        (outage,) = incidents_of(bench.factory, category)
        assert outage.started_at >= START + timedelta(seconds=stopped_s)


def test_a_stop_while_the_looks_were_failing_starts_the_wait_again(bench: Bench) -> None:
    bench.see(look(0))
    _keeps_failing(bench, 50)

    # The next look was planned within half a minute.
    _time_passes(bench, 80)
    bench.see(NO_ANSWER)

    assert incidents_of(bench.factory, STATUS) == []


def test_the_growing_wait_between_failing_looks_is_not_a_stop(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_camera_either() -> None:
        raise NO_ANSWER

    bench.see(look(0))
    monkeypatch.setattr(bench.printer, "fetch_frame", no_camera_either)
    _keeps_failing(bench, 50)

    # As long as the loop itself waits after so many failures.
    for _ in range(2):
        with bench.factory() as session:
            retry_after = session.scalars(select(Printer.retry_after)).one()

        assert retry_after is not None
        _time_passes(bench, (retry_after - utc_now()).total_seconds())
        bench.see(NO_ANSWER)

    (outage,) = incidents_of(bench.factory, STATUS)
    assert outage.started_at == START


def test_a_provider_that_waits_after_a_refusal_is_still_watched(bench: Bench) -> None:
    """In between it repeats its answer, which is not a new look."""
    bench.see(look(0))

    for seconds in (10, 70, 130):
        _time_passes(bench, 60 if seconds > 10 else 10)
        bench.see(look(seconds, None))

    (outage,) = incidents_of(bench.factory, STATUS)
    assert outage.started_at == START
