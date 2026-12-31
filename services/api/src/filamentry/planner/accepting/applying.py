"""What accepting a plan does, once it is sure that the plan still holds. Undoing an undo does the
same again.

Everything is in one transaction, in the order of the locks: the planner, project rows, prints,
planned prints, spools (docs/architecture/README.md, "Plans").
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.core.errors import ConflictError
from filamentry.core.quantities import format_decimal
from filamentry.imports.contracts import EstimateState
from filamentry.planner import draft, plan_store
from filamentry.planner.accepting import holding, rules
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import ChangedInput, NewPlan, PlanRefusal, PlanRun
from filamentry.planner.plan_models import DraftChangeRow
from filamentry.planner.problem.added_prints import add_missing_prints
from filamentry.printer import service as printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationLine, ReservationNote

# Refusals of ``spools`` that mean: the plan was made from something that is different by now.
_CHANGED_BY = {
    "stock_changed": ChangedInput.WEIGHT,
    "spool_retired": ChangedInput.WEIGHT,
    "spool_not_found": ChangedInput.WEIGHT,
    "run_has_a_print": ChangedInput.PRINT,
    "reservation_awaiting_settlement": ChangedInput.PRINT,
    "run_already_settled": ChangedInput.PRINT,
}


@dataclass(frozen=True)
class Applied:
    note: ReservationNote
    # For Undo (``PlanRow.before_accepting``).
    before: dict[str, Any]
    changed_switches: list[str]


def hold_all(
    session: Session, plan: NewPlan, *, also_runs: Collection[UUID] = ()
) -> dict[UUID, int]:
    """Locks everything that accepting or undoing this plan can change, in the order of the
    architecture, and returns the stock number of every spool. ``also_runs``: planned prints of
    neither plan that get filament back.

    Taken before anything is compared, so what is compared is what is reserved on, and no print of
    the plan starts in between.
    """
    accepted = plan_store.accepted_plan(session)
    runs = [*plan.runs, *(accepted.runs if accepted else ())]
    project_ids = {run.project_id for run in runs if run.project_id is not None}
    session.scalars(
        select(ProjectRow.id)
        .where(ProjectRow.id.in_(project_ids))
        .order_by(ProjectRow.id)
        .with_for_update()
    ).all()

    run_ids = sorted(
        {
            *(run.run_id for run in runs),
            *holding.held_without_a_print(session),
            *also_runs,
        }
    )
    printer.report_open_prints(
        session,
        {one.attempt_id for one in printer.attempts_for_runs(session, run_ids)},
        planned_run_ids=run_ids,
    )
    stock = spools.stock_for_plan(session, planned_runs=run_ids)

    return {spool_id: one.revision for spool_id, one in stock.items()}


def refuse_changed(changed: Sequence[ChangedInput], context: Mapping[str, Any]) -> ConflictError:
    if ChangedInput.DRAFT in changed:
        return ConflictError(
            "Your choices changed after this plan was made. Calculate it again.",
            code=PlanRefusal.DRAFT_CHANGED,
        )

    return ConflictError(
        "Something changed after this plan was made. Calculate it again.",
        code=PlanRefusal.PLAN_CHANGED,
        context={**context, "changed": [one.value for one in changed]},
    )


def apply(
    session: Session,
    actor: Actor,
    plan: NewPlan,
    *,
    models: Sequence[LinkedItem],
    revisions: Mapping[UUID, int] | None = None,
    unchanged_since: Mapping[UUID, int] | None = None,
) -> Applied:
    """Stores the choices of the plan and moves the reservations. The plan's state is up to the
    caller. Requires ``hold_all``."""
    held = holding.held_without_a_print(session)
    lines = holding.lines_to_reserve(session, plan.runs)
    _refuse_old_figures(plan.runs, held, lines)

    from_the_draft = _from_the_draft(session, plan)
    # The record of a second try has to be there already, because the draft can be about it. Those
    # of added copies are made by the draft, so that Undo takes them away with it.
    add_missing_prints(session, [run for run in plan.runs if run.try_number > 1])
    draft_before = draft.store_in_projects(session, plan.draft) if plan.draft else {}
    _refuse_without_a_record(session, plan.runs)
    rules_before = rules.save(session, actor, plan)
    note = move_reservations(
        session,
        actor,
        release=held.keys() | {line.planned_run_id for line in lines},
        reserve=lines,
        models=models,
        revisions=revisions,
        unchanged_since=unchanged_since,
    )

    before = {
        "draft": draft_before,
        "from_the_draft": from_the_draft,
        "rules": rules_before,
        "held": holding.as_stored(line for of_run in held.values() for line in of_run),
        "stock_after": holding.stored_revisions(session),
        **reserved_now(session, plan.runs),
    }

    return Applied(note, before, rules.changed_switches(rules_before))


def _refuse_without_a_record(session: Session, runs: Sequence[PlanRun]) -> None:
    """Nothing could free the filament of such a print again, or start it."""
    planned = {run.run_id for run in runs if run.place is not None and not run.had_started}
    unknown = holding.without_a_record(session, planned)

    if unknown:
        raise refuse_changed(
            [ChangedInput.PROJECT], {"planned_run_ids": sorted(str(one) for one in unknown)}
        )


def _from_the_draft(session: Session, plan: NewPlan) -> dict[str, Any]:
    """The choices of this plan that stand in the draft now, so that Undo can put them back there.

    The others never were in it: the pins that the plan took over from the plan before it, and a
    change that was only previewed.
    """
    rows = session.scalars(select(DraftChangeRow).where(DraftChangeRow.field.in_(plan.draft)))

    return {row.field: row.value for row in rows if row.value == plan.draft[row.field]}


def move_reservations(
    session: Session,
    actor: Actor,
    *,
    release: Collection[UUID],
    reserve: Sequence[ReservationLine] = (),
    models: Sequence[LinkedItem],
    revisions: Mapping[UUID, int] | None = None,
    unchanged_since: Mapping[UUID, int] | None = None,
) -> ReservationNote:
    """All in one step, or a refusal in the words of a plan."""
    try:
        return spools.replace_reservations(
            session,
            actor,
            release_runs=sorted(release),
            reserve=reserve,
            expected_revisions=revisions,
            models=models,
            unchanged_since=unchanged_since,
        )
    except ConflictError as refusal:
        changed = _CHANGED_BY.get(refusal.code)

        if changed is None:
            raise

        raise refuse_changed([changed], refusal.context) from refusal


def reserved_now(session: Session, runs: Sequence[PlanRun]) -> dict[str, Any]:
    """What the plan holds, for the answer of accepting it, also of a repeat."""
    lines = holding.reserved_for(session, {run.run_id for run in runs})

    return {
        "reserved_g": format_decimal(sum((line.reserved_g for line in lines), Decimal(0))),
        "spools": len({line.spool_id for line in lines}),
    }


def _refuse_old_figures(
    runs: Sequence[PlanRun],
    held: Mapping[UUID, Sequence[ReservationLine]],
    lines: Sequence[ReservationLine],
) -> None:
    """Only current figures are newly reserved, whatever the calculation did. A plate that keeps
    what it holds may have an old estimate, and so has the repeat after a fit check."""
    old = {
        run.run_id
        for run in runs
        if run.estimate_state is not EstimateState.CURRENT and not run.is_placeholder
    }

    for line in lines:
        keeps_it = any(
            (one.spool_id, one.channel) == (line.spool_id, line.channel)
            and line.reserved_g <= one.reserved_g
            for one in held.get(line.planned_run_id, ())
        )

        if line.planned_run_id in old and not keeps_it:
            raise refuse_changed(
                [ChangedInput.ESTIMATE], {"planned_run_id": str(line.planned_run_id)}
            )
