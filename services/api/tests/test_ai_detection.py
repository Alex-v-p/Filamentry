"""The camera detector: persistence, one incident, honest coverage, and no side effects."""

import inspect
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import detection_schedule, detection_status, printer_clock, service, trials
from filamentry.ai import jobs as ai_jobs
from filamentry.ai.contracts import Sensitivity
from filamentry.ai.models import DetectionSample, Trial, TrialFrame
from filamentry.ai.providers import fake
from filamentry.ai.providers.base import ChatRequest, TimedOut
from filamentry.alerts import service as alerts
from filamentry.alerts.models import Finding, Incident
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job, JobStatus, Lane
from filamentry.printer import service as printer_service
from filamentry.spools import service as spools_service
from tests.test_ai_fakes import FakePrinter, run_jobs, use_fake_ai

pytestmark = pytest.mark.postgres

START = datetime(2026, 1, 15, 18, 0, tzinfo=UTC)


class Camera:
    def __init__(self, factory: sessionmaker[Session], patch: pytest.MonkeyPatch) -> None:
        self.factory = factory
        self.printer = FakePrinter()
        self.printer.install(patch)
        self.now = START
        self.step_s = 30
        patch.setattr(printer_clock, "now_at", lambda session, printer_id: self.now)
        patch.setattr(printer_clock, "look_time", lambda session, attempt: self.now)
        patch.setattr(detection_schedule, "utc_now", lambda: self.now)
        patch.setattr(detection_status, "utc_now", lambda: self.now)

    def look(self, scene: str | None, *, key: str | None = None, age_s: int = 0) -> None:
        """A step passes, the camera shows ``scene`` and the detector runs."""
        self.now += timedelta(seconds=self.step_s)

        if scene is None:
            self.printer.frame = None
        else:
            self.printer.show(scene, self.now - timedelta(seconds=age_s), key)

        detection_schedule.schedule_looks(self.factory)
        run_jobs(self.factory, Lane.DETECTION)

    def coverage(self) -> detection_status.Coverage:
        with unit_of_work(self.factory) as session:
            return detection_status.coverage(session, self.printer.attempt.attempt_id)


