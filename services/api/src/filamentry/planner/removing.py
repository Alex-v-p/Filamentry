"""Removing the accepted plan, and taking prints out of it."""

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.imports import service as imports
from filamentry.planner import plan_store
from filamentry.planner.accepting import finishing, history, holding, plan_rows
from filamentry.planner.accepting.applying import hold_all, move_reservations
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import PlanRefusal, PlanState, StoredPlan
from filamentry.planner.schemas_accept import HeldSpoolView, PlanRemovedView, RemovePlanPreview
from filamentry.planner.schemas_plan import SpoolInPlan
from filamentry.printer import service as printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationLine, SpoolStock


@dataclass(frozen=True)
class _Removal:
    plan: StoredPlan
    # What comes free for new plates, without the spools that stay in use.
    freed: list[ReservationLine]
    # Of prints that run or aren't confirmed, in the order of the plan.
    kept: list[ReservationLine]
    still_in_use: list[UUID]


def preview_removal(session: Session) -> RemovePlanPreview:
    removal = _removal(session, _accepted(session))
    plates = {run.run_id: run.plate_id for run in removal.plan.runs}
    kept_runs = list(dict.fromkeys(line.planned_run_id for line in removal.kept))
    names = imports.plate_requirements(session, sorted({plates[one] for one in kept_runs}))
    stock = _stock(session, [*removal.freed, *removal.kept], removal.still_in_use)

    return RemovePlanPreview(
        plan_id=removal.plan.plan_id,
        freed_g=holding.total_g(removal.freed),
        freed=_per_spool(removal.freed, stock),
        kept_g=holding.total_g(removal.kept),
        kept=_per_spool(removal.kept, stock),
        kept_for=[names[plates[one]].name for one in kept_runs if plates[one] in names],
        still_in_use=[_spool_view(stock[one]) for one in removal.still_in_use],
    )


def remove_plan(session: Session, actor: Actor, plan_id: UUID) -> PlanRemovedView:
    """Frees the prints that haven't started. The projects stay open, and not planned."""
    plan_store.lock_planner(session)
    plan = _accepted(session)

    if plan.plan_id != plan_id:
        raise ConflictError(
            "Your plan was changed on another device.", code=PlanRefusal.ACCEPTED_ELSEWHERE
        )

    hold_all(session, plan)
    removal = _removal(session, plan)
    models = history.models_of(session, history.planned(plan))
    note = move_reservations(
        session, actor, release=holding.held_without_a_print(session).keys(), models=models
    )
    plan_rows.close(session, plan_id, PlanState.REMOVED, utc_now())
    what = history.names(models)
    history.record(
        session,
        actor,
        plan,
        action="plan.cancelled",
        sentence=t"Cancelled the plan for {what}",
        detail=note.detail or "Nothing was reserved any more.",
        note=note,
        items=(*models, history.plan_item(plan)),
    )

    return PlanRemovedView(
        freed_g=holding.total_g(removal.freed),
        kept_g=holding.total_g(removal.kept),
        has_open_project=bool(session.scalar(select(exists().where(ProjectRow.state == "open")))),
    )


def take_out_of_plan(session: Session, actor: Actor, run_ids: Collection[UUID]) -> bool:
    """For a project that is stopped (``stopping.py``): its prints leave the accepted plan and what
    hasn't started is freed. A plan with nothing left in it is finished.

    Requires ``plan_store.lock_planner``, taken before the row of the project. A print that
    started goes on outside the plan, linked to its plate, and keeps its hold. The caller writes
    the entry in the history. Returns whether the plan had one of them.
    """
    freed = holding.held_without_a_print(session).keys() & set(run_ids)

    if freed:
        move_reservations(session, actor, release=freed, models=())

    plan = plan_store.accepted_plan(session)

    if plan is None or not plan_rows.take_out(session, plan.plan_id, run_ids):
        return False

    finishing.finish_if_done(session, utc_now())

    return True


# --- What it would do -----------------------------------------------------------------------------


def _accepted(session: Session) -> StoredPlan:
    plan = plan_store.accepted_plan(session)

    if plan is None:
        raise ConflictError("There is no plan any more.", code=PlanRefusal.NO_ACCEPTED_PLAN)

    return plan


def _removal(session: Session, plan: StoredPlan) -> _Removal:
    waiting = holding.held_without_a_print(session)
    released = [line for lines in waiting.values() for line in lines]
    of_plan = holding.reserved_for(session, {run.run_id for run in plan.runs})
    place = {run.run_id: number for number, run in enumerate(plan.runs)}
    kept = sorted(
        (line for line in of_plan if line.planned_run_id not in waiting),
        key=lambda line: (place[line.planned_run_id], line.channel or 0),
    )
    still_in_use = _used_outside(session, plan, {line.spool_id for line in released})

    return _Removal(
        plan=plan,
        freed=[line for line in released if line.spool_id not in still_in_use],
        kept=kept,
        still_in_use=still_in_use,
    )


def _used_outside(session: Session, plan: StoredPlan, spool_ids: Collection[UUID]) -> list[UUID]:
    """The spools that a print outside the plan holds whole: nothing comes free there."""
    own = {
        attempt.attempt_id
        for attempt in printer.attempts_for_runs(session, [run.run_id for run in plan.runs])
    }

    return [
        spool_id
        for spool_id, free in spools.free_filament(session, sorted(spool_ids)).items()
        if any(hold.grams is None and hold.print_id not in own for hold in free.holds)
    ]


def _stock(
    session: Session, lines: Iterable[ReservationLine], also: Collection[UUID]
) -> dict[UUID, SpoolStock]:
    spool_ids = {line.spool_id for line in lines} | set(also)

    return {one.spool_id: one for one in spools.list_stock(session, sorted(spool_ids))}


def _per_spool(
    lines: Iterable[ReservationLine], stock: dict[UUID, SpoolStock]
) -> list[HeldSpoolView]:
    grams: defaultdict[UUID, Decimal] = defaultdict(Decimal)

    for line in lines:
        grams[line.spool_id] += line.reserved_g

    ordered = sorted(grams, key=lambda spool_id: stock[spool_id].code or "")

    return [HeldSpoolView(spool=_spool_view(stock[one]), grams=grams[one]) for one in ordered]


def _spool_view(stock: SpoolStock) -> SpoolInPlan:
    return SpoolInPlan(
        spool_id=stock.spool_id,
        label=stock.label,
        code=stock.code,
        colour_hex=stock.colour_hex,
    )
