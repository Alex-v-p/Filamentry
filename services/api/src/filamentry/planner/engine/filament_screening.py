"""Whether the filament is enough for all runs together, and exactly what is short when it is not.

A spool nobody weighed is neither empty nor full. It is only the reason that a run stays out when
weighing it could help; a shortage that no weighing can solve is a blocker with its numbers.
"""

from collections.abc import Iterable
from dataclasses import replace
from decimal import Decimal

from filamentry.planner.engine import relaxations
from filamentry.planner.engine.matching import is_accepted
from filamentry.planner.engine.material import (
    Fit,
    Need,
    Stock,
    check_fit,
    components,
    least_on_spool,
    to_grams,
)
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.most_runs import MostRuns, most_that_fit
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.selection import Selection
from filamentry.planner.engine.types import (
    Blocker,
    BlockerKind,
    ChannelNeed,
    Run,
    SpoolOutcome,
    SpoolShortfall,
    Unplaced,
    UnplacedReason,
)

_LEAST_STEPS = 2_000
_MORE_THAN_ANY_SPOOL_G = Decimal(1_000_000)

type _Shortfalls = tuple[tuple[SpoolShortfall, ...], tuple[str, ...]]


def spool_blocker(prepared: Prepared, run: Run) -> Blocker | None:
    """A channel that no spool can serve, weighed or not."""
    hopeless = [
        need for need in _unmatched(prepared, run) if not _has_unweighed_spool(prepared, run, need)
    ]
    # The pin is only to blame when there is a spool for the channel without it.
    without_filament = [need for need in hopeless if not _has_spool_without_pin(prepared, need)]

    if without_filament:
        needed = without_filament[0].reserve_g
        return Blocker(BlockerKind.NO_MATCHING_SPOOL, (run.id,), needed_g=needed)

    if hopeless:
        pin = prepared.pins[(run.id, hopeless[0].channel)]
        return Blocker(BlockerKind.SPOOL_PIN, (run.id,), spool_id=pin.spool_id)

    return None


def _unmatched(prepared: Prepared, run: Run) -> list[ChannelNeed]:
    return [
        need for need in run.channels if need.reserve_g and not prepared.accepted_spools(run, need)
    ]


def _has_unweighed_spool(prepared: Prepared, run: Run, need: ChannelNeed) -> bool:
    pin = prepared.pins.get((run.id, need.channel))

    return any(
        spool.available_g is None and is_accepted(spool, need, pin)
        for spool in prepared.problem.spools
    )


def _has_spool_without_pin(prepared: Prepared, need: ChannelNeed) -> bool:
    return any(is_accepted(spool, need) for spool in prepared.problem.spools)


# --- Filament for all of them together -----------------------------------------------------------


def fit_filament(prepared: Prepared, selection: Selection, meter: Meter) -> None:
    """Plan the most needed runs, then the most optional ones, and say why the others stay out."""
    ready = frozenset(selection.run_ids)
    best = most_that_fit(prepared, _with_a_weighed_spool(prepared, ready), meter)
    planned = _the_least_short_stays_out(prepared, best, ready, meter)
    left_out = ready - planned
    selection.most_is_proven = best.proven

    if not left_out:
        return

    # Short even when every unweighed spool is full: proven, whatever a weigh-in says.
    full = _as_if_full(prepared, prepared.unknown_spool_ids)
    after_weighing = planned

    if full is not prepared:
        after_weighing = most_that_fit(full, ready, meter, must_keep=planned).kept

    if not best.proven and _fit(full, ready, meter) is not Fit.IMPOSSIBLE:
        _leave_undecided(prepared, selection, left_out)
        return

    for run_id in _first_ones(prepared, ready - after_weighing):
        _block(full, selection, set(after_weighing), run_id, meter)

    # These fit on full spools. They have to wait until the right one is weighed.
    for run_id in _first_ones(prepared, after_weighing - planned):
        to_weigh = _worth_weighing(prepared, {*planned, run_id}, meter)
        shortfalls, in_use = shortfalls_for(prepared, planned, run_id, meter)
        unplaced = Unplaced(
            run_id,
            UnplacedReason.UNKNOWN_SPOOL_AMOUNT,
            shortfalls=shortfalls,
            missing=tuple(f"spool:{spool_id}" for spool_id in to_weigh),
            in_use_spool_ids=in_use,
        )
        selection.leave_out(prepared, unplaced)


