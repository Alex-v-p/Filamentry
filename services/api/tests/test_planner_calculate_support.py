"""What the tests of calculating share: a stored draft, and a calculation without its process.

The draft belongs to another part of the planner. Its table and what ``used_changes`` promises are
fixed, so these tests write rows and read them back the same way.
"""

from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.jobs import Lane, run_next_job
from filamentry.core.signals import Provenance
from filamentry.demo.data import at, fixed_id
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from filamentry.modules import build_job_registry
from filamentry.planner import draft, spool_choices, start_now
from filamentry.planner.builds import pieces
from filamentry.planner.calculating.limits import LIMIT_S, budget_for
from filamentry.planner.calculating.new_plan import About, make_plan
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import PlanResult
from filamentry.planner.follow.spoken_ends import keep_end
from filamentry.planner.models import ProjectPlateRow
from filamentry.planner.plan_contracts import Cause, CauseCode, NewPlan, PlanRun
from filamentry.planner.plan_models import DRAFT_ID, DraftChangeRow, DraftRow, PlateLinkRow
from filamentry.planner.problem.build import PlanQuestion, ask, planner_now
from filamentry.planner.schemas_draft import DraftChange, field_of
from filamentry.printer import service as printer
from filamentry.spools.models import ReservationRow
from tests.planner_scene import MAIN_PLATES, PlannerScene

PLANNER = "/api/v1/planner"


def use_the_draft_table(monkeypatch: pytest.MonkeyPatch) -> None:
    def used_changes(session: Session) -> dict[str, Any]:
        rows = session.scalars(select(DraftChangeRow).order_by(DraftChangeRow.changed_at))

        return {row.field: row.value for row in rows}

    monkeypatch.setattr(draft, "used_changes", used_changes)
    monkeypatch.setattr(pieces, "printed_before", lambda *_: [])
    # Nothing here has new figures, so no plate asks more than it holds.
    monkeypatch.setattr(start_now, "extra_wanted", lambda _: ())
    monkeypatch.setattr(spool_choices, "extra_wanted", lambda _: ())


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


def add_model(
    scene: PlannerScene, name: str, grams: str, minutes: int, *, white_g: str | None = None
) -> tuple[UUID, UUID]:
    """Another sample model with one black plate, or one in black and white. Returns the model and
    the plate."""
    session = scene.session
    moment = at("2026-01-14 19:20")
    channels = [ChannelRequirement(1, "PETG", "Black", None, Decimal(grams))]

    if white_g is not None:
        channels.append(ChannelRequirement(2, "PETG", "White", None, Decimal(white_g)))

    with imports.recorded_as_demo(moment):
        made = library.create_model(
            session, OWNER, NewModel(name), demo_id=fixed_id(f"calculate:{name}")
        )
        revision_id = library.add_revision(session, OWNER, NewRevision(made.part_id, "1"))
        plate_id = imports.create_plate(
            session,
            OWNER,
            NewPlate(
                model_id=made.model_id,
                name=name,
                contents=(PlateContent(revision_id, 1),),
                channels=tuple(channels),
                total_grams=sum((one.grams or Decimal(0) for one in channels), Decimal(0)),
                duration_s=minutes * 60,
                slicer_plate_id="1",
                provenance=Provenance.SLICER,
            ),
        )

    return made.model_id, plate_id


def the_label_ends(session: Session, moment: str = "2026-01-15 19:01") -> None:
    [label] = [one for one in printer.unsettled_prints(session) if one.planned_run_id is None]
    keep_end(session, label.attempt_id, at(moment))


def reservations(session: Session) -> list[tuple[Any, ...]]:
    """Every row about filament that is held. Calculating never touches one of them."""
    rows = session.scalars(select(ReservationRow).order_by(ReservationRow.id))

    return [(row.id, row.planned_run_id, row.spool_id, row.reserved_g, row.state) for row in rows]


def calculate(
    client: TestClient, factory: sessionmaker[Session], path: str = "/calculations", **body: Any
) -> dict[str, Any]:
    """Asks for it, lets the worker do it, and reads how it ended."""
    started = client.post(f"{PLANNER}{path}", json=body)
    assert started.status_code == 201, started.text
    run_next_job(factory, build_job_registry(), Lane.PLANNING)
    found = client.get(f"{PLANNER}/calculations/{started.json()['calculation_id']}")
    assert found.status_code == 200, found.text
    answer: dict[str, Any] = found.json()

    return answer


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


def question_of(session: Session) -> PlanQuestion:
    return ask(session, planner_now(session), budget=budget_for(LIMIT_S))
