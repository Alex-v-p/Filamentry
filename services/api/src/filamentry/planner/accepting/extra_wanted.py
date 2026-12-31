"""What new figures ask beyond the reservation of a planned print."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import PlanFigures
from filamentry.planner import plan_store
from filamentry.planner.accepting import history, holding
from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.engine.types import ReservePolicy
from filamentry.planner.plan_contracts import ExtraWanted
from filamentry.planner.plan_models import ApprovalRow


def in_another_filament(session: Session) -> set[UUID]:
    """Planned prints whose figures are those for the filament that the owner approved, and not
    those of the plate."""
    return set(session.scalars(select(ApprovalRow.run_id)))


def extra_wanted(session: Session) -> tuple[ExtraWanted, ...]:
    """Whoever says what is free for something new takes these off, until a new plan is accepted.
    ``spools`` doesn't know them."""
    plan = plan_store.accepted_plan(session)

    if plan is None:
        return ()

    held = holding.held_without_a_print(session)
    approved = in_another_filament(session)
    waiting = [
        run for run in history.planned(plan) if run.run_id in held and run.run_id not in approved
    ]
    figures = imports.figures_for_new_plan(session, sorted({run.plate_id for run in waiting}))
    # With the spare that the plan was made with: a later change of that never changes it.
    settings = plan.made_with.settings
    policy = ReservePolicy(factor=1 + settings.extra_percent / 100, fixed_g=settings.extra_g)
    found = []

    for run in waiting:
        current = figures[run.plate_id]

        if not isinstance(current, PlanFigures) or current.estimate_id == run.estimate_id:
            continue

        grams = {channel.channel: channel.grams for channel in current.channels}

        for line in held[run.run_id]:
            wanted_g = (
                None if line.channel is None else reserve_grams(grams.get(line.channel), policy)
            )

            if line.channel is not None and wanted_g is not None and wanted_g > line.reserved_g:
                found.append(
                    ExtraWanted(run.run_id, line.channel, line.spool_id, wanted_g - line.reserved_g)
                )

    return tuple(found)