def _with_a_weighed_spool(prepared: Prepared, run_ids: frozenset[str]) -> frozenset[str]:
    unmatched = {run_id for run_id in run_ids if _unmatched(prepared, prepared.runs[run_id])}

    return run_ids - prepared.with_dependents(unmatched)


def _the_least_short_stays_out(
    prepared: Prepared, best: MostRuns, ready: frozenset[str], meter: Meter
) -> frozenset[str]:
    """When one run has to go and others have the same rank, the one that lacks least goes."""
    could_fit = _with_a_weighed_spool(prepared, ready)
    first_ones = _first_ones(prepared, could_fit - best.kept)

    if len(first_ones) != 1:
        return best.kept

    [gone] = first_ones
    left_out = could_fit - best.kept

    def look(run_ids: frozenset[str]) -> tuple[int, int]:
        needed = len(run_ids & prepared.needed)

        return (needed, len(run_ids) - needed)

    options: list[tuple[int, int, str]] = []

    for run_id in sorted(could_fit):
        dropped = prepared.with_dependents([run_id]) & could_fit
        is_equal = (
            prepared.runs[run_id].rank == prepared.runs[gone].rank
            and (run_id in prepared.needed) == (gone in prepared.needed)
            and look(dropped) == look(left_out)
        )

        if not is_equal or _fit(prepared, could_fit - dropped, meter) is not Fit.FITS:
            continue

        shortfalls, _ = shortfalls_for(prepared, could_fit - dropped, run_id, meter)
        short = min((int(item.short_g * 1000) for item in shortfalls), default=1 << 60)
        options.append((short, _reserve(prepared, run_id), run_id))

    if not options:
        return best.kept

    return could_fit - prepared.with_dependents([min(options)[2]])


def _first_ones(prepared: Prepared, left_out: frozenset[str]) -> list[str]:
    """Without the runs that only stay out because of another one here, by rank."""
    return sorted(
        (
            run_id
            for run_id in left_out
            if not (prepared.with_all_before(run_id) - {run_id}) & left_out
        ),
        key=lambda run_id: prepared.by_rank[run_id],
    )


def _leave_undecided(prepared: Prepared, selection: Selection, left_out: frozenset[str]) -> None:
    for run_id in _first_ones(prepared, left_out):
        selection.leave_out(prepared, Unplaced(run_id, UnplacedReason.OUT_OF_TIME))


def _block(
    prepared: Prepared, selection: Selection, planned: set[str], run_id: str, meter: Meter
) -> None:
    shortfalls, in_use = shortfalls_for(prepared, planned, run_id, meter)
    selection.blockers.append(
        _capacity_blocker(prepared, planned, run_id, shortfalls, in_use, meter)
    )
    selection.leave_out(
        prepared,
        Unplaced(run_id, UnplacedReason.BLOCKED, shortfalls=shortfalls, in_use_spool_ids=in_use),
    )


def _worth_weighing(prepared: Prepared, run_ids: set[str], meter: Meter) -> list[str]:
    """The unweighed spools that could make these runs fit: each on its own, or the fewest."""

    def could_fit(spool_ids: Iterable[str]) -> bool:
        variant = _as_if_full(prepared, spool_ids)

        return _fit(variant, run_ids, meter) is not Fit.IMPOSSIBLE

    unweighed = prepared.unknown_spool_ids
    enough_alone = [spool_id for spool_id in unweighed if could_fit([spool_id])]

    if enough_alone:
        return enough_alone

    needed = list(unweighed)

    for spool_id in unweighed:
        others = [other for other in needed if other != spool_id]

        if could_fit(others):
            needed = others

    return needed


def _as_if_full(prepared: Prepared, spool_ids: Iterable[str]) -> Prepared:
    full = set(spool_ids)

    if not full:
        return prepared

    spools = tuple(
        replace(spool, available_g=_MORE_THAN_ANY_SPOOL_G) if spool.id in full else spool
        for spool in prepared.problem.spools
    )

    return Prepared(replace(prepared.problem, spools=spools), prepared.calendar)


def _fit(prepared: Prepared, run_ids: Iterable[str], meter: Meter) -> Fit:
    return check_fit(prepared.needs(run_ids), prepared.capacities, _share(meter))


def _reserve(prepared: Prepared, run_id: str) -> int:
    return sum(need.reserve_mg for need in prepared.needs([run_id]))


# --- The numbers ---------------------------------------------------------------------------------


