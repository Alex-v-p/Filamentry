"""What the coverage says about time that nobody saw: lost status, pauses, an end without a witness
(D7, "What a percentage leaves out"). Through the printer's own loop, with one clock for all."""

import json
from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import detection_schedule, detection_settings, detection_status, service
from filamentry.ai.contracts import DetectionSource, MissReason
from filamentry.ai.coverage_rules import PrintCoverage
from filamentry.ai.models import DetectionSample, DetectionSwitch
from filamentry.ai.providers.base import ChatRequest, TimedOut
from filamentry.ai.schemas_detection import DetectionSwitchUpdate
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity
from filamentry.alerts.models import Incident
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.printer.contracts import CameraFrame, PrinterObservation, PrinterStatus
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.observer import Observation
from tests.test_ai_detection_support import START, PictureModel, picture_of, turn_on
from tests.test_ai_fakes import run_jobs, use_fake_ai
from tests.test_printer_support import (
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


class Watched:
    """An own printer and its detector."""

    def __init__(self, bench: Bench, patch: pytest.MonkeyPatch) -> None:
        self.bench = bench
        self.model = PictureModel(patch)

    def see(self, observation: PrinterObservation, *, has_picture: bool = True) -> None:
        at = observation.observed_at
        frame = CameraFrame(at, None, "image/png", picture_of({}, at), str(at), simulated=False)
        self.bench.see(observation, frame if has_picture else None)
        self.detect()

    def detect(self) -> None:
        detection_schedule.schedule_looks(self.bench.factory)
        run_jobs(self.bench.factory, Lane.DETECTION)

    def go(
        self,
        first: int,
        last: int,
        status: PrinterStatus | None = PrinterStatus.PRINTING,
        *,
        ends_at: int | None = None,
        has_picture: bool = True,
    ) -> None:
        """A look every 30 seconds, both ends included."""
        for seconds in range(first, last + 1, 30):
            remaining = None if ends_at is None or status is None else ends_at - seconds
            self.see(
                look(seconds, status, progress=0, remaining=remaining), has_picture=has_picture
            )

    def attempt_id(self) -> UUID:
        with unit_of_work(self.bench.factory) as session:
            found = session.scalars(select(Attempt.id).order_by(Attempt.started_at)).first()
            assert found is not None

            return found

    def coverage(self) -> PrintCoverage:
        with unit_of_work(self.bench.factory) as session:
            found = detection_status.print_coverage(session, self.attempt_id())
            assert found is not None

            return found.coverage


@pytest.fixture
def watched(bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch) -> Watched:
    turn_on(bench.factory)

    return Watched(bench, monkeypatch)


def _numbers(coverage: PrintCoverage) -> tuple[int, int]:
    return coverage.checked, coverage.expected


def test_every_30_seconds_from_the_start_one_picture_is_checked(watched: Watched) -> None:
    watched.go(0, 300)
    coverage = watched.coverage()

    assert (*_numbers(coverage), coverage.percent) == (10, 10, 100)
    assert coverage.claim == "of_print" and coverage.nothing_seen and not coverage.is_demo
    assert len(watched.model.requests) == 10


def test_without_a_status_the_pictures_count_for_now(watched: Watched) -> None:
    watched.go(0, 300)
    watched.go(330, 600, None)
    coverage = watched.coverage()

    assert _numbers(coverage) == (20, 20)
    assert coverage.claim == "so_far"


def test_checking_stops_an_hour_after_the_expected_end_and_counts_to_the_last_status(
    watched: Watched,
) -> None:
    watched.go(0, 300, ends_at=900)
    watched.go(330, 600, None)
    # Expected to end after 15 minutes, so checking goes on for an hour and 15 minutes.
    watched.go(4470, 4470, None)
    asked = len(watched.model.requests)
    assert watched.coverage().claim == "so_far"

    watched.go(4530, 4590, None)
    stopped = watched.coverage()

    assert len(watched.model.requests) == asked
    assert _numbers(stopped) == (10, 10)
    assert stopped.claim == "until_last_status"
    assert stopped.counted_until == START + timedelta(seconds=300)
    assert not stopped.end_known


def test_without_an_expected_end_the_hour_begins_at_the_last_status(watched: Watched) -> None:
    watched.go(0, 300)
    watched.go(3870, 3870, None)
    assert watched.coverage().claim == "so_far"

    watched.go(3930, 3930, None)
    assert _numbers(watched.coverage()) == (10, 10)


@pytest.mark.parametrize("end", [PrinterStatus.FINISHED, PrinterStatus.IDLE])
def test_an_end_reported_after_a_gap_was_not_seen(watched: Watched, end: PrinterStatus) -> None:
    watched.go(0, 300)
    watched.go(330, 600, None)
    watched.go(630, 630, end)
    ended = watched.coverage()

    assert _numbers(ended) == (10, 10)
    assert ended.claim == "until_last_status" and not ended.end_known


def test_everything_counts_again_when_the_same_print_is_still_running(watched: Watched) -> None:
    watched.go(0, 300)
    watched.go(330, 600, None)
    # Checking had stopped by then.
    watched.go(3930, 3930, None)
    assert watched.coverage().expected == 10

    watched.go(3960, 3960)
    back = watched.coverage()

    assert back.expected == 3960 // 30
    assert back.checked == 21 and back.claim == "of_print"
    assert dict(back.missed) == {MissReason.NOT_RUN: 111}


def test_an_end_that_was_seen_keeps_every_look(watched: Watched) -> None:
    watched.go(0, 300)
    watched.see(look(310, PrinterStatus.FINISHED, progress=100))
    ended = watched.coverage()

    assert _numbers(ended) == (10, 10)
    assert ended.end_known and ended.claim == "of_print"


def test_a_pause_is_left_out_of_the_count_and_stands_in_the_bar(watched: Watched) -> None:
    watched.go(0, 300)
    watched.go(330, 900, PrinterStatus.PAUSED)
    paused = watched.coverage()

    # The look at the moment it paused is the last one.
    assert _numbers(paused) == (11, 11)
    assert [stretch.kind for stretch in paused.stretches] == ["checked", "paused"]

    asked = len(watched.model.requests)
    watched.go(930, 1200)
    after = watched.coverage()

    # Nothing is checked during a pause, and the words say that there was one.
    assert len(watched.model.requests) == asked + 9
    assert _numbers(after) == (20, 20)
    assert after.claim == "while_it_printed"
    assert (after.pauses, after.paused_s) == (1, 600)


def _switch(watched: Watched, *, is_on: bool) -> None:
    with unit_of_work(watched.bench.factory) as session:
        version = detection_settings.switch(session, DetectionSource.OWN).version
        detection_settings.update_switch(
            session,
            OWNER,
            DetectionSwitchUpdate(source=DetectionSource.OWN, is_on=is_on, version=version),
        )


def test_time_after_turning_it_off_goes_on_counting(watched: Watched) -> None:
    watched.go(0, 300)
    _switch(watched, is_on=False)
    watched.go(330, 600)
    coverage = watched.coverage()

    assert _numbers(coverage) == (10, 20)
    assert dict(coverage.missed) == {MissReason.DETECTION_OFF: 10}


def test_time_before_turning_it_on_was_not_checked(
    watched: Watched, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D7, criterion 22: from 18:01, on at 18:11, 33 % at 18:16."""
    with unit_of_work(watched.bench.factory) as session:
        session.get_one(DetectionSwitch, DetectionSource.OWN).is_on = False

    watched.go(0, 600)
    assert watched.coverage().percent is None and watched.coverage().stretches == ()

    turn_on(watched.bench.factory)
    watched.detect()
    watched.go(630, 900)
    coverage = watched.coverage()

    assert (*_numbers(coverage), coverage.percent) == (10, 30, 33)
    assert dict(coverage.missed) == {MissReason.NOT_ON_YET: 20}


def test_ai_turned_off_during_a_print_says_so(watched: Watched) -> None:
    watched.go(0, 300)

    with unit_of_work(watched.bench.factory) as session:
        service.controls(session).enabled = False

    watched.go(330, 420)

    assert dict(watched.coverage().missed) == {MissReason.AI_OFF: 4}


def test_the_sample_ai_never_checks_an_own_print(
    watched: Watched, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake_ai(monkeypatch)
    watched.go(0, 120)

    assert watched.coverage().percent is None
    assert dict(watched.coverage().missed) == {MissReason.SAMPLE_AI_ONLY: 4}


def test_three_pictures_without_an_answer_are_noted_until_one_comes(watched: Watched) -> None:
    def asleep(_: ChatRequest) -> str:
        raise TimedOut("slow")

    def since() -> object:
        with unit_of_work(watched.bench.factory) as session:
            return detection_status.not_checking_since(session, watched.attempt_id())

    watched.go(0, 60)
    watched.model.reply = asleep
    watched.go(90, 120)
    assert since() is None

    watched.go(150, 150)
    assert since() == START + timedelta(seconds=90)

    watched.model.reply = PictureModel.scores_in_picture
    watched.go(180, 180)
    assert since() is None


def test_preparing_is_no_part_of_the_print(watched: Watched) -> None:
    watched.go(0, 300, PrinterStatus.PREPARING)
    assert watched.coverage().expected == 0

    # The first layer is some moment after the last look that still said preparing.
    watched.go(335, 605)
    coverage = watched.coverage()

    assert _numbers(coverage) == (10, 10)
    assert coverage.stretches[0].began_at >= START + timedelta(seconds=300)


def test_heating_again_in_the_middle_of_a_print_is_checked_too(watched: Watched) -> None:
    watched.go(0, 150)
    watched.go(180, 240, PrinterStatus.PREPARING)
    watched.go(270, 300)
    coverage = watched.coverage()

    assert _numbers(coverage) == (10, 10)
    assert coverage.missed == ()


def test_an_alert_of_an_unknown_kind_is_never_nothing_seen(watched: Watched) -> None:
    watched.go(0, 150)
    assert watched.coverage().nothing_seen

    with unit_of_work(watched.bench.factory) as session:
        alerts.report(
            session,
            AlertSignal(
                finding_key="another",
                incident_key="another",
                category=AlertCategory.VISUAL_FAILURE,
                severity=Severity.WARNING,
                title="Possible problem",
                detail="",
                observed_at=START,
                attempt_id=watched.attempt_id(),
            ),
        )

    assert not watched.coverage().nothing_seen

    with unit_of_work(watched.bench.factory) as session:
        older = detection_status.coverage(session, watched.attempt_id())
        assert (older.verdict, older.possible_issues) == ("possible_issue", [])


def test_a_failure_while_the_print_ends_changes_nothing(watched: Watched) -> None:
    watched.go(0, 300)
    watched.model.reply = lambda _: json.dumps({"nothing": "usable"})
    watched.see(look(310, PrinterStatus.FINISHED, progress=100))
    watched.detect()

    assert _numbers(watched.coverage()) == (10, 10)


# --- The recording --------------------------------------------------------------------------------


# D7: the percentage at each step of the recording from 18:16 on.
_PERCENT_AT_STEP = {3: 100, 4: 75, 5: 62, 6: 68, 7: 69, 8: 66, 9: 69, 10: 69}


def _forbid_models(patch: pytest.MonkeyPatch) -> None:
    def called(*_: object, **__: object) -> None:
        raise AssertionError("No picture of the recording goes to a model.")

    patch.setattr("filamentry.ai.providers.fake.FakeProvider.chat", called)
    patch.setattr("filamentry.ai.providers.openai_compatible.OpenAiCompatibleProvider.chat", called)


def _first_print(factory: sessionmaker[Session]) -> PrintCoverage | None:
    with unit_of_work(factory) as session:
        first = session.scalars(select(Attempt.id).order_by(Attempt.created_at)).first()
        found = detection_status.print_coverage(session, first) if first else None

        return found.coverage if found else None


@pytest.mark.parametrize("provider", ["off", "fake", "own"])
def test_the_recording_has_its_numbers_without_any_model(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
) -> None:
    if provider == "fake":
        use_fake_ai(monkeypatch)
    elif provider == "own":
        PictureModel(monkeypatch)

    _forbid_models(monkeypatch)
    loop = Observation()
    shown = {}

    for step in range(11):
        loop.run(session_factory)
        detection_schedule.schedule_looks(session_factory)
        run_jobs(session_factory, Lane.DETECTION)
        shown[step] = _first_print(session_factory)

    percent = {step: one.percent for step, one in shown.items() if one and step >= 3}
    assert percent == _PERCENT_AT_STEP

    at_step_7, at_step_8, at_step_9 = shown[7], shown[8], shown[9]
    assert at_step_7 and at_step_8 and at_step_9
    assert _numbers(at_step_7) == (42, 61) and at_step_7.is_demo
    # Its alerts come with the recording, so "nothing seen" would be wrong.
    assert not at_step_7.nothing_seen
    assert at_step_8.claim == "so_far"
    assert _numbers(at_step_9) == (42, 61) and at_step_9.claim == "until_last_status"

    with unit_of_work(session_factory) as session:
        assert session.scalars(select(DetectionSample)).all() == []


def test_the_recording_can_be_turned_off_and_keeps_its_gap(
    session_factory: sessionmaker[Session], others: Others, replay_requests: list[httpx.Request]
) -> None:
    loop = Observation()

    for _ in range(8):
        loop.run(session_factory)
        detection_schedule.schedule_looks(session_factory)

    with unit_of_work(session_factory) as session:
        alerts_before = len(session.scalars(select(Incident.id)).all())
        detection_settings.update_switch(
            session,
            OWNER,
            DetectionSwitchUpdate(source=DetectionSource.DEMO, is_on=False, version=0),
        )

    at_switch = _first_print(session_factory)
    loop.run(session_factory)
    detection_schedule.schedule_looks(session_factory)
    later = _first_print(session_factory)

    assert at_switch and later
    assert _numbers(at_switch) == (42, 61)
    assert _numbers(later) == (42, 64)
    assert dict(later.missed) == {MissReason.NO_FRAME: 19, MissReason.DETECTION_OFF: 3}

    with unit_of_work(session_factory) as session:
        assert len(session.scalars(select(Incident.id)).all()) >= alerts_before
        # The own printer has a switch of its own.
        assert not detection_settings.switch(session, DetectionSource.OWN).is_on
        assert session.scalars(select(Printer.id)).first() is not None
