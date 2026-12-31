"""The detector measures age on the clock of the picture's source (D7, D9).

The recording has no detector: a look at it counts when a picture was there. Its coverage, and the
age of its picture in an answer, still go by its own clock.
"""

from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import detection_schedule, detection_status, print_check, retention
from filamentry.ai.models import DetectionSample
from filamentry.ai.print_check_rules import PrintCheckTitle
from filamentry.ai.schemas_ask import PrintCheckOut
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.printer.contracts import CameraFrame
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.observer import Observation
from tests.test_ai_detection_support import PictureModel, picture_of, turn_on
from tests.test_ai_fakes import run_jobs
from tests.test_printer_support import (
    START,
    Bench,
    Others,
    bench,
    look,
    others,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings", "replay_requests"]


@pytest.fixture(autouse=True)
def detection_on(session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> None:
    PictureModel(monkeypatch)
    turn_on(session_factory)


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

    # Twice the camera was gone during the first print. Only the first time counts: the second is
    # after the last status, and nobody saw the print end (D7, criterion 22).
    assert (first.checked, first.expected) == (42, 61)
    assert first.missed_reasons == {"no_frame": 19}
    assert second.missed_reasons == {} and second.checked == second.expected > 0

    # Looks are counted over the recorded half hour, not over the months since the recording.
    assert second.expected < 100
    assert first.watched_until is not None
    assert first.watched_until.date() == START.date()


def test_a_recent_picture_stays_for_its_real_half_hour(bench: Bench, others: Others) -> None:
    """The age of a stored picture goes by the server's clock, not by when it was looked at."""
    _live(bench, utc_now())
    _look_30_s_later(bench)
    retention.remove_old_frames(bench.factory)

    with unit_of_work(bench.factory) as session:
        assert session.scalars(select(DetectionSample.evidence_path)).one() is not None


def _check_print(factory: sessionmaker[Session]) -> PrintCheckOut:
    with unit_of_work(factory) as session:
        return print_check.check_print(session, None)


def test_a_question_about_the_recorded_print_does_not_call_its_picture_old(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    _follow_recording(session_factory, 3)

    answer = _check_print(session_factory)
    assert answer.picture_taken_at is not None
    assert answer.printer.is_fresh
    assert answer.title not in (PrintCheckTitle.NO_CONTACT, PrintCheckTitle.OLD_PICTURE)


def test_a_recording_that_is_no_longer_followed_gets_old(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    _follow_recording(session_factory, 3)
    before = _check_print(session_factory)
    assert before.picture_taken_at is not None
    assert before.printer.is_fresh

    with unit_of_work(session_factory) as session:
        for row in session.scalars(select(Printer)):
            if row.clock_wall_at is not None:
                row.clock_wall_at -= timedelta(hours=1)

    answer = _check_print(session_factory)
    assert answer.picture_taken_at == before.picture_taken_at
    assert answer.printer.says == before.printer.says
    assert answer.printer.last_status_at == before.printer.last_status_at
    assert not answer.printer.is_fresh
    assert answer.title == PrintCheckTitle.NO_CONTACT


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

    # The next step is five recorded minutes later, and its picture was there.
    assert after.checked - before.checked == 10
    assert after.expected - before.expected == 10


def _live(bench: Bench, frame_at: datetime) -> None:
    """A real printer: its observation arrives now, with a picture from ``frame_at``."""
    now = utc_now()
    observation = look(0).model_copy(update={"observed_at": now, "observation_key": str(now)})
    data = picture_of({}, frame_at)
    bench.see(
        observation, CameraFrame(frame_at, None, "image/png", data, str(frame_at), simulated=False)
    )


def _look_30_s_later(bench: Bench) -> None:
    """The print began half a minute earlier, so its first look is due now."""
    with unit_of_work(bench.factory) as session:
        attempt = session.scalars(select(Attempt)).one()
        assert attempt.started_at is not None
        attempt.started_at -= timedelta(seconds=30)

    _detect(bench.factory)


@pytest.mark.parametrize(("age_s", "is_refused"), [(61, True), (1, False), (-600, True)])
def test_a_live_picture_from_another_time_is_refused(
    bench: Bench, others: Others, age_s: int, is_refused: bool
) -> None:
    _live(bench, utc_now() - timedelta(seconds=age_s))
    _look_30_s_later(bench)
    (coverage,) = _coverages(bench.factory)

    assert ("stale_frame" in coverage.missed_reasons) is is_refused
    assert coverage.checked == (0 if is_refused else 1)
