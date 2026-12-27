"""Observed jobs and attempts: identity, gaps, outages and failures (H45, H46, H50)."""

import logging
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.alerts.contracts import AlertCategory
from filamentry.printer import filament_use, registry, tracking
from filamentry.printer.contracts import (
    AttemptState,
    PrinterObservation,
    PrinterObserver,
    PrinterStatus,
)
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, WeighedWhen
from tests.filament_scene import Scene, at, enclosure_scene, follow
from tests.test_printer_support import (
    Bench,
    Others,
    ScriptedPrinter,
    attempts_of,
    bench,
    incidents_of,
    look,
    others,
    picture,
    printer_settings,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]


def _states(factory: sessionmaker[Session]) -> list[str]:
    return [attempt.state for attempt in attempts_of(factory)]


def _printer_row(bench: Bench) -> Printer:
    with bench.factory() as session:
        return session.scalars(select(Printer)).one()


def test_pause_and_gap_keep_one_attempt_until_the_printer_reports_the_end(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0, progress=0.5))
    bench.see(look(10, PrinterStatus.PAUSED, progress=20))
    bench.see(look(200, None))
    bench.see(look(400, PrinterStatus.FINISHED, progress=100))

    (attempt,) = attempts_of(bench.factory)
    assert attempt.state == AttemptState.SUCCEEDED
    assert (attempt.ended_after, attempt.ended_by) == (
        look(10).observed_at,
        look(400).observed_at,
    )
    # Nobody saw the end, so how long it took is not known.
    assert attempt.elapsed_s is None


def test_a_duration_is_not_made_up_after_a_long_gap(bench: Bench, others: Others) -> None:
    bench.see(look(0, progress=0.5))
    # The worker was off; the end is only noticed eight hours later.
    bench.see(look(8 * 3600, PrinterStatus.FINISHED, progress=100))

    (attempt,) = attempts_of(bench.factory)
    assert attempt.state == AttemptState.SUCCEEDED and attempt.elapsed_s is None


def test_a_print_joined_late_has_no_duration(bench: Bench, others: Others) -> None:
    bench.see(look(0, progress=40))
    bench.see(look(10, PrinterStatus.FINISHED, progress=100))

    (attempt,) = attempts_of(bench.factory)
    assert attempt.joined_late and attempt.elapsed_s is None


def test_a_failed_round_is_not_a_contact(bench: Bench, others: Others) -> None:
    bench.see(look(0))
    contact = _printer_row(bench).last_contact_at
    bench.see(httpx.ConnectError("no route"))
    assert _printer_row(bench).last_contact_at == contact

    # An answer the app cannot read still shows that the printer is there.
    bench.see(ValueError("garbage"))
    assert _printer_row(bench).last_contact_at != contact


def test_lost_telemetry_does_not_slow_the_camera(bench: Bench, others: Others) -> None:
    bench.see(httpx.ConnectError("no route"), picture(0, "one"))
    bench.printer.next_look = look(10)

    # No reset of the back-off here: telemetry is waiting, the camera is not.
    for seconds in (2, 4):
        bench.printer.next_frame = picture(seconds, f"frame {seconds}")
        bench.loop.run(bench.factory)

    printer = _printer_row(bench)
    assert printer.consecutive_failures == 1 and printer.last_observed_at is None
    assert printer.frame_key == "frame 4"
    assert printer.diagnostics == ["The printer could not be reached."]


def test_one_printer_in_trouble_does_not_stop_the_others(
    bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = ScriptedPrinter(next_look=look(0, job="broken"))
    bench.printer.next_look = look(0)
    specs = [
        registry.PrinterSpec("broken", broken.describe(), lambda state: broken),
        registry.PrinterSpec("scripted", bench.printer.describe(), lambda state: bench.printer),
    ]
    monkeypatch.setattr(registry, "PROVIDERS", (lambda *_: specs,))
    track = tracking.track

    def fail_for_broken(
        session: Session,
        printer: Printer,
        observation: PrinterObservation,
        *,
        had_contact: bool,
        last_look_at: datetime | None = None,
    ) -> Attempt | None:
        if printer.key == "broken":
            raise RuntimeError("synthetic")

        return track(
            session, printer, observation, had_contact=had_contact, last_look_at=last_look_at
        )

    monkeypatch.setattr(tracking, "track", fail_for_broken)
    bench.loop.run(bench.factory)

    with bench.factory() as session:
        rows = {row.key: row for row in session.scalars(select(Printer))}

    assert rows["scripted"].last_observed_at == look(0).observed_at
    assert rows["broken"].last_error == "Storing what the printer reported failed."


def test_an_end_that_was_not_seen_stays_unknown(bench: Bench, others: Others) -> None:
    bench.see(look(0))
    bench.see(look(300, None))
    bench.see(look(900, PrinterStatus.IDLE, progress=None))

    (attempt,) = attempts_of(bench.factory)
    assert attempt.state == AttemptState.ENDED_UNKNOWN
    assert attempt.elapsed_s is None
    assert (attempt.ended_after, attempt.ended_by) == (look(0).observed_at, look(900).observed_at)


def test_a_cancelled_print_is_not_a_failed_one(bench: Bench, others: Others) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.CANCELLED))

    assert _states(bench.factory) == [AttemptState.CANCELLED]
    assert incidents_of(bench.factory, AlertCategory.PRINTER_FAILURE) == []


