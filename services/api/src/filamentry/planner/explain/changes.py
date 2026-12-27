"""The rule that can't be kept, and the smallest changes that would help (docs/design/D5.md)."""

from uuid import UUID

from filamentry.planner.engine.types import (
    Blocker,
    BlockerKind,
    PlanResult,
    Proposal,
    ProposalKind,
    ProposalOutcome,
)
from filamentry.planner.explain.names import PlanNames
from filamentry.planner.plan_contracts import BrokenRule, DraftKind, StoredPlan
from filamentry.planner.problem.build import PlanQuestion
from filamentry.planner.schemas_calculate import (
    NoPlanView,
    SmallestChangeKind,
    SmallestChangeView,
)
from filamentry.planner.schemas_draft import (
    DeadlineChange,
    DraftChange,
    LeftOutChange,
    OvernightChange,
)
from filamentry.planner.schemas_plan import BrokenRuleView, PlateView, TotalsView

MOST_CHANGES = 3

_RULES = {
    BlockerKind.NO_OVERNIGHT_RUNNING: BrokenRule.NO_OVERNIGHT,
    BlockerKind.OPERATOR_WINDOWS: BrokenRule.SWAP_HOURS,
    BlockerKind.HARD_DEADLINE: BrokenRule.DEADLINE,
    BlockerKind.PLACE_PIN: BrokenRule.PIN,
    BlockerKind.START_PIN: BrokenRule.PIN,
}
# Taking a pin away isn't one of the changes that the page offers: the pin stands in the draft.
_KINDS = {
    ProposalKind.LEAVE_OUT_OPTIONAL: SmallestChangeKind.LEAVE_OUT,
    ProposalKind.WEIGH_AGAIN: SmallestChangeKind.WEIGH_AGAIN,
    ProposalKind.LARGER_SPOOL: SmallestChangeKind.ADD_SPOOL,
    ProposalKind.SPLIT_PLATE: SmallestChangeKind.SPLIT_PLATE,
    ProposalKind.ALLOW_OVERNIGHT: SmallestChangeKind.ALLOW_ONCE,
    ProposalKind.MOVE_DEADLINE: SmallestChangeKind.MOVE_DEADLINE,
    ProposalKind.PRINT_REST_FIRST: SmallestChangeKind.PRINT_REST_FIRST,
    ProposalKind.OTHER_COLOUR: SmallestChangeKind.OTHER_COLOUR,
}


# --- No plan at all -------------------------------------------------------------------------------


def no_plan_view(names: PlanNames, question: PlanQuestion, result: PlanResult) -> NoPlanView:
    """Always with the plate, the rule, what is needed and what is there."""
    return NoPlanView(
        broken=[
            _broken_rule(names, plate, question, blocker)
            for blocker in result.blockers
            if blocker.blocks_everything and blocker.kind in _RULES
            for run_id in blocker.run_ids[:1]
            if (plate := names.plate_of(UUID(run_id))) is not None
        ]
    )


def _broken_rule(
    names: PlanNames, plate: PlateView, question: PlanQuestion, blocker: Blocker
) -> BrokenRuleView:
    # The engine counts the places over what is still to be printed, the page over all plates.
    started = question.started_places
    deadline_at = None

    if blocker.deadline_id is not None:
        deadline_at = question.book.projects[UUID(blocker.deadline_id)].deadline_at

    return BrokenRuleView(
        rule=_RULES[blocker.kind],
        plate=plate,
        needed_s=blocker.needed_s,
        available_s=blocker.available_s,
        deadline_at=deadline_at,
        earliest_at=blocker.earliest_at,
        earliest_is_proven=blocker.earliest_is_proven,
        place=None if blocker.place is None else blocker.place + started,
        possible_place=(
            None if blocker.possible_place is None else blocker.possible_place + started
        ),
        leave_out=(
            None
            if blocker.leave_out_run_id is None
            else names.plate_of(UUID(blocker.leave_out_run_id))
        ),
    )


# --- Smallest changes -----------------------------------------------------------------------------


