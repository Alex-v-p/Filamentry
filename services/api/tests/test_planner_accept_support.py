"""Proposals of the enclosure to accept. Holds no tests."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4, uuid5

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEntry, ActivityFilter
from filamentry.planner import draft, plan_store
from filamentry.planner.accepting import accept as accepting
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import (
    AcceptedPlan,
    DraftKind,
    NewPlan,
    PlanRun,
)
from filamentry.planner.plan_models import DRAFT_ID, DraftChangeRow, DraftRow
from filamentry.planner.problem import basis
from filamentry.planner.schemas_draft import CopiesChange, LeftOutChange
from filamentry.printer import service as printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationState
from tests.planner_scene import PlannerScene, open_project

BLACKS = ("Black A", "Black B", "Black C", "Black D")
SPOOLS = (*BLACKS, "White")


def draft_version(session: Session) -> int:
    row = session.get(DraftRow, DRAFT_ID, populate_existing=True)

    return 0 if row is None else row.version


def draft_fields(session: Session) -> dict[str, Any]:
    return {row.field: row.value for row in session.scalars(select(DraftChangeRow))}


def added_print_id(
    project_id: UUID, plate_id: UUID, *, copy_number: int = 1, try_number: int = 1
) -> UUID:
    """The ID that a calculation gives to a print without a record, and the draft to a new copy."""
    return uuid5(project_id, f"{plate_id}:{copy_number}:{try_number}")


# --- Proposals ------------------------------------------------------------------------------------


@dataclass
class Desk:
    """The enclosure, and the plan of the design with its times. Another plan is made from that."""

    scene: PlannerScene
    plan: NewPlan
    changes: dict[str, Any] = field(default_factory=dict)

    @property
    def session(self) -> Session:
        return self.scene.session

    def of(self, session: Session) -> Desk:
        """The same for another session, such as in a thread."""
        return Desk(replace(self.scene, session=session), self.plan)

    def run(self, number: str) -> UUID:
        return self.scene.runs[number]

    def propose(
        self,
        plan: NewPlan | None = None,
        *,
        taken_over: Mapping[str, Any] | None = None,
        **values: Any,
    ) -> UUID:
        """Stores a proposal that was calculated from how everything is now. ``taken_over``: the
        pins of the accepted plan, which stand in no draft."""
        plan = replace(plan or self.plan, **values)
        self.session.flush()
        plan_store.lock_planner(self.session)
        printer.report_open_prints(self.session)

        return plan_store.store_proposal(
            self.session,
            replace(
                plan,
                basis=basis.basis_now(self.session),
                draft_version=draft_version(self.session),
                draft={**(taken_over or {}), **draft_fields(self.session)},
            ),
            self.scene.printer.clock_at or plan.runs[0].starts_at,  # type: ignore[arg-type]
        )

    def accept(self, plan_id: UUID | None = None) -> AcceptedPlan:
        """``plan_id`` None: the plan of the design, or what is in ``propose``."""
        plan_id = plan_id or self.propose()
        plan = plan_store.read_plan(self.session, plan_id)
        assert plan is not None

        return accepting.accept(self.session, OWNER, plan_id, seen_basis=plan.basis.fingerprint)

    def moved(self, **moves: str) -> NewPlan:
        """The plan with plates on another spool: ``moved(p01="Black C")``."""
        spool_of = {self.run(name[1:]): self.scene.spools[spool] for name, spool in moves.items()}

        return self.changed(
            lambda run: (
                replace(
                    run,
                    lines=tuple(replace(one, spool_id=spool_of[run.run_id]) for one in run.lines),
                )
                if run.run_id in spool_of
                else run
            )
        )

    def with_reserve(self, number: str, estimate_g: str, reserved_g: str, **values: Any) -> NewPlan:
        """The plan after the figures of one plate changed."""
        return self.changed(
            lambda run: (
                replace(
                    run,
                    lines=tuple(
                        replace(one, estimate_g=Decimal(estimate_g), reserved_g=Decimal(reserved_g))
                        for one in run.lines
                    ),
                    **values,
                )
                if run.run_id == self.run(number)
                else run
            )
        )

    def without(self, *numbers: str) -> NewPlan:
        gone = {self.run(number) for number in numbers}

        return replace(self.plan, runs=tuple(r for r in self.plan.runs if r.run_id not in gone))

    def changed(self, change: Callable[[PlanRun], PlanRun]) -> NewPlan:
        return replace(self.plan, runs=tuple(change(run) for run in self.plan.runs))

    def leave_out(self, number: str) -> None:
        change = LeftOutChange(kind=DraftKind.LEFT_OUT, run_id=self.run(number), is_left_out=True)
        draft.change_draft(self.session, [change])

    def choose_copies(self, number: str, copies: int) -> None:
        change = CopiesChange(
            kind=DraftKind.COPIES,
            project_id=self.scene.project_id,
            plate_id=self.scene.plates[number],
            copies=copies,
        )
        draft.change_draft(self.session, [change])

    def added(self, plan: NewPlan, number: str, spool: str, **about: int) -> NewPlan:
        """The plan with one more print of this plate, on this spool: ``copy_number=2`` or
        ``try_number=2``. It comes last."""
        [run] = [one for one in self.plan.runs if one.run_id == self.run(number)]
        last = max(one.place for one in plan.runs if one.place is not None)
        assert self.scene.project_id is not None
        one_more = replace(
            run,
            run_id=added_print_id(self.scene.project_id, run.plate_id, **about),
            place=last + 1,
            lines=tuple(replace(line, spool_id=self.scene.spools[spool]) for line in run.lines),
            **about,  # type: ignore[arg-type]
        )

        return replace(plan, runs=(*plan.runs, one_more))

    def reserved(self) -> dict[str, int]:
        return {name: int(self.scene.amounts(name)[1]) for name in SPOOLS}


# What the plan of the design reserves (D5, criterion 3).
DESIGN = {"Black A": 174, "Black B": 150, "Black C": 162, "Black D": 158, "White": 565}
NOTHING = dict.fromkeys(SPOOLS, 0)


def new_desk(session: Session, monkeypatch: pytest.MonkeyPatch) -> Desk:
    """Thursday 18:00, before the label: nothing is planned."""
    scene = open_project(session, monkeypatch)
    scene.set_clock("2026-01-15 18:00")

    return Desk(scene, scene.new_plan())


# --- What has to be true after every test ---------------------------------------------------------


def check_grams(session: Session, spool_ids: Mapping[str, UUID]) -> None:
    """Every reservation belongs to the accepted plan or to a print, and the sum per spool is what
    ``free_filament`` says. No spool promises more than it holds."""
    plan = plan_store.accepted_plan(session)
    planned = {run.run_id for run in plan.runs if run.place} if plan else set()
    run_ids = session.scalars(select(RunRow.id)).all()
    printed = {one.planned_run_id for one in printer.attempts_for_runs(session, run_ids)}
    held: dict[UUID, Decimal] = {}

    for run_id, found in spools.reservations_for_runs(session, run_ids).items():
        for one in found:
            if one.state in (ReservationState.HELD, ReservationState.AWAITING_SETTLEMENT):
                assert run_id in planned | printed
                spool_id = one.line.spool_id
                held[spool_id] = held.get(spool_id, Decimal(0)) + one.line.reserved_g

    for spool_id, free in spools.free_filament(session, list(spool_ids.values())).items():
        reservations = sum(
            (one.grams or Decimal(0) for one in free.holds if one.planned_run_id is not None),
            Decimal(0),
        )
        assert reservations == held.get(spool_id, 0)
        assert free.net_g is None or held.get(spool_id, 0) <= free.net_g


def plan_entries(session: Session) -> list[ActivityEntry]:
    """The newest first."""
    session.flush()
    found, _ = activity.list_events(session, ActivityFilter(target_types=("plan",)), limit=50)

    return found


def new_key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}