@pytest.mark.parametrize("status", [PrinterStatus.FINISHED, PrinterStatus.UNKNOWN])
def test_nothing_is_invented_for_a_print_never_seen(
    bench: Bench, others: Others, status: PrinterStatus
) -> None:
    bench.see(look(0, status))

    assert attempts_of(bench.factory) == []


def test_repeats_and_late_observations_change_nothing(bench: Bench, others: Others) -> None:
    bench.see(look(100))
    bench.see(look(100))
    bench.see(look(50, PrinterStatus.FAILED))

    assert _states(bench.factory) == [AttemptState.RUNNING]


def test_a_following_job_without_idle_ends_the_first_as_unknown(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0, job="a", progress=50))
    bench.see(look(10, job="b", progress=1))

    assert _states(bench.factory) == [AttemptState.ENDED_UNKNOWN, AttemptState.RUNNING]


def test_a_job_without_id_that_starts_again_is_a_possible_duplicate(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0, job=None, progress=30, remaining=2500))
    bench.see(look(10, job=None, progress=31, remaining=2490))
    bench.see(look(20, job=None, progress=0.5, remaining=3590))

    first, second = attempts_of(bench.factory)
    assert not first.possible_duplicate and first.joined_late
    assert second.possible_duplicate and second.state == AttemptState.RUNNING


def test_one_open_incident_per_outage_until_good_data_returns(bench: Bench, others: Others) -> None:
    bench.see(look(0))

    for seconds in (60, 130, 140):
        bench.see(look(seconds, None))

    # A short return does not end the outage.
    bench.see(look(150))
    bench.see(look(160, None))
    (incident,) = incidents_of(bench.factory, AlertCategory.TELEMETRY_INTERRUPTED)
    assert incident.resolved_at is None

    bench.see(look(170))
    bench.see(look(235))
    (incident,) = incidents_of(bench.factory, AlertCategory.TELEMETRY_INTERRUPTED)
    assert incident.resolved_at == look(235).observed_at
    assert _states(bench.factory) == [AttemptState.RUNNING]


def test_a_failed_connection_names_no_address(
    bench: Bench, others: Others, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    bench.see(httpx.ConnectError("refused by http://10.0.0.7/?code=SECRET"))

    with bench.factory() as session:
        printer = session.scalars(select(Printer)).one()

    assert printer.last_error == "The printer could not be reached."
    assert "SECRET" not in caplog.text + str(printer.diagnostics)

    bench.see(look(0))

    with bench.factory() as session:
        assert session.scalars(select(Printer)).one().reconnect_count == 1


def test_a_provider_that_cannot_connect_is_reported_without_its_text(
    session_factory: sessionmaker[Session],
    bench: Bench,
    others: Others,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(state: dict[str, Any]) -> PrinterObserver:
        raise httpx.InvalidURL("http://10.0.0.7:bad")

    spec = registry.PrinterSpec("broken", bench.printer.describe(), refuse)
    monkeypatch.setattr(registry, "PROVIDERS", (lambda *_: [spec],))
    bench.loop.run(session_factory)

    with session_factory() as session:
        printer = session.scalars(select(Printer)).one()

    assert printer.last_error == "Observing the printer failed."


def test_a_spool_weighed_after_it_ended_is_held_from_the_first_look_that_sees_it_print(
    scene: Scene,
) -> None:
    """The watching was paused for a moment, so nobody could tell whether it still printed. The gap
    is too short to count as lost contact, and the report of every minute is still to come."""
    clip = scene.start_print("Clip", 1, started="18:01", seen="18:16")
    weighed = NewReading(
        gross_g=Decimal(388),
        measured_at=at("18:16") + timedelta(seconds=5),
        when=WeighedWhen.AFTER_END,
        during_attempt_id=clip.id,
    )
    spools.record_reading(scene.session, OWNER, scene.spools["Black A"], weighed)
    assert scene.free("Black A").new_plates_g == 14

    _look(scene, seconds=10)

    assert scene.free("Black A").new_plates_g == 0
    assert scene.free("Black A").is_upper_bound


def test_a_look_that_sees_nothing_new_tells_nothing(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A look comes every few seconds, and a report can lock spools."""
    clip = scene.start_print("Clip", 1, started="18:01", seen="18:16")
    weighed = NewReading(
        gross_g=Decimal(388),
        measured_at=at("18:16") + timedelta(seconds=5),
        when=WeighedWhen.AFTER_END,
        during_attempt_id=clip.id,
    )
    spools.record_reading(scene.session, OWNER, scene.spools["Black A"], weighed)
    _look(scene, seconds=10)
    told: list[UUID] = []
    monkeypatch.setattr(filament_use, "report", lambda session, attempt: told.append(attempt.id))

    _look(scene, seconds=12)

    assert told == []


def _look(scene: Scene, *, seconds: int) -> None:
    """A status with the print still going on, after 18:16."""
    [job] = scene.session.scalars(select(Job)).all()
    seen_at = at("18:16") + timedelta(seconds=seconds)
    observation = look(0, job=job.external_id, label=job.label).model_copy(
        update={"observed_at": seen_at}
    )
    tracking.track(
        scene.session, scene.printer, observation, had_contact=True, last_look_at=job.last_seen_at
    )
    scene.session.flush()


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)

    return enclosure_scene(session)
