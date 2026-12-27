"""How the problem of a row stands, one test per word of D7 "Inbox order" (C39)."""

from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER, LinkedItem
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import (
    AlertCategory,
    AlertCode,
    AlertSignal,
    Severity,
    SpoolSubject,
    VisitForecast,
)
from filamentry.core.clock import utc_now
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt, Printer
from tests.test_alerts_support import at

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]
type Outcome = Callable[[Callable[[Session], object]], str | None]

WHITE = SpoolSubject(spool_id=uuid4(), name="White", code="W-02")
PLATE = LinkedItem("plate", uuid4(), "plate 09")
KEY = "synthetic"

CAMERA = (AlertCategory.CAMERA_INTERRUPTED, AlertCode.CAMERA_LOST)
STATUS = (AlertCategory.TELEMETRY_INTERRUPTED, AlertCode.STATUS_LOST)
PAUSED = (AlertCategory.NEEDS_ATTENTION, AlertCode.PRINTER_PAUSED)
NOZZLE = (AlertCategory.TEMPERATURE, AlertCode.NOZZLE_DROPPED)
FINISH = (AlertCategory.FINISH_SHIFTED, AlertCode.FINISH_MOVED)
FAILED = (AlertCategory.PRINTER_FAILURE, AlertCode.PRINT_FAILED)
CANCELLED = (AlertCategory.PRINT_CANCELLED, AlertCode.PRINT_CANCELLED)
ENDED = (AlertCategory.PRINT_FINISHED, AlertCode.PRINT_FINISHED)

_EVIDENCE: dict[AlertCode, dict[str, Any]] = {
    AlertCode.NOZZLE_DROPPED: {"nozzle_c": 205, "before_c": 235},
    AlertCode.FINISH_MOVED: {
        "finishes": [
            {"finish_at": at(61).isoformat(), "seen_at": None},
            {"finish_at": at(76).isoformat(), "seen_at": at(0).isoformat()},
        ]
    },
}


def _report(
    session: Session, sort: tuple[AlertCategory, AlertCode], minute: float = 0, **more: Any
) -> None:
    category, code = sort
    alerts.report(
        session,
        AlertSignal(
            finding_key=f"{KEY}:{minute}",
            incident_key=KEY,
            category=category,
            severity=Severity.WARNING,
            title="",
            detail="",
            observed_at=at(minute),
            evidence=_EVIDENCE.get(code, {}),
            code=code,
            **more,
        ),
    )


@pytest.fixture
def outcome(session_factory: Factory, client: TestClient) -> Outcome:
    def after(happen: Callable[[Session], object]) -> str | None:
        with session_factory.begin() as session:
            happen(session)

        [row] = client.get("/api/v1/inbox", params={"when": "all"}).json()["items"]
        found: str | None = row["outcome"]

        return found

    return after


@pytest.mark.parametrize(
    ("sort", "is_open", "ended", "is_ended"),
    [
        (CAMERA, "still_lost", {}, "camera_back"),
        (STATUS, "still_lost", {}, "status_back"),
        (PAUSED, "needs_you", {"went_on": True}, "went_on"),
        (PAUSED, "needs_you", {"print_ended": True}, "print_ended"),
        # Without a status of the printer nobody knows how warm it is now.
        (NOZZLE, "unknown_now", {"back_c": 234}, "normal_again"),
        (NOZZLE, "unknown_now", {"print_ended": True}, "print_ended"),
        # Nobody compared it with the hours.
        (FINISH, None, {"print_ended": True}, "print_ended"),
    ],
)
def test_a_problem_and_how_it_ended(
    outcome: Outcome,
    sort: tuple[AlertCategory, AlertCode],
    is_open: str | None,
    ended: dict[str, Any],
    is_ended: str,
) -> None:
    assert outcome(lambda session: _report(session, sort)) == is_open
    assert outcome(lambda session: alerts.resolve(session, KEY, at(5), facts=ended)) == is_ended


