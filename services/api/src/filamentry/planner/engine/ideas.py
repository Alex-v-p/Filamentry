"""Changes that could place more runs, each as a changed problem. ``proposals.py`` tries them."""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from decimal import Decimal

from filamentry.planner.engine import relaxations
from filamentry.planner.engine.matching import same_text
from filamentry.planner.engine.material import Fit, check_fit, least_on_spool, to_grams
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.types import (
    Blocker,
    BlockerKind,
    ChannelNeed,
    FilamentMatch,
    PlannedRun,
    PlanningProblem,
    PlanResult,
    PlanStatus,
    Proposal,
    ProposalKind,
    ProposalOutcome,
    Run,
)

_MOST_SPLITS = 4
_FILAMENT_BLOCKERS = {
    BlockerKind.SPOOL_CAPACITY,
    BlockerKind.NO_MATCHING_SPOOL,
    BlockerKind.SPOOL_PIN,
}

# A pin can be what makes a run short, but it does not change what else would help.
_SHORT_ON_FILAMENT = {BlockerKind.SPOOL_CAPACITY, BlockerKind.SPOOL_PIN}

_NO_OUTCOME = ProposalOutcome(
    status=PlanStatus.INFEASIBLE,
    last_print_finish_at=None,
    project_complete_at=None,
    visits=None,
    reserved_g=Decimal(0),
    unplaced_run_ids=(),
    added_run_ids=(),
    finish_delta_s=None,
    visits_delta=None,
    reserved_delta_g=Decimal(0),
)


@dataclass(frozen=True)
class Idea:
    """A changed problem, and the proposal to make if it helps (its outcome is still empty)."""

    problem: PlanningProblem
    proposal: Proposal
    # Ideas with the same group solve the same thing: only the first that works is shown.
    group: str


