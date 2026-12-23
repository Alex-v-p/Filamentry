"""The camera detector: persistence, one incident, honest coverage, and no side effects."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import detection, detection_status, service, trials
from filamentry.ai.contracts import Sensitivity
from filamentry.ai.models import Trial
from filamentry.alerts import service as alerts
from filamentry.alerts.models import Finding, Incident
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from tests.test_ai_fakes import FakePrinter, run_jobs, use_fake_ai

pytestmark = pytest.mark.postgres

START = datetime(2026, 1, 15, 18, 0, tzinfo=UTC)


class Camera:
    def __init__(self, factory: sessionmaker[Session], patch: pytest.MonkeyPatch) -> None:
        self.factory = factory
        self.printer = FakePrinter()
        self.printer.install(patch)
        self.now = START
        patch.setattr(detection, "utc_now", lambda: self.now)

    def look(self, scene: str | None, *, key: str | None = None, age_s: int = 0) -> None:
        """Thirty seconds pass, the camera shows ``scene`` and the detector runs."""
        self.now += timedelta(seconds=30)

        if scene is None:
            self.printer.frame = None
        else:
            self.printer.show(scene, self.now - timedelta(seconds=age_s), key)

        detection.schedule_looks(self.factory)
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
