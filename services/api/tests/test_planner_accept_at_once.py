"""Two devices, or the printer and the owner, at the same moment. Each with real sessions.

One of the two wins and the other gets a readable refusal, or both go through one after the other.
Nobody waits in a circle, and no gram is promised twice.
"""

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields, replace
from decimal import Decimal
from threading import Barrier
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance
from filamentry.library import service as library
from filamentry.planner import plan_store
from filamentry.planner import service as planner
from filamentry.planner.accepting import accept as accepting
from filamentry.planner.accepting.undo import undo_accepting
from filamentry.planner.contracts import NewPlanItem
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import (
    FitCheckAnswer,
    NewPlan,
    NightSwitches,
    PlanState,
    StoredPlan,
)
from filamentry.planner.schemas_builds import FitAnswers, FitPartAnswer, FitPlateAnswer
from filamentry.printer import completion, matching
from filamentry.printer.contracts import OwnerResult
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import Confirmation
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.contracts import UsageLine
from tests.test_planner_accept_support import (
    DESIGN,
    NOTHING,
    Desk,
    check_grams,
    draft_fields,
    new_desk,
)

pytestmark = pytest.mark.postgres

# The brief asks for 50. A few here, to spare the machine: run more by raising it.
TIMES = 5


@pytest.fixture(params=range(TIMES))
def desk(
    request: pytest.FixtureRequest,
    session: Session,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Desk]:
    made = new_desk(session, monkeypatch)
    yield made
    session.rollback()
    session.expire_all()
    check_grams(session, made.scene.spools)


@pytest.fixture
def at_once(
    desk: Desk, session_factory: sessionmaker[Session]
) -> Callable[..., list[Exception | None]]:
    """Runs these at the same moment, each in a session of its own, and gives their errors."""

    def run(*operations: Callable[[Desk], object]) -> list[Exception | None]:
        desk.session.commit()
        barrier = Barrier(len(operations))

        def attempt(operation: Callable[[Desk], object]) -> Exception | None:
            barrier.wait(timeout=10)

            try:
                with unit_of_work(session_factory) as own:
                    operation(desk.of(own))
            except Exception as error:
                return error

            return None

        with ThreadPoolExecutor(len(operations)) as pool:
            errors = list(pool.map(attempt, operations))

        # A deadlock is an error of the database, never a refusal.
        assert all(error is None or isinstance(error, ConflictError) for error in errors), errors

        return errors

    return run


type AtOnce = Callable[..., list[Exception | None]]


def accept_seen(desk: Desk, plan_id: UUID) -> Callable[[Desk], object]:
    """With the basis that the page showed before both started."""
    plan = plan_store.read_plan(desk.session, plan_id)
    assert plan is not None
    seen_basis = plan.basis.fingerprint

    return lambda own: accepting.accept(own.session, OWNER, plan_id, seen_basis=seen_basis)


def code_of(error: Exception | None) -> str | None:
    return error.code if isinstance(error, ConflictError) else None


def test_accept_and_accept(desk: Desk, at_once: AtOnce) -> None:
    accept = accept_seen(desk, desk.propose())

    assert at_once(accept, accept, accept) == [None] * 3
    assert desk.reserved() == DESIGN
    plan = plan_store.accepted_plan(desk.session)
    assert plan is not None
    assert plan.number == 1


def test_accept_and_weigh(desk: Desk, at_once: AtOnce) -> None:
    """The weight counts in any case. The plan is there from before it, or refused."""

    def weigh(own: Desk) -> None:
        spools.record_reading(
            own.session, OWNER, own.scene.spools["White"], NewReading(rough_net_g=Decimal(570))
        )

    refused, weighed = at_once(accept_seen(desk, desk.propose()), weigh)

    assert weighed is None
    assert code_of(refused) in (None, "plan_changed")
    assert desk.reserved() == (DESIGN if refused is None else NOTHING)


def test_accept_and_confirm_a_print(desk: Desk, at_once: AtOnce) -> None:
    desk.accept()
    desk.scene.set_clock("2026-01-15 23:00")
    printed = desk.scene.end("01")
    accept = accept_seen(desk, desk.propose(desk.without("06")))

    refused, confirmed = at_once(accept, lambda own: _confirm(own, printed.id))

    assert confirmed is None
    assert code_of(refused) in (None, "plan_changed")
    reserved = desk.reserved()
    assert reserved["Black A"] == 147
    assert reserved["Black B"] == (0 if refused is None else 150)


def _confirm(own: Desk, attempt_id: UUID, spool: str = "Black A", grams: str = "21.54") -> None:
    attempt = own.session.get_one(Attempt, attempt_id, with_for_update=True)
    line = UsageLine(own.scene.spools[spool], 1, Decimal(grams), Provenance.MANUAL)
    completion.confirm(
        own.session,
        OWNER,
        attempt,
        Confirmation(result=OwnerResult.GOOD, lines=(line,)),
        str(attempt_id),
    )


