"""The detector measures age on the clock of the picture's source (D7, D9)."""

from dataclasses import replace
from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import detection_schedule, detection_status, retention, service, tools
from filamentry.ai.contracts import SampleStatus
from filamentry.ai.models import DetectionSample
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.printer.models import Attempt, Printer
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


@pytest.fixture(autouse=True)
def detection_on(session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> None:
    use_fake_ai(monkeypatch)

    with unit_of_work(session_factory) as session:
        service.controls(session).detection_enabled = True


def _detect(factory: sessionmaker[Session]) -> None:
    detection_schedule.schedule_looks(factory)
    run_jobs(factory, Lane.DETECTION)


def _coverages(factory: sessionmaker[Session]) -> list[detection_status.Coverage]:
    with unit_of_work(factory) as session:
        return [
            detection_status.coverage(session, attempt_id)
            for attempt_id in session.scalars(select(Attempt.id).order_by(Attempt.created_at))
        ]


def _follow_recording(factory: sessionmaker[Session], steps: int) -> None:
    loop = Observation()

    for _ in range(steps):
        loop.run(factory)
        _detect(factory)


def test_the_pictures_of_the_recording_are_checked(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    _follow_recording(session_factory, 13)
    first, second = [item for item in _coverages(session_factory) if item.last_usable_frame_at]

    assert first.checked > 2 and second.checked == 2

    # Twice the camera was gone during the first print; its last picture is then really old. Only
    # the first time counts: the second is after the last status, and nobody saw the print end
    # (D7, criterion 22).
    assert first.missed_reasons["stale_frame"] == 1
    assert "stale_frame" not in second.missed_reasons

    # Looks are counted over the recorded half hour, not over the months since the recording.
    assert first.expected < 100 and second.expected < 100
    assert first.watched_until is not None
    assert first.watched_until.date() == START.date()


def test_pictures_of_the_recording_stay_for_their_real_hour(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    _follow_recording(session_factory, 4)
    retention.remove_old_frames(session_factory)

    with unit_of_work(session_factory) as session:
        kept = session.scalars(
            select(DetectionSample.evidence_path).where(
                DetectionSample.status == SampleStatus.CHECKED
            )
        ).all()

    assert kept and None not in kept


def _picture_is_old(factory: sessionmaker[Session]) -> list[bool]:
    with unit_of_work(factory) as session:
        answer = tools.print_status(session, tools.NoArgs(), tools.Asked())

        return [check.frame_is_old for check in answer.print_checks if check.frame_at]


def test_a_question_about_the_recorded_print_does_not_call_its_picture_old(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    _follow_recording(session_factory, 3)

    assert _picture_is_old(session_factory) == [False]


def test_a_recording_that_is_no_longer_followed_gets_old(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    _follow_recording(session_factory, 3)

    with unit_of_work(session_factory) as session:
        for row in session.scalars(select(Printer)):
            if row.clock_wall_at is not None:
                row.clock_wall_at -= timedelta(hours=1)

    assert _picture_is_old(session_factory) == [True]


def test_a_worker_that_was_down_adds_no_looks_to_a_recorded_print(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()

    for _ in range(3):
        loop.run(session_factory)
        _detect(session_factory)

    (before,) = _coverages(session_factory)

    # An hour later the detector is the first to run again, before the next step is read.
    with unit_of_work(session_factory) as session:
        for row in session.scalars(select(Printer)):
            if row.clock_wall_at is not None:
                row.clock_wall_at -= timedelta(hours=1)

    _detect(session_factory)

    assert _coverages(session_factory) == [before]

    loop.run(session_factory)
    _detect(session_factory)
    (after,) = _coverages(session_factory)

    assert after.checked == before.checked + 1
    assert after.expected - before.expected < 60


def _live(bench: Bench, frame_at: datetime) -> None:
    """A real printer: its observation arrives now, with a picture from ``frame_at``."""
    observation = look(0).model_copy(update={"observed_at": utc_now(), "observation_key": "live"})
    bench.see(observation, replace(picture(0, "a print"), received_at=frame_at))


@pytest.mark.parametrize(("age_s", "is_refused"), [(600, True), (1, False), (-600, True)])
def test_a_live_picture_from_another_time_is_refused(
    bench: Bench, others: Others, age_s: int, is_refused: bool
) -> None:
    _live(bench, utc_now() - timedelta(seconds=age_s))
    _detect(bench.factory)
    (coverage,) = _coverages(bench.factory)

    assert ("stale_frame" in coverage.missed_reasons) is is_refused
    assert coverage.checked == (0 if is_refused else 1)
