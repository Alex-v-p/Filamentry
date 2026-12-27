"""The camera detector: every score, persistence, one alert, honest coverage, no side effects."""

import inspect
import json
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER, ActorType
from filamentry.ai import detection, detection_rules, detection_schedule, jobs_trials, trials
from filamentry.ai.contracts import DetectionKind, Sensitivity
from filamentry.ai.models import DetectionSample, Trial, TrialFrame
from filamentry.ai.providers import fake
from filamentry.ai.providers.base import ChatRequest, TimedOut, Unreachable
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertPictureOrigin, AlertSignal, ReportedAlert
from filamentry.alerts.models import Finding, Incident
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job, JobStatus, Lane
from filamentry.planner import service as planner_service
from filamentry.printer import service as printer_service
from filamentry.spools import service as spools_service
from tests.test_activity_sentences_support import the_entry, written_out
from tests.test_ai_detection_support import MODEL, START, Camera, PictureModel, turn_on
from tests.test_ai_fakes import run_jobs, use_fake_ai

pytestmark = pytest.mark.postgres
__all__ = ["Camera"]


@pytest.fixture
def camera(session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> Camera:
    turn_on(session_factory)

    return Camera(session_factory, monkeypatch)


@pytest.fixture
def sample_ai(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> sessionmaker[Session]:
    use_fake_ai(monkeypatch)

    return session_factory


def _incidents(factory: sessionmaker[Session]) -> tuple[int, int]:
    with unit_of_work(factory) as session:
        return (
            len(session.execute(select(Incident)).all()),
            len(session.execute(select(Finding)).all()),
        )


def _samples(camera: Camera) -> list[DetectionSample]:
    with unit_of_work(camera.factory) as session:
        return list(session.scalars(select(DetectionSample).order_by(DetectionSample.sampled_at)))


def _alert_key(camera: Camera, kind: str) -> str:
    return f"ai:{camera.printer.attempt.attempt_id}:{kind}"


# --- What the model is asked ----------------------------------------------------------------------


def test_every_kind_has_a_score_of_its_own() -> None:
    assert set(detection.ScoresReply.model_fields) == set(DetectionKind)
    assert all(field.is_required() for field in detection.ScoresReply.model_fields.values())


def test_every_score_is_kept_and_only_the_limit_decides(camera: Camera) -> None:
    camera.look_with(loose_strands=0.7, lifted_corner=0.69, part_moved=0.01)
    (sample,) = _samples(camera)

    assert sample.scores == {"loose_strands": 0.7, "lifted_corner": 0.69, "part_moved": 0.01}
    assert sample.reached == ["loose_strands"]


def test_a_reply_without_one_of_the_kinds_is_no_answer(camera: Camera) -> None:
    camera.model.reply = lambda _: json.dumps({"loose_strands": 0.1, "lifted_corner": 0.1})
    camera.look("clear")
    (sample,) = _samples(camera)

    assert sample.scores is None and sample.reached is None
    assert camera.missed() == {"invalid_reply": 1}
    assert not camera.coverage().nothing_seen
    # Once more with what was wrong, and then it stops.
    assert len(camera.model.requests) == 2


def test_another_sensitivity_counts_from_the_next_picture(camera: Camera) -> None:
    camera.look_with(loose_strands=0.6)
    camera.set(sensitivity=Sensitivity.HIGH)
    camera.look_with(loose_strands=0.6)

    assert [sample.reached for sample in _samples(camera)] == [[], ["loose_strands"]]
    assert _incidents(camera.factory) == (0, 0)


# --- When there is an alert -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("scores", "alerts_expected"), [([0.95], 0), ([0.7, 0.7], 1), ([0.69, 0.69], 0)]
)
def test_two_in_a_row_at_the_limit_alert_and_one_never_does(
    camera: Camera, scores: list[float], alerts_expected: int
) -> None:
    for score in scores:
        camera.look_with(loose_strands=score)

    assert _incidents(camera.factory)[0] == alerts_expected


def test_one_high_score_is_never_called_nothing_seen(camera: Camera) -> None:
    camera.look_with(loose_strands=0.95)
    camera.look("clear")
    coverage = camera.coverage()

    assert coverage.checked == 2 and not coverage.nothing_seen
    assert coverage.reached_without_alert == 1


def test_a_single_glare_raises_nothing(camera: Camera) -> None:
    for scene in ("clear", "lifted_corner", "clear", "lifted_corner", "clear"):
        camera.look(scene)

    assert _incidents(camera.factory) == (0, 0)


def test_pictures_that_were_not_checked_do_not_start_the_count_again(camera: Camera) -> None:
    camera.look("loose_strands")
    camera.look(None)
    camera.look(None)
    camera.look("loose_strands")

    assert _incidents(camera.factory) == (1, 2)


def test_a_gap_longer_than_the_time_and_90_seconds_does(camera: Camera) -> None:
    camera.look("loose_strands")

    for _ in range(4):
        camera.look(None)

    camera.look("loose_strands")

    assert _incidents(camera.factory) == (0, 0)


def test_persisting_strands_make_one_incident_that_stays_quiet_once_dismissed(
    camera: Camera,
) -> None:
    camera.look("loose_strands")
    camera.look("loose_strands")

    assert _incidents(camera.factory) == (1, 2)

    with unit_of_work(camera.factory) as session:
        alerts.resolve(session, _alert_key(camera, "loose_strands"), camera.now)

    for scene in ("loose_strands", "clear", "loose_strands", "loose_strands"):
        camera.look(scene)

    assert _incidents(camera.factory) == (1, 2)
    assert not camera.coverage().nothing_seen


def test_the_history_names_the_model_that_found_it(camera: Camera) -> None:
    camera.look("loose_strands")
    camera.look("loose_strands")

    with unit_of_work(camera.factory) as session:
        entry = the_entry(session, "detection.finding_raised")

        assert written_out(entry.sentence) == "Found possible loose strands on [Sleeve]"
        assert written_out(entry.detail) == (
            f"Found by: {MODEL}, in 2 pictures. The print result and your filament are unchanged."
        )
        assert entry.actor_type == ActorType.AI
        assert not entry.sample


def test_an_open_alert_gets_the_next_pictures_too(camera: Camera) -> None:
    for _ in range(4):
        camera.look("loose_strands")

    assert _incidents(camera.factory) == (1, 4)


def test_the_longest_persistence_still_raises(camera: Camera) -> None:
    persistence_s = 900
    camera.set(persistence_s=persistence_s)

    for _ in range(persistence_s // detection_rules.LOOK_INTERVAL_S):
        camera.look("loose_strands")

    assert _incidents(camera.factory) == (0, 0)

    camera.look("loose_strands")

    assert _incidents(camera.factory)[0] == 1


def test_an_alert_is_handed_the_pictures_it_was_seen_in(
    camera: Camera, monkeypatch: pytest.MonkeyPatch
) -> None:
    signals: list[AlertSignal] = []
    report = alerts.report

    def listen(session: Session, signal: AlertSignal) -> ReportedAlert:
        signals.append(signal)

        return report(session, signal)

    monkeypatch.setattr(alerts, "report", listen)
    camera.look_with(part_moved=0.8)
    camera.look_with(part_moved=0.9)

    pictures = [signal.picture for signal in signals if signal.picture]

    assert [picture.score for picture in pictures] == [0.8, 0.9]
    assert {picture.origin for picture in pictures} == {AlertPictureOrigin.OWN_PRINTER}
    assert pictures[-1].data == camera.printer.frame.data  # type: ignore[union-attr]
    assert {signal.problem for signal in signals} == {"part_moved"}


def test_a_finding_and_its_dismissal_change_no_print_spool_or_plan(
    camera: Camera, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("The detector may only read the running print and its picture.")

    for module in (printer_service, spools_service, planner_service):
        for name, value in vars(module).items():
            reads = name in ("active_attempts", "latest_frame", "last_status_at")

            if inspect.isfunction(value) and value.__module__ == module.__name__ and not reads:
                monkeypatch.setattr(module, name, forbidden)

    before = camera.printer.attempt
    camera.look("loose_strands")
    camera.look("loose_strands")

    with unit_of_work(camera.factory) as session:
        alerts.resolve(session, _alert_key(camera, "loose_strands"), camera.now)

    camera.look("loose_strands")

    assert _incidents(camera.factory) == (1, 2)
    assert camera.printer.attempt == before


# --- What wasn't checked --------------------------------------------------------------------------


def test_the_detector_is_off_for_an_own_printer_until_the_owner_turns_it_on(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    camera = Camera(session_factory, monkeypatch)
    camera.look("loose_strands")

    assert camera.coverage().expected == 0
    assert camera.model.requests == []


def test_missed_looks_are_counted_with_their_reason(camera: Camera) -> None:
    camera.look(None)

    assert camera.coverage().percent is None

    camera.look("clear", key="same")
    camera.look("clear", key="same")
    camera.look("clear", age_s=61)
    coverage = camera.coverage()

    assert (coverage.checked, coverage.expected) == (1, 4)
    assert camera.missed() == {"no_frame": 1, "frozen_frame": 1, "stale_frame": 1}
    assert coverage.last_checked_at == START + timedelta(seconds=60)


def test_a_picture_of_60_seconds_old_still_counts(camera: Camera) -> None:
    camera.look("clear", age_s=60)

    assert camera.coverage().checked == 1


def test_time_the_detector_did_not_run_counts_as_not_checked(camera: Camera) -> None:
    camera.look("clear")
    camera.now += timedelta(seconds=90)
    camera.look("clear")
    coverage = camera.coverage()

    assert (coverage.checked, coverage.expected) == (2, 5)
    assert camera.missed() == {"not_run": 3}


@pytest.mark.parametrize(
    ("error", "reason"),
    [(TimedOut("slow"), "model_timeout"), (Unreachable("asleep"), "model_unavailable")],
)
def test_a_model_that_gives_no_answer_leaves_the_picture_unchecked(
    camera: Camera, error: Exception, reason: str
) -> None:
    def fails(_: ChatRequest) -> str:
        raise error

    camera.model.reply = fails
    camera.look("clear")

    assert camera.missed() == {reason: 1}


def test_an_answer_that_comes_too_late_is_not_used(
    camera: Camera, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [0.0]
    monkeypatch.setattr("filamentry.ai.detection.time.monotonic", lambda: clock[0])

    def slow(request: ChatRequest) -> str:
        clock[0] += 61

        return PictureModel.scores_in_picture(request)

    camera.model.reply = slow
    camera.look("loose_strands")

    assert camera.missed() == {"model_timeout": 1}


def test_only_the_newest_picture_waits_for_the_model(camera: Camera) -> None:
    for _ in range(3):
        camera.now += timedelta(seconds=30)
        camera.printer.show("clear", camera.now)
        detection_schedule.schedule_looks(camera.factory)

    run_jobs(camera.factory, Lane.DETECTION)

    assert len(camera.model.requests) == 1
    assert camera.missed() == {"skipped": 2}


# --- The older trials -----------------------------------------------------------------------------


def test_a_trial_counts_unreadable_frames_and_creates_no_incident(
    sample_ai: sessionmaker[Session],
) -> None:
    with unit_of_work(sample_ai) as session:
        trial = trials.create(session, "Synthetic", 30, Sensitivity.NORMAL, 30)

        for offset_s, data in enumerate(
            [b'<svg data-scene="loose_strands"></svg>'] * 2 + [b"damaged", b"<svg></svg>"]
        ):
            trials.add_frame(session, trial.id, offset_s * 30, None, data)

        trials.start(session, OWNER, trial.id)

    run_jobs(sample_ai, Lane.BACKGROUND)

    with unit_of_work(sample_ai) as session:
        result = session.get_one(Trial, trial.id).result

    assert result is not None
    assert result["frames_not_checked"] == 1
    assert result["false_alarms"] == 1
    assert result["missed_frames"] is None
    assert _incidents(sample_ai) == (0, 0)

    with unit_of_work(sample_ai) as session:
        assert session.scalars(select(DetectionSample)).all() == []


@pytest.mark.parametrize(("slow_frames", "status"), [(1, "finished"), (9, "failed")])
def test_a_slow_trial_frame_is_not_checked_and_only_a_row_of_them_stops_the_trial(
    sample_ai: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, slow_frames: int, status: str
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

    with unit_of_work(sample_ai) as session:
        trial = trials.create(session, "Synthetic", 30, Sensitivity.NORMAL, 30)

        for index in range(9):
            trials.add_frame(session, trial.id, index * 30, None, b"<svg></svg>")

        trials.start(session, OWNER, trial.id)

    for _ in range(trials.MAX_ATTEMPTS):
        run_jobs(sample_ai, Lane.BACKGROUND)

        with unit_of_work(sample_ai) as session:
            session.execute(update(Job).values(run_after=utc_now()))

    with unit_of_work(sample_ai) as session:
        stored = session.get_one(Trial, trial.id)
        assert stored.status == status

        if status == "finished":
            assert stored.result and stored.result["frames_not_checked"] == 1


def test_a_trial_whose_job_died_can_be_started_again(sample_ai: sessionmaker[Session]) -> None:
    with unit_of_work(sample_ai) as session:
        trial = trials.create(session, "Synthetic", 30, Sensitivity.NORMAL, 30)
        trials.add_frame(session, trial.id, 0, None, b"<svg></svg>")
        trials.start(session, OWNER, trial.id)
        session.execute(update(Job).values(status=JobStatus.FAILED))

    jobs_trials.close_orphaned_trials(sample_ai)

    with unit_of_work(sample_ai) as session:
        assert session.get_one(Trial, trial.id).status == "failed"
        assert trials.start(session, OWNER, trial.id).status == "queued"


def test_a_trial_run_again_under_another_model_keeps_nothing_of_the_first(
    sample_ai: sessionmaker[Session],
) -> None:
    with unit_of_work(sample_ai) as session:
        trial = trials.create(session, "Synthetic", 30, Sensitivity.NORMAL, 30)
        trials.add_frame(session, trial.id, 0, None, b"<svg></svg>")
        session.flush()
        trial.status = "failed"
        trial.provider_kind = "openai_compatible"
        trial.model_version = "llama3"
        frame = session.execute(select(TrialFrame)).scalar_one()
        frame.checked = True
        frame.findings = {"part_moved": 0.99}
        trials.start(session, OWNER, trial.id)

    with unit_of_work(sample_ai) as session:
        frame = session.execute(select(TrialFrame)).scalar_one()
        assert frame.checked is None and frame.findings is None
        assert session.get_one(Trial, trial.id).provider_kind == "fake"