def smallest_changes(
    names: PlanNames, question: PlanQuestion, plan: StoredPlan, result: PlanResult
) -> list[SmallestChangeView]:
    """At most three, the least change first. The engine calculated each of them for real, except
    another colour: that one needs new figures, so nothing is said about it."""
    views = [_change(names, question, plan, one) for one in result.proposals if one.kind in _KINDS]

    if len(views) <= MOST_CHANGES:
        return views

    # The plan as it stands always works, so it keeps its place.
    rest = [one for one in views if one.kind is SmallestChangeKind.PRINT_REST_FIRST]

    return [*[one for one in views if one not in rest][: MOST_CHANGES - len(rest)], *rest]


def _change(
    names: PlanNames, question: PlanQuestion, plan: StoredPlan, proposal: Proposal
) -> SmallestChangeView:
    run_ids = [UUID(run_id) for run_id in proposal.run_ids]
    outcome = proposal.outcome
    is_known_spool = proposal.spool_id is not None and proposal.kind is ProposalKind.WEIGH_AGAIN

    return SmallestChangeView(
        kind=_KINDS[proposal.kind],
        plates=[plate for run_id in run_ids if (plate := names.plate_of(run_id)) is not None],
        channel=proposal.channel,
        spool=names.spool(UUID(proposal.spool_id))
        if is_known_spool and proposal.spool_id is not None
        else None,
        colour_name=proposal.colour,
        minimum_g=proposal.minimum_g,
        deadline_at=proposal.move_deadline_to,
        project_id=None if proposal.deadline_id is None else UUID(proposal.deadline_id),
        changes=_as_draft(question, proposal, run_ids),
        totals=None if outcome is None else _totals(question, plan, outcome),
        ends_later_s=None if outcome is None else outcome.finish_delta_s,
        plates_added=[
            plate
            for run_id in (() if outcome is None else outcome.added_run_ids)
            if _is_run(run_id) and (plate := names.plate_of(UUID(run_id))) is not None
        ],
    )


def _is_run(run_id: str) -> bool:
    """A split plate gets names of the engine's own."""
    try:
        UUID(run_id)
    except ValueError:
        return False

    return True


def _as_draft(question: PlanQuestion, proposal: Proposal, run_ids: list[UUID]) -> list[DraftChange]:
    """What the draft gets. Empty: it is done somewhere else, such as weighing a spool."""
    if proposal.kind is ProposalKind.LEAVE_OUT_OPTIONAL:
        return [
            LeftOutChange(kind=DraftKind.LEFT_OUT, run_id=run_id, is_left_out=True)
            for run_id in run_ids
        ]

    if proposal.kind is ProposalKind.ALLOW_OVERNIGHT:
        runs = [question.book.runs[run_id] for run_id in run_ids]

        return [
            OvernightChange(
                kind=DraftKind.OVERNIGHT,
                project_id=run.project_id,
                plate_id=run.plate_id,
                overnight="always",
            )
            for run in runs
            if run.project_id is not None
        ]

    if proposal.kind is ProposalKind.MOVE_DEADLINE and proposal.deadline_id is not None:
        project = question.book.projects[UUID(proposal.deadline_id)]

        return [
            DeadlineChange(
                kind=DraftKind.DEADLINE,
                project_id=project.project_id,
                deadline_at=proposal.move_deadline_to,
                when_late="do_not_plan" if project.must_meet_deadline else "plan_anyway",
            )
        ]

    return []


def _totals(question: PlanQuestion, plan: StoredPlan, outcome: ProposalOutcome) -> TotalsView:
    planned = plan.totals.plates_planned + len(outcome.added_run_ids)
    held_by_started = sum(
        line.reserved_g
        for run in plan.runs
        if run.had_started
        for line in run.lines
        if line.reserved_g is not None
    )
    last = outcome.last_print_finish_at

    return TotalsView(
        plates_planned=planned,
        plates_total=max(plan.totals.plates_total, planned),
        reserved_g=outcome.reserved_g + held_by_started,
        print_s=None,
        swap_s=None,
        waiting_s=None,
        visits=outcome.visits,
        night_ends=None,
        spool_loads=None,
        last_print_ends_at=last,
        off_bed_at=question.off_bed_after(last),
        fastest_ends_at=None,
        fastest_visits=None,
    )