def shortfalls_for(
    prepared: Prepared, planned: Iterable[str], run_id: str, meter: Meter
) -> _Shortfalls:
    """For each spool the run may use: how much more on it makes the run fit beside the others,
    and the spools that hold enough already but have too little for new lines."""
    needs = prepared.needs({*planned, run_id})
    own = [need for need in needs if need.run_id == run_id]

    return spool_shortfalls(prepared, needs, own, prepared.capacities, meter)


def spool_shortfalls(
    prepared: Prepared,
    needs: list[Need],
    own: list[Need],
    stock: Stock,
    meter: Meter,
) -> _Shortfalls:
    shortfalls: list[SpoolShortfall] = []
    in_use: list[str] = []
    groups = [group for group in components(needs) if any(need in group for need in own)]

    for group in groups:
        others_fit = all(
            check_fit(other, stock, _share(meter)) is not Fit.IMPOSSIBLE
            for other in groups
            if other is not group
        )

        # Short on two separate filaments: no single spool is the answer.
        if not others_fit:
            continue

        for spool in sorted({spool for need in own if need in group for spool in need.spools}):
            least = least_on_spool(group, stock, spool, _share(meter))
            available = stock.left[spool]

            if least is None:
                continue

            if least > available:
                shortfalls.append(
                    SpoolShortfall(
                        spool_id=prepared.spools[spool].id,
                        needed_g=to_grams(least),
                        available_g=to_grams(available),
                        short_g=to_grams(least - available),
                    )
                )
            elif stock.for_new[spool] < available:
                in_use.append(prepared.spools[spool].id)

    by_amount = sorted(shortfalls, key=lambda item: (item.short_g, item.spool_id))

    return tuple(by_amount), tuple(sorted(in_use))


def short_beside_plan(
    prepared: Prepared, outcomes: Iterable[SpoolOutcome], unplaced: Unplaced
) -> tuple[SpoolShortfall, ...]:
    """What the run lacks on each spool it may use, next to what this plan reserves there."""
    if not unplaced.shortfalls:
        return ()

    by_spool = {item.spool_id: item for item in outcomes}
    short: dict[str, SpoolShortfall] = {}

    for need in prepared.needs([unplaced.run_id]):
        for index in need.spools:
            outcome = by_spool[prepared.spools[index].id]
            needed = outcome.reserved_g + to_grams(need.reserve_mg)

            if needed > outcome.available_g:
                short[outcome.spool_id] = SpoolShortfall(
                    spool_id=outcome.spool_id,
                    needed_g=needed,
                    available_g=outcome.available_g,
                    short_g=needed - outcome.available_g,
                )

    return tuple(sorted(short.values(), key=lambda item: (item.short_g, item.spool_id)))


def _capacity_blocker(
    prepared: Prepared,
    planned: set[str],
    run_id: str,
    shortfalls: tuple[SpoolShortfall, ...],
    in_use: tuple[str, ...],
    meter: Meter,
) -> Blocker:
    pin_is_to_blame = _fits_without_its_pins(prepared, planned, run_id, meter)
    kind = BlockerKind.SPOOL_PIN if pin_is_to_blame else BlockerKind.SPOOL_CAPACITY

    # A shortage on another spool says more than that this one is in use.
    if in_use and not shortfalls and not pin_is_to_blame:
        spool = next(item for item in prepared.spools if item.id == in_use[0])
        return Blocker(
            BlockerKind.SPOOL_IN_USE,
            (run_id,),
            spool_id=spool.id,
            needed_g=to_grams(_reserve(prepared, run_id)),
            available_g=spool.new_g,
        )

    if not shortfalls:
        # No single larger spool helps. Then the total says how large the plate is.
        needed = to_grams(_reserve(prepared, run_id))
        return Blocker(kind, (run_id,), needed_g=needed)

    smallest = shortfalls[0]

    return Blocker(
        kind,
        (run_id,),
        spool_id=smallest.spool_id,
        needed_g=smallest.needed_g,
        available_g=smallest.available_g,
        short_g=smallest.short_g,
    )


def _fits_without_its_pins(
    prepared: Prepared, planned: set[str], run_id: str, meter: Meter
) -> bool:
    if all(pin.run_id != run_id for pin in prepared.problem.spool_pins):
        return False

    problem = relaxations.without_spool_pins(prepared.problem, run_id)
    released = Prepared(problem, prepared.calendar)

    return _fit(released, {*planned, run_id}, meter) is Fit.FITS


def _share(meter: Meter) -> Meter:
    """Hard questions get less as the budget shrinks, but every question gets a fair try."""
    return meter.part(max(_LEAST_STEPS, meter.remaining // 6))