@pytest.fixture
def camera(session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> Camera:
    use_fake_ai(monkeypatch)

    with unit_of_work(session_factory) as session:
        controls = service.controls(session)
        controls.detection_enabled = True
        controls.detection_sensitivity = Sensitivity.HIGH

    return Camera(session_factory, monkeypatch)


def _incidents(factory: sessionmaker[Session]) -> tuple[int, int]:
    with unit_of_work(factory) as session:
        return (
            len(session.execute(select(Incident)).all()),
            len(session.execute(select(Finding)).all()),
        )


def test_the_detector_is_off_until_the_owner_switches_it_on(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake_ai(monkeypatch)
    camera = Camera(session_factory, monkeypatch)

    camera.look("loose_strands")

    assert camera.coverage().expected == 0


def test_a_single_glare_raises_nothing(camera: Camera) -> None:
    for scene in ("clear", "lifted_corner", "clear", "lifted_corner", "clear"):
        camera.look(scene)

    assert _incidents(camera.factory) == (0, 0)
    assert camera.coverage().verdict == "nothing_seen"


def test_persisting_strands_make_one_incident_that_stays_quiet_once_dismissed(
    camera: Camera,
) -> None:
    camera.look("loose_strands")
    camera.look("loose_strands")

    assert _incidents(camera.factory) == (1, 2)

    with unit_of_work(camera.factory) as session:
        key = f"ai:{camera.printer.attempt.attempt_id}:loose_strands"
        alerts.resolve(session, key, camera.now)

    for scene in ("loose_strands", "clear", "loose_strands", "loose_strands"):
        camera.look(scene)

    assert _incidents(camera.factory) == (1, 2)
    assert camera.coverage().verdict == "possible_issue"


def test_missed_looks_are_counted_with_their_reason(camera: Camera) -> None:
    camera.look(None)

    assert camera.coverage().verdict == "not_checked"

    camera.look("clear", key="same")
    camera.look("clear", key="same")
    camera.look("clear", age_s=600)
    coverage = camera.coverage()

    assert (coverage.checked, coverage.expected) == (1, 4)
    assert coverage.missed_reasons == {"no_frame": 1, "frozen_frame": 1, "stale_frame": 1}
    assert coverage.last_usable_frame_at == START + timedelta(seconds=60)


def test_time_the_detector_did_not_run_counts_as_not_checked(camera: Camera) -> None:
    camera.look("clear")
    camera.now += timedelta(seconds=90)
    camera.look("clear")
    coverage = camera.coverage()

    assert (coverage.checked, coverage.expected) == (2, 5)
    assert coverage.missed_reasons == {"not_run": 3}


def test_a_trial_counts_unreadable_frames_and_creates_no_incident(camera: Camera) -> None:
    with unit_of_work(camera.factory) as session:
        trial = trials.create(session, OWNER, "Synthetic", 30, Sensitivity.NORMAL, 30)

        for offset_s, data in enumerate(
            [b'<svg data-scene="loose_strands"></svg>'] * 2 + [b"damaged", b"<svg></svg>"]
        ):
            trials.add_frame(session, trial.id, offset_s * 30, None, data)

        trials.start(session, OWNER, trial.id)

    run_jobs(camera.factory, Lane.BACKGROUND)

    with unit_of_work(camera.factory) as session:
        result = session.get_one(Trial, trial.id).result

    assert result is not None
    assert result["frames_not_checked"] == 1
    assert result["false_alarms"] == 1
    assert result["missed_frames"] is None
    assert _incidents(camera.factory) == (0, 0)
    assert camera.coverage().expected == 0


def _controls(camera: Camera, **values: int | bool) -> None:
    with unit_of_work(camera.factory) as session:
        controls = service.controls(session)

        for name, value in values.items():
            setattr(controls, name, value)


def test_a_detector_switched_on_late_counts_the_print_from_its_start(camera: Camera) -> None:
    camera.printer.attempt = replace(camera.printer.attempt, started_at=START - timedelta(hours=10))

    camera.look("clear")
    coverage = camera.coverage()

    assert (coverage.checked, coverage.expected) == (1, 1 + 10 * 120 + 1)
    assert not coverage.start_unknown and not coverage.end_unknown
    assert coverage.watched_from == START + timedelta(seconds=30)

    with unit_of_work(camera.factory) as session:
        assert len(session.execute(select(DetectionSample)).all()) == 2


def test_switching_off_until_the_print_ends_counts_the_rest_as_missed(camera: Camera) -> None:
    camera.look("clear")
    _controls(camera, detection_enabled=False)

    for _ in range(4):
        camera.look("clear")

    coverage = camera.coverage()

    assert (coverage.checked, coverage.expected) == (1, 4)
    assert coverage.watched_until == START + timedelta(seconds=30)
    assert not coverage.end_unknown


def test_a_detector_that_stopped_early_does_not_claim_to_know_the_end(camera: Camera) -> None:
    camera.look("clear")
    camera.now += timedelta(hours=2)

    assert camera.coverage().end_unknown

    camera.printer.running = False
    detection_schedule.schedule_looks(camera.factory)

    assert camera.coverage().end_unknown
    assert camera.coverage().start_unknown


@pytest.mark.parametrize(("interval_s", "persistence_s"), [(5, 900)])
def test_the_longest_persistence_at_the_shortest_interval_still_raises(
    camera: Camera, interval_s: int, persistence_s: int
) -> None:
    _controls(camera, detection_interval_s=interval_s, detection_persistence_s=persistence_s)
    camera.step_s = interval_s

    for _ in range(persistence_s // interval_s + 1):
        camera.look("loose_strands")

    assert camera.coverage().possible_issues == ["loose_strands"]


def test_a_finding_and_its_dismissal_change_no_print_or_spool(
    camera: Camera, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("The detector may only read the running print and its picture.")

    for module in (printer_service, spools_service):
        for name, value in vars(module).items():
            reads = name in ("active_attempts", "latest_frame", "last_status_at")

            if inspect.isfunction(value) and value.__module__ == module.__name__ and not reads:
                monkeypatch.setattr(module, name, forbidden)

    before = camera.printer.attempt
    camera.look("loose_strands")
    camera.look("loose_strands")

    with unit_of_work(camera.factory) as session:
        alerts.resolve(session, f"ai:{before.attempt_id}:loose_strands", camera.now)

    camera.look("loose_strands")

    assert _incidents(camera.factory) == (1, 2)
    assert camera.printer.attempt == before


@pytest.mark.parametrize(("slow_frames", "status"), [(1, "finished"), (9, "failed")])
def test_a_slow_trial_frame_is_not_checked_and_only_a_row_of_them_stops_the_trial(
    camera: Camera, monkeypatch: pytest.MonkeyPatch, slow_frames: int, status: str
) -> None:
    answer = fake.FakeProvider.chat
    calls = []

    def sometimes_slow(self: fake.FakeProvider, request: ChatRequest, **kwargs: Any) -> str:
        calls.append(request)

        # A failed trial's job is tried again, so "always slow" means more calls than frames.
        if len(calls) <= slow_frames:
            raise TimedOut("slow")

        return answer(self, request, **kwargs)

    monkeypatch.setattr(fake.FakeProvider, "chat", sometimes_slow)

    with unit_of_work(camera.factory) as session:
        trial = trials.create(session, OWNER, "Synthetic", 30, Sensitivity.NORMAL, 30)

        for index in range(9):
            trials.add_frame(session, trial.id, index * 30, None, b"<svg></svg>")

        trials.start(session, OWNER, trial.id)

    for _ in range(trials.MAX_ATTEMPTS):
        run_jobs(camera.factory, Lane.BACKGROUND)

        with unit_of_work(camera.factory) as session:
            session.execute(update(Job).values(run_after=utc_now()))

    with unit_of_work(camera.factory) as session:
        stored = session.get_one(Trial, trial.id)
        assert stored.status == status

        if status == "finished":
            assert stored.result and stored.result["frames_not_checked"] == 1


def test_a_trial_whose_job_died_can_be_started_again(camera: Camera) -> None:
    with unit_of_work(camera.factory) as session:
        trial = trials.create(session, OWNER, "Synthetic", 30, Sensitivity.NORMAL, 30)
        trials.add_frame(session, trial.id, 0, None, b"<svg></svg>")
        trials.start(session, OWNER, trial.id)
        session.execute(update(Job).values(status=JobStatus.FAILED))

    ai_jobs.close_orphaned_trials(camera.factory)

    with unit_of_work(camera.factory) as session:
        assert session.get_one(Trial, trial.id).status == "failed"
        assert trials.start(session, OWNER, trial.id).status == "queued"


def test_a_trial_run_again_under_another_model_keeps_nothing_of_the_first(camera: Camera) -> None:
    with unit_of_work(camera.factory) as session:
        trial = trials.create(session, OWNER, "Synthetic", 30, Sensitivity.NORMAL, 30)
        trials.add_frame(session, trial.id, 0, None, b"<svg></svg>")
        session.flush()
        trial.status = "failed"
        trial.provider_kind = "openai_compatible"
        trial.model_version = "llama3"
        frame = session.execute(select(TrialFrame)).scalar_one()
        frame.checked = True
        frame.findings = {"part_moved": 0.99}
        trials.start(session, OWNER, trial.id)

    with unit_of_work(camera.factory) as session:
        frame = session.execute(select(TrialFrame)).scalar_one()
        assert frame.checked is None and frame.findings is None
        assert session.get_one(Trial, trial.id).provider_kind == "fake"
