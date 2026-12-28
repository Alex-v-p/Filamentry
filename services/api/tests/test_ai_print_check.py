"""The print check at the steps of the recording, and at a printer that is off, paused or silent.

The order of the titles has its own tests (``test_ai_rules_print_check``).
"""

from datetime import datetime

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import print_check
from filamentry.ai.contracts import DetectionSource
from filamentry.ai.models import DetectionSwitch
from filamentry.ai.print_check_rules import Handling, PrintCheckTitle, PrinterSays
from filamentry.ai.schemas_ask import PrintCheckOut
from filamentry.alerts.models import Incident
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.database import unit_of_work
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind
from filamentry.printer.models import Attempt
from filamentry.printer.observer import Observation
from tests.test_ai_detection_support import turn_on
from tests.test_printer_support import Others, others, printer_settings, replay_requests

pytestmark = pytest.mark.postgres
__all__ = ["others", "printer_settings", "replay_requests"]

Factory = sessionmaker[Session]


@pytest.fixture
def recording(
    session_factory: Factory, others: Others, replay_requests: list[httpx.Request]
) -> Factory:
    turn_on(session_factory, DetectionSource.DEMO)

    return session_factory


def _play(factory: Factory, step: int) -> None:
    """Follows the recording up to and including this step; the first look is at step 0."""
    loop = Observation()

    for _ in range(step + 1):
        loop.run(factory)


def _check(factory: Factory) -> PrintCheckOut:
    with unit_of_work(factory) as session:
        return print_check.check_print(session, None)


def _clock(moment: datetime | None) -> str | None:
    return None if moment is None else f"{moment.astimezone(local_timezone()):%H:%M:%S}"


def _numbers(check: PrintCheckOut) -> tuple[int, int]:
    assert check.coverage is not None

    return check.coverage.checked, check.coverage.expected


def test_c13_at_step_7_there_is_something_to_look_at(recording: Factory) -> None:
    _play(recording, 7)
    check = _check(recording)

    assert check.title is PrintCheckTitle.POSSIBLE_PROBLEM
    assert _clock(check.picture_taken_at) == "18:31:30" and check.has_picture
    assert (check.printer.says, check.printer.percent) == (PrinterSays.PRINTING, 48)
    assert check.printer.is_fresh
    assert _numbers(check) == (42, 61)
    assert [one.kind for one in check.open_problems] == ["loose_strands", "lifted_corner"]
    assert (_clock(check.open_problems[1].last_seen_at) or "").startswith("18:11")
    assert not check.may_say_nothing_unusual


def test_c13_at_step_8_there_is_no_contact(recording: Factory) -> None:
    _play(recording, 8)
    check = _check(recording)

    assert check.title is PrintCheckTitle.NO_CONTACT
    assert "lifted_corner" in [one.kind for one in check.open_problems]


def test_c13_at_step_9_the_printer_reports_a_failure(recording: Factory) -> None:
    _play(recording, 9)
    check = _check(recording)

    assert check.title is PrintCheckTitle.PRINTER_FAILURE
    assert _numbers(check) == (42, 61)
    assert check.coverage is not None and check.coverage.claim == "until_last_status"
    assert {one.kind for one in check.open_problems} == {"loose_strands", "lifted_corner"}
    # Nobody saw the end.
    assert check.printer.ended_at is None


def test_c22_at_step_5_the_status_is_old_and_an_answer_makes_the_corner_earlier(
    recording: Factory,
) -> None:
    _play(recording, 5)
    check = _check(recording)

    assert check.title is PrintCheckTitle.POSSIBLE_PROBLEM
    assert not check.printer.is_fresh and check.printer.percent == 28
    assert (_clock(check.printer.last_status_at) or "").startswith("18:21")

    with unit_of_work(recording) as session:
        for incident in session.scalars(select(Incident).where(Incident.code == "lifted_corner")):
            incident.answer = "dismissed"
            incident.handled_at = utc_now()

    answered = _check(recording)
    assert answered.title is PrintCheckTitle.ONLY_CAMERA
    assert [one.handling for one in answered.earlier_problems] == [Handling.LOOKS_FINE]
    assert not answered.may_say_nothing_unusual


def test_c33_without_a_printer_it_never_says_that_nothing_is_printing(
    session_factory: Factory,
) -> None:
    assert _check(session_factory).title is PrintCheckTitle.NO_PRINTER


def test_c33_while_watching_is_paused_nobody_knows_what_the_printer_does(
    recording: Factory,
) -> None:
    _play(recording, 8)

    with unit_of_work(recording) as session:
        followed = printer.followed_printer(session, SourceKind.DEMO)
        assert followed is not None
        followed.paused = True

    check = _check(recording)
    assert (check.title, check.printer.says) == (
        PrintCheckTitle.PRINTER_UNKNOWN,
        PrinterSays.NOT_WATCHING,
    )


def test_a_print_that_ended_is_not_judged_by_what_the_printer_does_now(
    recording: Factory,
) -> None:
    _play(recording, 9)

    with unit_of_work(recording) as session:
        first = session.scalars(select(Attempt).order_by(Attempt.created_at)).first()
        assert first is not None
        check = print_check.check_print(session, first.id)

    assert check.title is PrintCheckTitle.PRINTER_FAILURE
    assert check.about is not None and check.about.is_demo


def test_with_detection_off_the_print_is_not_checked(
    session_factory: Factory, others: Others, replay_requests: list[httpx.Request]
) -> None:
    with unit_of_work(session_factory) as session:
        session.merge(
            DetectionSwitch(source=DetectionSource.DEMO, is_on=False, changed_at=utc_now())
        )

    # Before the recording has a finding: an open one would be the title.
    _play(session_factory, 1)
    check = _check(session_factory)

    assert check.title is PrintCheckTitle.NOT_CHECKED
    assert not check.may_say_nothing_unusual
