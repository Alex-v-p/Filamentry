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
    PlanningProblem,
    PlanResult,
    Proposal,
    ProposalKind,
    Run,
)

_MOST_SPLITS = 4
# A shortage of a larger share of the spool is not a matter of weighing it again.
_MOST_WEIGHING_ERROR = Decimal("0.1")
_FILAMENT_BLOCKERS = {
    BlockerKind.SPOOL_CAPACITY,
    BlockerKind.SPOOL_IN_USE,
    BlockerKind.NO_MATCHING_SPOOL,
    BlockerKind.SPOOL_PIN,
}

# A pin can be what makes a run short, but it does not change what else would help.
_SHORT_ON_FILAMENT = {
    BlockerKind.SPOOL_CAPACITY,
    BlockerKind.SPOOL_IN_USE,
    BlockerKind.SPOOL_PIN,
}


@dataclass(frozen=True)
class Idea:
    """A changed problem, and the proposal to make if it helps (its outcome is still empty)."""

    problem: PlanningProblem
    proposal: Proposal
    # Ideas with the same group solve the same thing: only the first that works is shown.
    group: str
    # Without new figures from the owner there is nothing to calculate.
    needs_figures: bool = False


class Ideas:
    def __init__(self, prepared: Prepared, result: PlanResult, meter: Meter) -> None:
        self._prepared = prepared
        self._problem = prepared.problem
        self._result = result
        self._meter = meter
        self._planned = {run.run_id: run for run in result.planned}

    def all(self) -> Iterator[Idea]:
        """What changes the plan least comes first, in the order of ``ProposalKind``. Printing the
        rest first comes after these: see ``rest_first``."""
        blocked = self._blocked()

        yield from self._leave_out(blocked)

        for ideas_for in (
            self._weigh_again,
            self._larger_spool,
            self._other_colour,
            self._split,
            self._allow_overnight,
            self._release_pin,
        ):
            for blocker, run in blocked:
                yield from ideas_for(blocker, run)

        for blocker in self._result.blockers:
            yield from self._move_deadline(blocker)

    def rest_first(self) -> Proposal | None:
        """The plan as it stands, with the needed runs that are blocked for later."""
        needed = [(b, run) for b, run in self._blocked() if run.id in self._prepared.needed]

        if not needed or not self._planned:
            return None

        run_ids = [run.id for _, run in needed]
        kind = needed[0][0].kind

        return self._proposal(ProposalKind.PRINT_REST_FIRST, kind, *run_ids)

    def _blocked(self) -> list[tuple[Blocker, Run]]:
        return [
            (blocker, self._prepared.runs[run_id])
            for blocker in self._result.blockers
            for run_id in blocker.run_ids
        ]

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
        """Only a spool of which the caller says so, and only when the shortage is small enough to
        be a wrong weight. The outcome holds if the scale shows enough; what other prints are
        expected to leave on it never counts.

        ASSUMPTION(weigh-share): a tenth of what this plan may use of the spool. The engine
        doesn't know what else is on it, so with other reservations it offers this less often.
        """
        if blocker.kind not in _SHORT_ON_FILAMENT:
            return

        left_out = next(item for item in self._result.unplaced if item.run_id == run.id)
        may_help = {spool.id for spool in self._problem.spools if spool.weigh_may_help}
        enough: list[tuple[str, Decimal | None, BlockerKind]] = [
            (shortfall.spool_id, shortfall.needed_g, BlockerKind.SPOOL_CAPACITY)
            for shortfall in left_out.shortfalls
            if shortfall.short_g < shortfall.available_g * _MOST_WEIGHING_ERROR
        ]
        enough += [
            (spool_id, None, BlockerKind.SPOOL_IN_USE) for spool_id in left_out.in_use_spool_ids
        ]

        for spool_id, needed, relaxes in enough:
            if spool_id not in may_help:
                continue

            proposal = self._proposal(ProposalKind.WEIGH_AGAIN, relaxes, run.id)

            yield Idea(
                relaxations.after_weighing(self._problem, spool_id, needed),
                replace(
                    proposal,
                    spool_id=spool_id,
                    minimum_g=needed,
                    needs_approval=False,
                    needs_weigh_in=True,
                    rough=True,
                ),
                group=f"weigh:{spool_id}",
            )

    def _other_colour(self, blocker: Blocker, blocked: Run) -> Iterator[Idea]:
        """One plate in another colour of the same material: the blocked one, or one in its way.

        It needs new grams and a new time. The old grams only pick the plates worth asking about;
        nothing is said about whether the plate fits.
        """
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
                        ),
                        needs_figures=True,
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

        if need.other_colours is not None:
            accepted = {colour.strip().casefold() for colour in need.other_colours}
            colours = {key: colour for key, colour in colours.items() if key in accepted}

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

        if blocker.kind is BlockerKind.PLACE_PIN:
            yield Idea(
                relaxations.without_place_pin(self._problem, run.id),
                self._proposal(ProposalKind.RELEASE_PIN, blocker.kind, run.id),
                group=f"place-pin:{run.id}",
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
            kind=kind, run_ids=run_ids, outcome=None, relaxes=relaxes, relaxes_locked=False
        )

    def _small_meter(self) -> Meter:
        return self._meter.part(max(2_000, self._meter.max_steps // 20))