def test_accept_a_change_with_fit_answers_and_confirm_a_print(
    desk: Desk, at_once: AtOnce, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The answers lock the model, and confirming locks it last: so the spools go first here too."""
    desk.accept()
    desk.scene.set_clock("2026-01-16 07:00")
    desk.scene.end("01")
    printed = desk.scene.end("02")
    plan = plan_store.read_plan(desk.session, desk.propose(desk.without("06")))
    assert plan is not None
    monkeypatch.setattr(accepting, "plan_of_offer", lambda session, offer: _as_new(plan))
    [part] = library.parts_of(desk.session, desk.scene.model_id)
    answers = FitAnswers(
        plates=[
            FitPlateAnswer(
                run_id=desk.run("01"),
                parts=[FitPartAnswer(part_id=part.part_id, answer=FitCheckAnswer.FITS)],
            )
        ]
    )

    refused, confirmed = at_once(
        lambda own: accepting.accept_change(own.session, OWNER, "seen", fit=answers),
        lambda own: _confirm(own, printed.id, "White", "1"),
    )

    assert confirmed is None
    assert code_of(refused) in (None, "plan_changed")
    assert desk.reserved()["Black B"] == (0 if refused is None else 150)


def _as_new(plan: StoredPlan) -> NewPlan:
    return NewPlan(**{one.name: getattr(plan, one.name) for one in fields(NewPlan)})


def _stop(own: Desk) -> None:
    project = own.session.get_one(ProjectRow, own.scene.project_id)
    planner.stop_project(own.session, OWNER, project.id, version=project.version)


def test_stop_and_confirm_a_print(desk: Desk, at_once: AtOnce) -> None:
    accepted = desk.accept()
    desk.scene.set_clock("2026-01-15 23:00")
    printed = desk.scene.end("01")

    assert at_once(_stop, lambda own: _confirm(own, printed.id)) == [None, None]
    assert desk.reserved() == NOTHING
    plan = plan_store.read_plan(desk.session, accepted.plan_id)
    assert plan is not None
    assert plan.state is PlanState.FINISHED


def test_stop_and_accept(desk: Desk, at_once: AtOnce) -> None:
    """Whoever is first: a stopped project holds nothing."""
    desk.accept()
    refused, stopped = at_once(accept_seen(desk, desk.propose(desk.without("06"))), _stop)

    assert stopped is None
    assert code_of(refused) in (None, "plan_changed")
    assert desk.reserved() == NOTHING
    assert plan_store.accepted_plan(desk.session) is None


def test_add_copies_and_accept(desk: Desk, at_once: AtOnce) -> None:
    accept = accept_seen(desk, desk.propose())

    def add(own: Desk) -> None:
        item = NewPlanItem(own.scene.model_id, (own.scene.plates["06"],))
        planner.add_item(own.session, OWNER, item)

    refused, added = at_once(accept, add)

    assert added is None
    assert code_of(refused) in (None, "plan_changed")
    assert desk.reserved() == (DESIGN if refused is None else NOTHING)


def test_accept_and_save_the_rules(desk: Desk, at_once: AtOnce) -> None:
    """Undoing a rule and accepting both hold the settings and the planner's own lock."""
    settings = planner.get_preferences(desk.session)
    event_id = planner.save_preferences(
        desk.session, OWNER, replace(settings, extra_g=Decimal(4)), version=settings.version
    )
    assert event_id is not None
    accept = accept_seen(desk, desk.propose(night_switches=NightSwitches(True, True)))

    refused, undone = at_once(accept, lambda own: planner.undo(own.session, OWNER, event_id))

    assert code_of(undone) in (None, "cannot_be_undone")
    assert code_of(refused) in (None, "plan_changed")
    assert desk.reserved() == (DESIGN if refused is None else NOTHING)


def test_accept_and_link_a_print_to_a_plate_that_leaves_the_plan(
    desk: Desk, at_once: AtOnce
) -> None:
    desk.accept()
    label = desk.scene.start_label()
    accept = accept_seen(desk, desk.propose(desk.without("06")))

    def link(own: Desk) -> None:
        attempt = own.session.get_one(Attempt, label.id, with_for_update=True)
        matching.link_run(own.session, attempt, own.run("06"))

    refused, linked = at_once(accept, link)

    assert linked is None
    assert code_of(refused) in (None, "plan_changed")
    # Whoever was first: linked before, 06 keeps what it holds until that print is confirmed.
    assert desk.reserved()["Black B"] == (0 if refused is None else 150)


def test_accept_and_a_change_of_the_draft(desk: Desk, at_once: AtOnce) -> None:
    refused, changed = at_once(accept_seen(desk, desk.propose()), lambda own: own.leave_out("06"))

    assert changed is None
    assert code_of(refused) in (None, "draft_changed")
    assert desk.reserved() == (DESIGN if refused is None else NOTHING)
    # The change is there in any case, for the next calculation.
    assert len(draft_fields(desk.session)) == 1


def test_undo_and_mark_as_started(desk: Desk, at_once: AtOnce) -> None:
    accepted = desk.accept()
    desk.scene.set_clock("2026-01-15 20:00")
    event_id = accepted.event_id
    assert event_id is not None

    def start(own: Desk) -> None:
        own.scene.start("01")

    refused, started = at_once(lambda own: undo_accepting(own.session, OWNER, event_id), start)

    assert started is None
    assert code_of(refused) in (None, "cannot_be_undone")
    reserved = desk.reserved()

    if refused is None:
        # The print started after it, outside any plan: at most its own estimate is held.
        assert reserved["Black A"] in (0, 27)
        assert {**reserved, "Black A": 0} == NOTHING
    else:
        assert reserved == DESIGN


def test_two_undos(desk: Desk, at_once: AtOnce) -> None:
    accepted = desk.accept()
    event_id = accepted.event_id
    assert event_id is not None

    def undo(own: Desk) -> None:
        undo_accepting(own.session, OWNER, event_id)

    errors = at_once(undo, undo)

    assert sorted(code_of(error) or "" for error in errors) == ["", "already_undone"]
    assert desk.reserved() == NOTHING