def test_a_nozzle_is_still_low_while_the_printer_says_so(outcome: Outcome) -> None:
    def happen(session: Session) -> None:
        now = utc_now()
        printer = Printer(
            key="scripted",
            provider="scripted",
            display_name="Test printer",
            simulated=False,
            verified_hardware=False,
            capabilities={},
            signals={
                "status": {
                    "value": "printing",
                    "observed_at": now.isoformat(),
                    "reported": "fresh",
                    "was_seen": True,
                }
            },
            last_observed_at=now,
        )
        session.add(printer)
        session.flush()
        _report(session, NOZZLE, printer_id=printer.id)

    assert outcome(happen) == "still_low"


def test_lost_again_and_back(outcome: Outcome) -> None:
    def lost_twice(session: Session) -> None:
        _report(session, CAMERA)
        alerts.recovering(session, KEY, at(2))
        _report(session, CAMERA, 4)

    assert outcome(lost_twice) == "lost_again"
    # "Back, closes after 60 s without problems" is a status.
    assert outcome(lambda session: alerts.recovering(session, KEY, at(6))) is None


def test_no_outcome_when_nobody_watched_the_end(outcome: Outcome) -> None:
    def pause_watching(session: Session) -> None:
        _report(session, CAMERA)
        alerts.stop_watching(session, KEY, at(5))

    assert outcome(pause_watching) is None


def _finish(session: Session, minute: float, needed: float) -> None:
    alerts.report_visit(
        session,
        VisitForecast(
            visit_key="synthetic",
            window_start_at=at(60),
            window_end_at=at(120),
            needed_at=at(needed),
            observed_at=at(minute),
        ),
    )


def test_a_finish_against_the_hours(outcome: Outcome) -> None:
    assert outcome(lambda session: _finish(session, 1, 150)) == "outside_your_hours"
    assert outcome(lambda session: _finish(session, 2, 100)) == "fits_again"


def test_a_finish_that_moved_within_the_hours_needs_nothing(outcome: Outcome) -> None:
    hours = {"fits": True, "needed_at": at(76).isoformat()}

    def moved(session: Session) -> None:
        _report(session, FINISH)
        alerts.note_facts(session, KEY, hours)

    assert outcome(moved) == "no_action_needed"


def test_a_short_spool(outcome: Outcome) -> None:
    def short(session: Session) -> None:
        alerts.report_short_spool(session, WHITE, Decimal(16), (PLATE,), at(0))

    assert outcome(short) == "does_not_fit"
    fits = outcome(lambda session: alerts.spool_fits_again(session, WHITE.spool_id, at(1)))
    assert fits == "fits_again"


@pytest.mark.parametrize("how", ["weighed", "confirmed"])
def test_a_reminder(outcome: Outcome, how: Any) -> None:
    reminder_id = uuid4()
    asked = outcome(
        lambda session: alerts.report_reminder(session, reminder_id, WHITE, None, at(0))
    )

    assert asked == "your_reminder"
    assert outcome(lambda session: alerts.reminder_done(session, reminder_id, how, at(1))) == how


@pytest.mark.parametrize("how", ["planned", "kept_out", "no_longer_fits"])
def test_room_in_the_plan(outcome: Outcome, how: Any) -> None:
    told = outcome(lambda session: alerts.report_room(session, PLATE.id, PLATE, at(0)))

    assert told == "no_action_needed"
    assert outcome(lambda session: alerts.room_gone(session, PLATE.id, how, at(1))) == how


def test_how_a_print_ended(outcome: Outcome) -> None:
    print_id = uuid4()

    assert outcome(lambda session: _report(session, FAILED, attempt_id=print_id)) == (
        "result_not_noted"
    )
    assert outcome(lambda session: alerts.handle_print_result(session, OWNER, print_id)) is None


@pytest.mark.parametrize(("sort", "word"), [(CANCELLED, "cancelled"), (ENDED, None)])
def test_an_end_that_is_no_problem(
    outcome: Outcome, sort: tuple[AlertCategory, AlertCode], word: str | None
) -> None:
    def ended(session: Session) -> None:
        attempt = Attempt(origin=AttemptOrigin.MANUAL, state=AttemptState.CANCELLED)
        session.add(attempt)
        session.flush()
        _report(session, sort, attempt_id=attempt.id)

    assert outcome(ended) == word