class Ideas:
    def __init__(self, prepared: Prepared, result: PlanResult, meter: Meter) -> None:
        self._prepared = prepared
        self._problem = prepared.problem
        self._result = result
        self._meter = meter
        self._planned = {run.run_id: run for run in result.planned}

    def all(self) -> Iterator[Idea]:
        """Kinds that cost the owner least come first."""
        blocked = [
            (blocker, self._prepared.runs[run_id])
            for blocker in self._result.blockers
            for run_id in blocker.run_ids
        ]

        yield from self._leave_out(blocked)

        for blocker, run in blocked:
            yield from self._weigh_again(blocker, run)

        for blocker, run in blocked:
            yield from self._other_colour(blocker, run)

        for blocker, run in blocked:
            yield from self._larger_spool(blocker, run)

        for blocker, run in blocked:
            yield from self._allow_overnight(blocker, run)

        for blocker in self._result.blockers:
            yield from self._move_deadline(blocker)

        for blocker, run in blocked:
            yield from self._release_pin(blocker, run)

        for blocker, run in blocked:
            yield from self._split(blocker, run)

    # --- Leave something out ---------------------------------------------------------------------

    def _leave_out(self, blocked: list[tuple[Blocker, Run]]) -> Iterator[Idea]:
        """All optional runs that do not fit together, or one that takes the place of another."""
        extras = [
            (b, run) for b, run in blocked if run.optional and not self._is_waited_for(run.id)
        ]

        if extras:
            problem = self._problem

            for _, run in extras:
                problem = relaxations.without_run(problem, run.id)

            run_ids = [run.id for _, run in extras]
            kind = extras[0][0].kind

            yield Idea(
                problem,
                self._proposal(ProposalKind.LEAVE_OUT_OPTIONAL, kind, *run_ids),
                group="leave-out:blocked",
            )

        needed = next((blocker for blocker, run in blocked if not run.optional), None)

        if needed is None:
            return

        for run_id in sorted(self._planned):
            if self._prepared.runs[run_id].optional and not self._is_waited_for(run_id):
                yield Idea(
                    relaxations.without_run(self._problem, run_id),
                    self._proposal(ProposalKind.LEAVE_OUT_OPTIONAL, needed.kind, run_id),
                    group=f"leave-out:{run_id}",
                )

    def _is_waited_for(self, run_id: str) -> bool:
        return any(run_id in before for before in self._prepared.waits_for.values())

    # --- Filament --------------------------------------------------------------------------------

    def _weigh_again(self, blocker: Blocker, run: Run) -> Iterator[Idea]:
        """Prints normally use less than they reserve. A weigh-in in between makes that certain."""
        if blocker.kind not in _SHORT_ON_FILAMENT:
            return

        waiting = self._prepared.with_dependents([run.id])
        unplaced = {item.run_id: item for item in self._result.unplaced}

        for shortfall in unplaced[run.id].shortfalls:
            margins = [
                (margin, planned)
                for planned in self._result.planned
                if planned.run_id not in waiting
                and (margin := _margin_on(planned, shortfall.spool_id)) > 0
            ]
            after = _enough_margin(margins, shortfall.short_g)

            if not after:
                continue

            released = sum(
                (_margin_on(planned, shortfall.spool_id) for planned in after), Decimal(0)
            )
            after_ids = tuple(planned.run_id for planned in after)
            proposal = self._proposal(
                ProposalKind.WEIGH_AGAIN_AFTER, BlockerKind.SPOOL_CAPACITY, run.id
            )

            yield Idea(
                relaxations.after_weighing(
                    self._problem,
                    self._result.planned,
                    spool_id=shortfall.spool_id,
                    released_g=released,
                    after=after_ids,
                    run_id=run.id,
                ),
                replace(
                    proposal,
                    after_run_ids=after_ids,
                    spool_id=shortfall.spool_id,
                    needs_approval=False,
                    needs_weigh_in=True,
                    rough=True,
                ),
                group=f"weigh:{run.id}",
            )

    def _other_colour(self, blocker: Blocker, blocked: Run) -> Iterator[Idea]:
        """One plate in another colour of the same material: the blocked one, or one in its way."""
        if blocker.kind not in _FILAMENT_BLOCKERS:
            return

        others = [self._prepared.runs[run_id] for run_id in sorted(self._planned)]

        for run in [blocked, *others]:
            for need in run.channels:
                if not need.reserve_g:
                    continue

                for colour in self._other_colours(need):
                    match = FilamentMatch(material=need.material, colour=colour)
                    problem = relaxations.with_accepted_filament(
                        self._problem, run.id, need.channel, match
                    )

                    if not self._has_filament(problem, blocked.id):
                        continue

                    proposal = self._proposal(
                        ProposalKind.OTHER_COLOUR, BlockerKind.NO_MATCHING_SPOOL, run.id
                    )

                    yield Idea(
                        problem,
                        replace(
                            proposal,
                            channel=need.channel,
                            colour=colour,
                            needs_new_slice=True,
                            rough=True,
                        ),
                        group=f"colour:{run.id}:{need.channel}:{colour.casefold()}",
                    )

    def _other_colours(self, need: ChannelNeed) -> list[str]:
        colours = {
            spool.colour.strip().casefold(): spool.colour
            for spool in self._prepared.spools
            if spool.colour is not None
            and same_text(spool.material, need.material)
            and not same_text(spool.colour, need.colour)
        }

        return [colours[key] for key in sorted(colours)]

    def _has_filament(self, problem: PlanningProblem, blocked_id: str) -> bool:
        """A quick look at the grams, so that hopeless colours are not solved in full."""
        variant = Prepared(problem, self._prepared.calendar)
        needs = variant.needs([*self._planned, blocked_id])

        if any(not need.spools for need in needs):
            return False

        return check_fit(needs, variant.capacities, self._small_meter()) is Fit.FITS

    def _larger_spool(self, blocker: Blocker, run: Run) -> Iterator[Idea]:
        """The least a new spool of the saved filament must hold."""
        if blocker.kind not in _FILAMENT_BLOCKERS:
            return

        for need in run.channels:
            if not need.reserve_g or need.material is None or need.colour is None:
                continue

            # Printing from the new spool means that a pin of this channel moves along.
            is_pinned = (run.id, need.channel) in self._prepared.pins
            problem = relaxations.with_pin_moved(
                self._problem, run.id, need.channel, relaxations.NEW_SPOOL_ID
            )
            empty = relaxations.with_new_spool(problem, need, Decimal(0))
            variant = Prepared(empty, self._prepared.calendar)
            needs = variant.needs([*self._planned, run.id])
            target = variant.spool_index[relaxations.NEW_SPOOL_ID]
            least = least_on_spool(needs, variant.capacities, target, self._small_meter())

            if not least:
                continue

            minimum = to_grams(least)
            relaxes = BlockerKind.SPOOL_PIN if is_pinned else blocker.kind
            proposal = self._proposal(ProposalKind.LARGER_SPOOL, relaxes, run.id)

            yield Idea(
                relaxations.with_new_spool(problem, need, minimum),
                replace(proposal, channel=need.channel, colour=need.colour, minimum_g=minimum),
                group=f"spool:{run.id}",
            )

    # --- Rules the owner set ---------------------------------------------------------------------

    def _allow_overnight(self, blocker: Blocker, run: Run) -> Iterator[Idea]:
        if blocker.kind is not BlockerKind.NO_OVERNIGHT_RUNNING:
            return

        yield Idea(
            relaxations.with_run(
                self._problem, run.id, lambda item: replace(item, no_overnight_running=False)
            ),
            self._proposal(ProposalKind.ALLOW_OVERNIGHT, blocker.kind, run.id),
            group=f"overnight:{run.id}",
        )

    def _move_deadline(self, blocker: Blocker) -> Iterator[Idea]:
        if blocker.deadline_id is None or blocker.earliest_at is None:
            return

        proposal = self._proposal(ProposalKind.MOVE_DEADLINE, blocker.kind, *blocker.run_ids)

        yield Idea(
            relaxations.with_deadline_at(self._problem, blocker.deadline_id, blocker.earliest_at),
            replace(
                proposal, deadline_id=blocker.deadline_id, move_deadline_to=blocker.earliest_at
            ),
            group=f"deadline:{blocker.deadline_id}",
        )

    def _release_pin(self, blocker: Blocker, run: Run) -> Iterator[Idea]:
        if blocker.kind is BlockerKind.START_PIN:
            yield Idea(
                relaxations.without_start_pin(self._problem, run.id),
                self._proposal(ProposalKind.RELEASE_PIN, blocker.kind, run.id),
                group=f"start-pin:{run.id}",
            )

        if blocker.kind not in _FILAMENT_BLOCKERS:
            return

        # A pin on another run can be what takes the filament away.
        pinned = {pin.run_id for pin in self._problem.spool_pins}

        for run_id in sorted(pinned & {run.id, *self._planned}, key=lambda r: (r != run.id, r)):
            problem = relaxations.without_spool_pins(self._problem, run_id)

            if self._has_filament(problem, run.id):
                yield Idea(
                    problem,
                    self._proposal(ProposalKind.RELEASE_PIN, BlockerKind.SPOOL_PIN, run_id),
                    group=f"spool-pin:{run_id}",
                )

    # --- Another plate ---------------------------------------------------------------------------

    def _split(self, blocker: Blocker, run: Run) -> Iterator[Idea]:
        is_short = blocker.kind in _SHORT_ON_FILAMENT
        is_splittable = is_short or blocker.kind is BlockerKind.NO_OVERNIGHT_RUNNING

        if not is_splittable or run.id in self._prepared.start_pins:
            return

        for parts in range(2, min(run.pieces or _MOST_SPLITS, _MOST_SPLITS) + 1):
            relaxes = BlockerKind.SPOOL_CAPACITY if is_short else blocker.kind
            proposal = self._proposal(ProposalKind.SPLIT_PLATE, relaxes, run.id)

            yield Idea(
                relaxations.with_split_run(self._problem, run, parts),
                replace(proposal, parts=parts, needs_new_slice=True, rough=True),
                group=f"split:{run.id}",
            )

    # --- Shared ----------------------------------------------------------------------------------

    def _proposal(self, kind: ProposalKind, relaxes: BlockerKind, *run_ids: str) -> Proposal:
        return Proposal(
            kind=kind, run_ids=run_ids, outcome=_NO_OUTCOME, relaxes=relaxes, relaxes_locked=False
        )

    def _small_meter(self) -> Meter:
        return self._meter.part(max(2_000, self._meter.max_steps // 20))


def _margin_on(planned: PlannedRun, spool_id: str) -> Decimal:
    """What this run reserves on the spool but should not use."""
    uses = [use for channel in planned.channels for use in channel.uses]

    return sum(
        (use.reserved_g - use.estimate_g for use in uses if use.spool_id == spool_id), Decimal(0)
    )


def _enough_margin(margins: list[tuple[Decimal, PlannedRun]], short_g: Decimal) -> list[PlannedRun]:
    """One run when one is enough, the earliest; otherwise the fewest."""
    alone = [planned for margin, planned in margins if margin >= short_g]

    if alone:
        return alone[:1]

    chosen: list[PlannedRun] = []
    total = Decimal(0)

    for margin, planned in sorted(margins, key=lambda item: (-item[0], item[1].run_id)):
        chosen.append(planned)
        total += margin

        if total >= short_g:
            return chosen

    return []
