"""Earlier versions, and proposing one again."""

from collections.abc import Iterator
from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.planner import removing, versions
from filamentry.planner.accepting.undo import undo_accepting
from filamentry.planner.calculating import requests
from filamentry.planner.explain import plan_views
from filamentry.planner.models import ProjectPlateRow
from filamentry.planner.plan_contracts import (
    CalculationKind,
    CalculationState,
    CauseCode,
    LeftOut,
    LeftOutBy,
    SeenNote,
    StoredPlan,
)
from filamentry.planner.plan_models import SeenNoteRow
from filamentry.planner.schemas_calculate import CalculationRequest, CalculationView
from filamentry.planner.schemas_plan import PlanSummaryView, TotalsView
from tests.test_planner_accept_support import Desk, draft_fields, new_desk, stand_in

pytestmark = pytest.mark.postgres


def _summary(session: Session, plan: StoredPlan) -> PlanSummaryView:
    return PlanSummaryView(
        plan_id=plan.plan_id,
        number=plan.number,
        title="First plan",
        state=plan.state,
        made_at=plan.made_at,
        accepted_at=plan.accepted_at,
        closed_at=plan.closed_at,
        totals=TotalsView.model_validate(plan.totals),
        is_demo=plan.is_demo,
    )


@pytest.fixture
def desk(session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[Desk]:
    stand_in(
        monkeypatch,
        plan_views,
        summary_of=_summary,
        rows_of=lambda session, plan: [],
        days_of=lambda session, plan: [],
        moves_between=lambda session, before, now: [],
    )
    yield new_desk(session, monkeypatch)


def numbers(session: Session) -> list[int | None]:
    found, total = versions.list_versions(session, limit=24, offset=0)
    assert total == len(found)

    return [one.number for one in found]


def test_only_what_was_accepted_or_turned_down_is_a_version(desk: Desk) -> None:
    replaced = desk.propose()
    first = desk.accept(desk.propose())
    second = desk.accept(desk.propose(desk.without("06")))
    desk.propose()

    assert numbers(desk.session) == [2, 1]

    assert second.event_id is not None
    undo_accepting(desk.session, OWNER, second.event_id)
    # An undone version stays.
    assert numbers(desk.session) == [2, 1]
    assert versions.read_version(desk.session, first.plan_id).propose_again is None

    with pytest.raises(NotFoundError):
        versions.read_version(desk.session, replaced)


def test_a_version_is_compared_with_the_one_before_it(desk: Desk) -> None:
    first = desk.accept()
    desk.session.add(SeenNoteRow(note=SeenNote.RETRY_RISK, key=str(desk.run("04"))))
    desk.session.flush()
    removing.remove_plan(desk.session, OWNER, first.plan_id)
    second = desk.accept(desk.propose(desk.without("06")))

    oldest = versions.read_version(desk.session, first.plan_id)
    newest = versions.read_version(desk.session, second.plan_id)

    assert (oldest.is_first, oldest.before) == (True, None)
    assert oldest.kept_risk_at is not None
    assert oldest.kept_risk_at <= utc_now()
    # Made without a plan, so compared with the version accepted before it.
    assert not newest.is_first
    assert newest.before is not None
    assert newest.before.reserved_g == 1209


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[CalculationRequest]:
    asked: list[CalculationRequest] = []

    def start(session: Session, request: CalculationRequest) -> CalculationView:
        asked.append(request)

        return CalculationView(
            calculation_id=uuid4(),
            kind=CalculationKind.PROPOSAL,
            state=CalculationState.WAITING,
            used_s=0,
            limit_s=60,
            outcome=None,
            proposal_id=None,
            is_proven=None,
            draft_was_saved=False,
            no_plan=None,
            nights=None,
            replaced_by=None,
        )

    monkeypatch.setattr(requests, "start_calculation", start)

    return asked


def test_proposing_again_takes_only_the_choices_that_differ(
    desk: Desk, asked: list[CalculationRequest]
) -> None:
    first = desk.accept()
    desk.accept(desk.propose(desk.without("06")))
    desk.scene.set_clock("2026-01-15 23:00")
    desk.scene.finish("01")

    again = versions.read_version(desk.session, first.plan_id).propose_again
    assert again is not None
    assert (again.can_propose, again.printed_since) == (True, 1)

    versions.propose_again(desk.session, OWNER, first.plan_id)

    [request] = asked
    assert (request.cause, request.proposal_id) == (CauseCode.EARLIER_VERSION, first.plan_id)
    [choice] = draft_fields(desk.session).values()
    assert (choice["kind"], UUID(choice["run_id"])) == ("spool", desk.run("06"))


def test_proposing_again_brings_back_a_plate_that_was_left_out_since(
    desk: Desk, asked: list[CalculationRequest]
) -> None:
    first = desk.accept()
    desk.leave_out("06")
    desk.accept(desk.propose(desk.without("06")))

    versions.propose_again(desk.session, OWNER, first.plan_id)

    assert len(asked) == 1
    choices = {one["kind"]: one for one in draft_fields(desk.session).values()}
    assert choices.keys() == {"spool", "left_out"}
    assert choices["left_out"]["run_id"] == str(desk.run("06"))
    assert choices["left_out"]["is_left_out"] is False


def test_proposing_again_leaves_out_what_the_owner_left_out_then(
    desk: Desk, asked: list[CalculationRequest]
) -> None:
    left_out = LeftOut(by=LeftOutBy.OWNER)
    first = desk.accept(
        desk.propose(
            desk.changed(
                lambda run: (
                    replace(run, place=None, lines=(), left_out=left_out)
                    if run.run_id == desk.run("06")
                    else run
                )
            )
        )
    )
    desk.accept(desk.propose())

    versions.propose_again(desk.session, OWNER, first.plan_id)

    [choice] = draft_fields(desk.session).values()
    assert (choice["kind"], choice["is_left_out"]) == ("left_out", True)


def test_a_plate_that_left_its_project_isnt_proposed_again(
    desk: Desk, asked: list[CalculationRequest]
) -> None:
    first = desk.accept()
    desk.accept(desk.propose(desk.without("06")))
    desk.session.execute(
        update(ProjectPlateRow)
        .where(ProjectPlateRow.plate_id == desk.scene.plates["06"])
        .values(is_removed=True)
    )

    versions.propose_again(desk.session, OWNER, first.plan_id)

    assert len(asked) == 1
    assert draft_fields(desk.session) == {}


def test_the_accepted_plan_isnt_proposed_again(desk: Desk) -> None:
    first = desk.accept()

    with pytest.raises(ConflictError):
        versions.propose_again(desk.session, OWNER, first.plan_id)
