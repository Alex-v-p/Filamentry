"""What the tests of calculating share: a stored draft, and a calculation without its process.

The draft belongs to another part of the planner. Its table and what ``used_changes`` promises are
fixed, so these tests write rows and read them back the same way.
"""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.planner import draft
from filamentry.planner.builds import pieces
from filamentry.planner.calculating.limits import LIMIT_S, budget_for
from filamentry.planner.calculating.new_plan import About, make_plan
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import PlanResult
from filamentry.planner.models import ProjectPlateRow
from filamentry.planner.plan_contracts import Cause, CauseCode, NewPlan, PlanRun
from filamentry.planner.plan_models import DRAFT_ID, DraftChangeRow, DraftRow, PlateLinkRow
from filamentry.planner.problem.build import PlanQuestion, ask, planner_now
from filamentry.planner.schemas_draft import DraftChange, field_of
from filamentry.printer import service as printer
from tests.planner_scene import MAIN_PLATES, PlannerScene


def use_the_draft_table(monkeypatch: pytest.MonkeyPatch) -> None:
    def used_changes(session: Session) -> dict[str, Any]:
        rows = session.scalars(select(DraftChangeRow).order_by(DraftChangeRow.changed_at))

        return {row.field: row.value for row in rows}

    monkeypatch.setattr(draft, "used_changes", used_changes)
    monkeypatch.setattr(pieces, "printed_before", lambda *_: [])


def add_fit_checks(scene: PlannerScene) -> None:
    """Those of the enclosure: the two tests go before everything, and the first rail pair before
    the other three."""
    session = scene.session
    rows = {
        row.plate_id: row.id
        for row in session.scalars(
            select(ProjectPlateRow).where(ProjectPlateRow.project_id == scene.project_id)
        )
    }
    tests = ("01", "02")
    rails = ("07", "08", "09")
    pairs = [(test, number) for test in tests for number in MAIN_PLATES if number not in tests]
    pairs += [("03", number) for number in rails]

    for before, after in pairs:
        for kind in ("order", "fit"):
            session.add(
                PlateLinkRow(
                    before_id=rows[scene.plates[before]],
                    after_id=rows[scene.plates[after]],
                    kind=kind,
                )
            )

    session.flush()


def change_draft(session: Session, *changes: DraftChange) -> None:
    row = session.get(DraftRow, DRAFT_ID)

    if row is None:
        session.add(DraftRow(id=DRAFT_ID))
    else:
        row.updated_at = printer.source_state(session).now

    for change in changes:
        session.merge(
            DraftChangeRow(
                field=field_of(change), kind=change.kind, value=change.model_dump(mode="json")
            )
        )

    session.flush()


def solve_here(session: Session, **options: Any) -> tuple[PlanQuestion, PlanResult]:
    question = ask(session, planner_now(session), budget=budget_for(LIMIT_S), **options)

    return question, plan(question.problem)


def new_plan(session: Session, **options: Any) -> NewPlan:
    question, result = solve_here(session, **options)

    return make_plan(session, question, result, About((Cause(CauseCode.CALCULATED_AGAIN),)))


def run_in(plan: NewPlan, run_id: UUID) -> PlanRun:
    return next(run for run in plan.runs if run.run_id == run_id)


def runs_by_number(scene: PlannerScene, plan: NewPlan) -> dict[str, PlanRun]:
    """The first copy of each plate of the enclosure."""
    return {number: run_in(plan, run_id) for number, run_id in scene.runs.items()}


def spool_names(scene: PlannerScene, plan: NewPlan) -> dict[str, str | None]:
    names = {spool_id: name for name, spool_id in scene.spools.items()}

    return {
        number: None
        if not run.lines or run.lines[0].spool_id is None
        else names[run.lines[0].spool_id]
        for number, run in runs_by_number(scene, plan).items()
    }
