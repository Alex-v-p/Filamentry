"""Stand-ins for the detector tests: a model that reads its scores from the picture, and one own
print in front of the camera. Synthetic pictures prove that it works, never how well it sees."""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import (
    coverage_rules,
    detection_print,
    detection_schedule,
    detection_settings,
    detection_status,
    printer_clock,
)
from filamentry.ai.contracts import DetectionKind, DetectionSource, TrialRunState
from filamentry.ai.detection_print import PrintFacts
from filamentry.ai.models import DetectionSwitch, Trial, TrialRun
from filamentry.ai.providers.base import ChatRequest
from filamentry.ai.providers.openai_compatible import OpenAiCompatibleProvider
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.core.settings import get_settings
from filamentry.printer.contracts import ActiveAttempt, CameraFrame
from tests.test_ai_fakes import FakePrinter, run_jobs

PNG = b"\x89PNG\r\n\x1a\n"
START = datetime(2026, 1, 15, 17, tzinfo=UTC)
MODEL = "vision-1"

SCENES = {
    "clear": {},
    "loose_strands": {"loose_strands": 0.87},
    "lifted_corner": {"lifted_corner": 0.87},
    "part_moved": {"part_moved": 0.87},
}


def picture_of(scores: dict[str, float], name: object = "") -> bytes:
    """The scores that the model will give it stand in the picture itself."""
    return PNG + json.dumps({"scores": scores, "name": str(name)}).encode()


class PictureModel:
    """The owner's model. ``reply`` can be replaced by anything, also by an error."""

    def __init__(self, patch: pytest.MonkeyPatch) -> None:
        self.requests: list[ChatRequest] = []
        self.reply: Callable[[ChatRequest], str] = self.scores_in_picture
        model = self

        def chat(_: OpenAiCompatibleProvider, request: ChatRequest, **options: Any) -> str:
            model.requests.append(request)

            return model.reply(request)

        patch.setattr(OpenAiCompatibleProvider, "chat", chat)
        patch.setenv("FILAMENTRY_AI_PROVIDER", "openai_compatible")
        patch.setenv("FILAMENTRY_AI_BASE_URL", "http://127.0.0.1:9/v1")
        patch.setenv("FILAMENTRY_AI_VISION_MODEL", MODEL)
        get_settings.cache_clear()

    @staticmethod
    def scores_in_picture(request: ChatRequest) -> str:
        found = json.loads(request.pictures[0].data.removeprefix(PNG))["scores"]

        return json.dumps({str(kind): found.get(kind, 0.02) for kind in DetectionKind})


def turn_on(factory: sessionmaker[Session], source: DetectionSource = DetectionSource.OWN) -> None:
    """As after a trial. How it is really turned on has tests of its own."""
    with unit_of_work(factory) as session:
        session.merge(DetectionSwitch(source=source, is_on=True, changed_at=START))


def add_finished_trial(
    factory: sessionmaker[Session],
    *,
    is_example: bool = False,
    sample: bool = False,
    state: TrialRunState = TrialRunState.FINISHED,
) -> None:
    with unit_of_work(factory) as session:
        trial = Trial(
            is_example=is_example,
            name="Synthetic",
            status="finished",
            interval_s=30,
            sensitivity="normal",
            persistence_s=30,
        )
        session.add(trial)
        session.flush()
        session.add(
            TrialRun(
                trial_id=trial.id,
                state=state,
                model_version=MODEL,
                sample=sample,
                done=60,
                total=60,
                finished_at=utc_now(),
            )
        )


class OwnPrinter(FakePrinter):
    def __init__(self) -> None:
        super().__init__()
        self.attempt = ActiveAttempt(
            uuid4(), self.printer_id, "Sleeve", None, (), None, False, START, None
        )

    def show(self, scene: str, at: datetime, key: str | None = None) -> None:
        name = key or str(uuid4())
        self.frame = CameraFrame(
            at, None, "image/png", picture_of(SCENES[scene], name), name, False
        )


class Camera:
    """The detector in front of one own print, a look every 30 seconds."""

    def __init__(self, factory: sessionmaker[Session], patch: pytest.MonkeyPatch) -> None:
        self.factory = factory
        self.model = PictureModel(patch)
        self.printer = OwnPrinter()
        self.printer.install(patch)
        self.now = START
        self.step_s = 30
        patch.setattr(printer_clock, "now_at", lambda session, printer_id: self.now)
        patch.setattr(detection_print, "facts_of", self._facts)

    def _facts(self, session: Session, attempt_id: object) -> PrintFacts | None:
        attempt = self.printer.attempt

        if attempt_id != attempt.attempt_id:
            return None

        return PrintFacts(
            attempt_id=attempt.attempt_id,
            record_ids=(attempt.attempt_id,),
            printer_id=attempt.printer_id,
            name=attempt.label,
            is_demo=attempt.simulated,
            has_camera=True,
            now=self.now,
            started_at=attempt.started_at,
            first_status_at=START,
            last_status_at=self.now,
            is_preparing=False,
            has_ended=not self.printer.running,
            ended_at=None if self.printer.running else self.now,
            expected_end_at=None,
            pauses=(),
            not_watched=(),
            camera_gaps=(),
        )

    def look(self, scene: str | None, *, key: str | None = None, age_s: int = 0) -> None:
        """A step passes, the camera shows ``scene`` and the detector runs."""
        self.now += timedelta(seconds=self.step_s)

        if scene is None:
            self.printer.frame = None
        else:
            self.printer.show(scene, self.now - timedelta(seconds=age_s), key)

        self.run()

    def look_with(self, **scores: float) -> None:
        """Like ``look``, with these scores from the model."""
        self.now += timedelta(seconds=self.step_s)
        data = picture_of(scores, self.now)
        self.printer.frame = CameraFrame(
            self.now, None, "image/png", data, str(self.now), simulated=False
        )
        self.run()

    def run(self) -> None:
        detection_schedule.schedule_looks(self.factory)
        run_jobs(self.factory, Lane.DETECTION)

    def set(self, **values: object) -> None:
        with unit_of_work(self.factory) as session:
            row = detection_settings.settings(session)

            for name, value in values.items():
                setattr(row, name, value)

    def coverage(self) -> coverage_rules.PrintCoverage:
        with unit_of_work(self.factory) as session:
            found = detection_status.print_coverage(session, self.printer.attempt.attempt_id)
            assert found is not None

            return found.coverage

    def missed(self) -> dict[str, int]:
        return {str(reason): count for reason, count in self.coverage().missed}
