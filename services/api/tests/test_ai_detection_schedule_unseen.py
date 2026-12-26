"""The checked percentage ends at the last printer status when the end was not seen (D7, I414)."""

from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import (
    detection,
    detection_rules,
    detection_schedule,
    detection_status,
    detection_unseen,
    printer_clock,
    service,
)
from filamentry.ai.contracts import SampleStatus
from filamentry.ai.models import DetectionSample
from filamentry.ai.providers.base import TimedOut
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.models import Attempt
from filamentry.printer.observer import Observation
from tests.test_ai_fakes import run_jobs, use_fake_ai
from tests.test_printer_support import (
    START,
    Bench,
    Others,
    bench,
    look,
    others,
    picture,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings", "replay_requests"]

STEP_S = 300


class Watched:
    """An own printer and its detector, with one clock for both. A look every five minutes."""

    def __init__(self, bench: Bench, patch: pytest.MonkeyPatch) -> None:
        self.bench = bench
        self.now = START
        patch.setattr(printer_clock, "now_at", lambda session, printer_id: self.now)
        patch.setattr(printer_clock, "look_time", lambda session, attempt: self.now)
        patch.setattr(detection_schedule, "utc_now", lambda: self.now)
        patch.setattr(detection_status, "utc_now", lambda: self.now)

    def go_to(
        self,
        seconds: int,
        status: PrinterStatus | None = PrinterStatus.PRINTING,
        *,
        remaining: int | None = None,
    ) -> None:
        """The camera works, whatever the printer says."""
        self.now = START + timedelta(seconds=seconds)
        self.bench.see(
            look(seconds, status, remaining=remaining),
            picture(seconds, f'<svg data-scene="clear" id="{seconds}"/>'),
        )
        detection_schedule.schedule_looks(self.bench.factory)
        run_jobs(self.bench.factory, Lane.DETECTION)

    def coverage(self) -> detection_status.Coverage:
        with unit_of_work(self.bench.factory) as session:
            attempt_id = session.scalars(select(Attempt.id).order_by(Attempt.started_at)).first()
            assert attempt_id is not None

            return detection_status.coverage(session, attempt_id)


@pytest.fixture
def watched(bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch) -> Watched:
    use_fake_ai(monkeypatch)

    with unit_of_work(bench.factory) as session:
        controls = service.controls(session)
        controls.detection_enabled = True

    monkeypatch.setattr(detection_rules, "LOOK_INTERVAL_S", STEP_S)

    return Watched(bench, monkeypatch)


def _last_time(coverage: detection_status.Coverage) -> datetime | None:
    return coverage.last_usable_frame_at


def test_checking_stops_an_hour_after_the_expected_end_and_counts_to_the_last_status(
    watched: Watched,
) -> None:
    # Expected to end at 1500 s; the last status is at 600 s.
    for seconds in (0, 300, 600):
        watched.go_to(seconds, remaining=1500 - seconds)

    at_last_status = watched.coverage()

    for seconds in range(900, 5100, STEP_S):
        watched.go_to(seconds, None)

    # Within the hour after the expected end it may be printing: the pictures count for now.
    assert watched.coverage().expected > at_last_status.expected

    for seconds in range(5100, 8100, STEP_S):
        watched.go_to(seconds, None)

    stopped = watched.coverage()

    assert (stopped.checked, stopped.expected) == (at_last_status.checked, at_last_status.expected)
    assert _last_time(stopped) == START + timedelta(seconds=600)
    assert stopped.end_unknown


def test_without_an_expected_end_the_hour_begins_at_the_last_status(watched: Watched) -> None:
    watched.go_to(0)
    watched.go_to(300)
    before = watched.coverage()

    watched.go_to(3900, None)
    assert watched.coverage().expected > before.expected

    watched.go_to(4200, None)
    assert watched.coverage().expected == before.expected


@pytest.mark.parametrize("end", [PrinterStatus.FINISHED, PrinterStatus.IDLE])
def test_an_end_reported_after_a_gap_was_not_seen(watched: Watched, end: PrinterStatus) -> None:
    watched.go_to(0)
    watched.go_to(300)
    before = watched.coverage()

    for seconds in range(600, 3000, STEP_S):
        watched.go_to(seconds, None)

    watched.go_to(3000, end)
    ended = watched.coverage()

    assert (ended.checked, ended.expected) == (before.checked, before.expected)
    assert ended.end_unknown


def test_everything_counts_again_when_the_same_print_is_still_running(watched: Watched) -> None:
    watched.go_to(0)

    for seconds in range(300, 6000, STEP_S):
        watched.go_to(seconds, None)

    assert watched.coverage().expected == 1

    watched.go_to(6000)
    back = watched.coverage()

    assert back.expected == 6000 // STEP_S + 1
    # Checking had stopped for part of that time, which counts as not checked.
    assert 1 < back.checked < back.expected
    assert not back.end_unknown


def test_a_check_that_was_dropped_while_it_ran_never_counts_as_checked(watched: Watched) -> None:
    watched.go_to(0)

    with unit_of_work(watched.bench.factory) as session:
        (sample,) = session.scalars(select(DetectionSample)).all()
        # The model has the picture, and no result came yet.
        sample.status = SampleStatus.PENDING
        sample.findings = {}
        assert sample.frame_key is not None
        attempt_id = sample.attempt_id
        before_the_look = sample.sampled_at - timedelta(seconds=1)

        detection_unseen.stop_counting_after(session, attempt_id, before_the_look, STEP_S)
        detection_unseen.count_again(session, attempt_id)

    coverage = watched.coverage()

    assert (coverage.checked, coverage.expected) == (0, 1)
    assert coverage.missed_reasons == {"skipped": 1}


def test_a_model_that_fails_after_the_look_was_left_out_changes_nothing(
    watched: Watched, monkeypatch: pytest.MonkeyPatch
) -> None:
    watched.go_to(0)

    def fails_after_the_end(*_: Any, **__: Any) -> dict[str, float]:
        """The print turns out to have ended while the model has the picture."""
        with unit_of_work(watched.bench.factory) as session:
            pending = session.scalars(
                select(DetectionSample).where(DetectionSample.status == SampleStatus.PENDING)
            ).one()
            detection_unseen.stop_counting_after(
                session, pending.attempt_id, START + timedelta(seconds=10), STEP_S
            )

        raise TimedOut("too late")

    monkeypatch.setattr(detection, "look", fails_after_the_end)
    watched.go_to(300)

    coverage = watched.coverage()

    assert (coverage.checked, coverage.expected) == (1, 1)
    assert coverage.missed_reasons == {}


def test_a_stretch_without_checking_is_cut_at_the_last_status(watched: Watched) -> None:
    watched.go_to(0)

    with unit_of_work(watched.bench.factory) as session:
        service.controls(session).detection_enabled = False

    # One row stands for the whole time detection was off, before and after the last status.
    for seconds in (300, 600, 900):
        watched.go_to(seconds)

    for seconds in (1200, 1500, 1800):
        watched.go_to(seconds, None)

    watched.go_to(2100, PrinterStatus.IDLE)
    ended = watched.coverage()

    assert (ended.checked, ended.expected) == (1, 4)
    assert ended.missed_reasons == {"not_run": 3}


def test_an_end_that_was_seen_keeps_every_look(watched: Watched) -> None:
    watched.go_to(0)
    watched.go_to(300)
    before = watched.coverage()

    watched.now += timedelta(seconds=10)
    watched.bench.see(look(310, PrinterStatus.FINISHED))
    detection_schedule.schedule_looks(watched.bench.factory)

    assert watched.coverage().expected == before.expected
    assert not watched.coverage().end_unknown


def test_the_failed_print_of_the_recording_counts_until_its_last_status(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_fake_ai(monkeypatch)

    with unit_of_work(session_factory) as session:
        service.controls(session).detection_enabled = True

    loop = Observation()
    counted = []

    for _ in range(10):
        loop.run(session_factory)
        detection_schedule.schedule_looks(session_factory)
        run_jobs(session_factory, Lane.DETECTION)

        with unit_of_work(session_factory) as session:
            first = session.scalars(select(Attempt.id).order_by(Attempt.created_at)).first()
            counted.append(detection_status.coverage(session, first) if first else None)

    at_last_status = counted[7]
    without_status = counted[8]
    failed = counted[9]
    assert at_last_status is not None and without_status is not None and failed is not None

    assert without_status.expected > at_last_status.expected
    assert (failed.checked, failed.expected) == (at_last_status.checked, at_last_status.expected)
    assert failed.end_unknown
