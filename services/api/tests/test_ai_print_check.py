"""The print check at the steps of the recording, and at a printer that is off, paused or silent.

The order of the titles has its own tests (``test_ai_rules_print_check``).
"""

from datetime import datetime, timedelta
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import print_check
from filamentry.ai.contracts import DetectionSource
from filamentry.ai.models import DetectionSwitch
from filamentry.ai.print_check_rules import Handling, PrintCheckTitle, PrinterSays
from filamentry.ai.schemas_ask import PrintCheckOut
from filamentry.alerts.models import Incident
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from filamentry.printer import attempts
from filamentry.printer import service as printer
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState, PrinterStatus, SourceKind
from filamentry.printer.models import Attempt
from filamentry.printer.observer import Observation
from filamentry.printer.schemas import HeaderResult
from tests.test_ai_detection_support import turn_on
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
    ended = check.ended
    assert ended is not None and (ended.result, ended.end_seen) == (HeaderResult.FAILED, False)
    assert ended.owner_result is None
    assert (_clock(ended.last_printing_at) or "").startswith("18:31")
    assert (_clock(ended.first_after_at) or "").startswith("18:36")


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
    assert check.printer.percent == 51 and not check.printer.is_fresh


# ── An older print, or one that no printer reported ─────────────────────────────────────────────
@pytest.fixture
def own_bench(bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch) -> Bench:
    """The scripted printer is the owner's own, and the one that is followed."""
    monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")
    get_settings.cache_clear()

    return bench


def _check_of(factory: Factory, attempt_id: UUID | None) -> PrintCheckOut:
    with unit_of_work(factory) as session:
        return print_check.check_print(session, attempt_id)


def _attempt_named(factory: Factory, name: str) -> UUID:
    with unit_of_work(factory) as session:
        return session.scalars(select(Attempt.id).where(Attempt.label == name)).one()


def _log_failed_print(factory: Factory) -> UUID:
    new = NewAttempt(AttemptState.FAILED, name="By hand")

    with unit_of_work(factory) as session:
        return attempts.log(session, OWNER, new, "by hand").id


def _fail_unseen(bench: Bench) -> None:
    """The first print is last seen at 51 %, and has failed at the next contact."""
    bench.see(look(0, job="job-1", label="First", progress=50))
    bench.see(look(10, job="job-1", label="First", progress=51))
    bench.see(look(300, PrinterStatus.FAILED, job="job-1", label="First", progress=None))


def test_an_older_print_never_gets_the_figures_of_the_one_that_runs(own_bench: Bench) -> None:
    _fail_unseen(own_bench)
    own_bench.see(look(400, job="job-2", label="Second", progress=12))

    first = _check_of(own_bench.factory, _attempt_named(own_bench.factory, "First"))
    assert first.title is PrintCheckTitle.PRINTER_FAILURE
    assert first.about is not None and first.about.name == "First"
    assert (first.printer.says, first.printer.percent) == (PrinterSays.FAILED, 51)
    assert first.printer.last_status_at == START + timedelta(seconds=300)
    assert not first.printer.is_fresh and first.printer.ended_at is None
    assert first.ended is not None and not first.ended.end_seen
    assert first.ended.last_printing_at == START + timedelta(seconds=10)
    assert first.ended.first_after_at == START + timedelta(seconds=300)

    second = _check_of(own_bench.factory, _attempt_named(own_bench.factory, "Second"))
    assert (second.printer.says, second.printer.percent) == (PrinterSays.PRINTING, 12)
    assert second.printer.is_fresh and second.ended is None


def test_a_failed_print_is_still_named_when_the_printer_is_idle(own_bench: Bench) -> None:
    _fail_unseen(own_bench)
    own_bench.see(look(400, PrinterStatus.IDLE, progress=None))
    check = _check_of(own_bench.factory, None)

    assert (check.title, check.printer.says) == (
        PrintCheckTitle.NOTHING_PRINTING,
        PrinterSays.IDLE,
    )
    assert check.about is not None and check.about.name == "First"
    assert check.ended is not None and check.ended.result is HeaderResult.FAILED
    assert check.ended.owner_result is None and not check.ended.end_seen


@pytest.mark.parametrize("status", [PrinterStatus.FAILED, PrinterStatus.IDLE])
def test_a_print_logged_by_hand_is_not_judged_by_the_printer(
    own_bench: Bench, status: PrinterStatus
) -> None:
    _fail_unseen(own_bench)
    own_bench.see(look(400, status, job="job-1", label="First", progress=None))
    logged_id = _log_failed_print(own_bench.factory)
    check = _check_of(own_bench.factory, logged_id)

    # The owner said that it failed, not the printer.
    assert check.title is PrintCheckTitle.NO_PICTURE
    assert check.about is not None and (check.about.id, check.about.name) == (logged_id, "By hand")
    assert (check.printer.says, check.printer.percent) == (PrinterSays.UNKNOWN, None)
    assert check.printer.last_status_at is None
    assert check.ended is not None and check.ended.result is HeaderResult.FAILED
    # Logged without an end.
    assert (check.ended.first_after_at, check.ended.end_seen) == (None, False)


def test_a_failure_without_a_record_has_the_words_of_the_printer(own_bench: Bench) -> None:
    own_bench.see(look(0, PrinterStatus.FAILED, label="Never seen"))
    check = _check_of(own_bench.factory, None)

    assert check.title is PrintCheckTitle.PRINTER_FAILURE and check.about is None
    assert check.ended is not None
    assert (check.ended.name, check.ended.result) == ("Never seen", HeaderResult.FAILED)


def test_with_detection_off_the_print_is_not_checked(
    session_factory: Factory, replay_requests: list[httpx.Request]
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
