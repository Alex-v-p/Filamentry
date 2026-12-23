"""What the owner could change when not everything fits. Every proposal is solved again.

Nothing here is applied: a proposal carries what it would change and the plan's difference. Only
proposals that place more runs than the plan as it stands are kept. Two kinds are not solved:
printing the rest first is the plan as it stands, and another colour has no figures yet.
"""

from collections.abc import Callable
from dataclasses import replace

from filamentry.planner.engine.ideas import Ideas
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.results import UNDECIDED_REASONS
from filamentry.planner.engine.types import (
    BlockerKind,
    PlanResult,
    Proposal,
    ProposalKind,
    ProposalOutcome,
)

type Solve = Callable[[Prepared, Meter], PlanResult]

# These ask the owner to give up a rule. The others add filament, a plate or a choice.
_GIVES_UP_A_RULE = {
    ProposalKind.ALLOW_OVERNIGHT,
    ProposalKind.MOVE_DEADLINE,
    ProposalKind.RELEASE_PIN,
}


def find_proposals(
    prepared: Prepared, result: PlanResult, solve: Solve, meter: Meter
) -> tuple[Proposal, ...]:
    most = prepared.problem.budget.most_proposals

    if most <= 0:
        return ()

    # Together the proposals may take as long as the plan itself.
    budget = meter.aside(meter.max_steps)
    stop_at = meter.tally.steps + meter.max_steps
    ideas = Ideas(prepared, result, budget)
    found: dict[str, Proposal] = {}

    # This one always works and costs nothing, so it keeps a place however hard the others are.
    rest_first = ideas.rest_first()
    room = most if rest_first is None else most - 1

    for idea in ideas.all():
        # Parts of a calculation have budgets of their own. The tally counts those too.
        if len(found) >= room or budget.exhausted or meter.tally.steps >= stop_at:
            break

        if idea.group in found:
            continue

        if idea.needs_figures:
            is_locked = idea.proposal.relaxes in prepared.problem.rules.locked
            found[idea.group] = replace(idea.proposal, relaxes_locked=is_locked)
            continue

        variant = prepared.changed_to(idea.problem)
        changed = solve(variant, budget.part(budget.max_steps // 6))

        if _places_more(result, changed):
            # A new spool can ask to move a pin.
            gives_up_a_rule = (
                idea.proposal.kind in _GIVES_UP_A_RULE
                or idea.proposal.relaxes is BlockerKind.SPOOL_PIN
            )
            locked = gives_up_a_rule and idea.proposal.relaxes in prepared.problem.rules.locked
            found[idea.group] = replace(
                idea.proposal, outcome=_outcome(result, changed), relaxes_locked=locked
            )

    proposals = list(found.values())

    if rest_first is not None:
        proposals.append(replace(rest_first, outcome=_outcome(result, result)))

    return tuple(proposals)


def _places_more(before: PlanResult, after: PlanResult) -> bool:
    if any(item.reason in UNDECIDED_REASONS for item in after.unplaced):
        return False

    left_out = {item.run_id for item in before.unplaced}
    still_out = {item.run_id for item in after.unplaced}

    return still_out < left_out


def _outcome(before: PlanResult, after: PlanResult) -> ProposalOutcome:
    old = before.totals
    new = after.totals
    had = {run.run_id for run in before.planned}

    finish_delta: int | None = None

    if old.last_print_finish_at is not None and new.last_print_finish_at is not None:
        difference = new.last_print_finish_at - old.last_print_finish_at
        finish_delta = int(difference.total_seconds())

    visits_delta: int | None = None

    if old.visits is not None and new.visits is not None:
        visits_delta = new.visits - old.visits

    return ProposalOutcome(
        status=after.status,
        last_print_finish_at=new.last_print_finish_at,
        project_complete_at=new.project_complete_at,
        visits=new.visits,
        reserved_g=new.reserved_g,
        unplaced_run_ids=tuple(item.run_id for item in after.unplaced),
        added_run_ids=tuple(run.run_id for run in after.planned if run.run_id not in had),
        finish_delta_s=finish_delta,
        visits_delta=visits_delta,
        reserved_delta_g=new.reserved_g - old.reserved_g,
    )
