"""Whether the filament is enough for all runs together, and exactly what is short when it is not.

A spool nobody weighed is neither empty nor full. It is only the reason that a run stays out when
weighing it could help; a shortage that no weighing can solve is a blocker with its numbers.
"""

from collections.abc import Iterable, Iterator
from dataclasses import replace
from decimal import Decimal

from filamentry.planner.engine import relaxations
from filamentry.planner.engine.matching import is_accepted
from filamentry.planner.engine.material import (
    Fit,
    Need,
    check_fit,
    components,
    least_on_spool,
    to_grams,
)
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.selection import Selection, least_to_leave_out
from filamentry.planner.engine.types import (
    Blocker,
    BlockerKind,
    ChannelNeed,
    Run,
    SpoolShortfall,
    Unplaced,
    UnplacedReason,
)

_LEAST_STEPS = 2_000
_MORE_THAN_ANY_SPOOL_G = Decimal(1_000_000)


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
    """Leave out as little as possible. A group that is not decided in time stays in."""
    # Runs that lack a weighed spool go first between equals: they cannot be planned now anyway.
    unmatched = {
        run_id for run_id in selection.run_ids if _unmatched(prepared, prepared.runs[run_id])
    }
    full = _as_if_full(prepared, prepared.unknown_spool_ids)

    # Short even when every unweighed spool is full: proven, whatever a weigh-in says.
    for left_out in _groups_that_do_not_fit(full, selection, unmatched, meter):
        planned = selection.run_ids - prepared.with_dependents(left_out)

        for run_id in left_out:
            _block(full, selection, planned, run_id, meter)

    if not prepared.unknown_spool_ids:
        return

    # What is left fits on full spools. These have to wait until the right one is weighed.
    waiting = sorted(unmatched & selection.run_ids)
    selection.run_ids -= prepared.with_dependents(waiting)

    for left_out in _groups_that_do_not_fit(prepared, selection, set(), meter):
        waiting += left_out
        selection.run_ids -= prepared.with_dependents(left_out)

    planned = set(selection.run_ids)

    for run_id in waiting:
        to_weigh = _worth_weighing(prepared, {*planned, run_id}, meter)
        unplaced = Unplaced(
            run_id,
            UnplacedReason.UNKNOWN_SPOOL_AMOUNT,
            shortfalls=shortfalls_for(prepared, planned, run_id, meter),
            missing=tuple(f"spool:{spool_id}" for spool_id in to_weigh),
        )
        selection.leave_out(prepared, unplaced)


def _groups_that_do_not_fit(
    prepared: Prepared, selection: Selection, rather_out: set[str], meter: Meter
) -> Iterator[list[str]]:
    """Per group of runs that share spools: the fewest to leave out."""
    for group in components(prepared.needs(selection.run_ids)):
        members = {need.run_id for need in group} & selection.run_ids
        needs = [need for need in group if need.run_id in members]

        if check_fit(needs, prepared.capacities, _share(meter)) is Fit.IMPOSSIBLE:
            yield _least_to_leave_out(prepared, members, rather_out, meter)


def _least_to_leave_out(
    prepared: Prepared, members: set[str], rather_out: set[str], meter: Meter
) -> list[str]:
    def short(run_id: str, rest: set[str]) -> int:
        if run_id in rather_out:
            return -1

        shortfalls = shortfalls_for(prepared, rest, run_id, meter)

        return min((int(item.short_g * 1000) for item in shortfalls), default=1 << 60)

    return least_to_leave_out(
        prepared,
        members,
        fits=lambda run_ids: _fit(prepared, run_ids, meter) is Fit.FITS,
        size=lambda run_id: _reserve(prepared, run_id),
        short=short,
    )


def _block(
    prepared: Prepared, selection: Selection, planned: set[str], run_id: str, meter: Meter
) -> None:
    shortfalls = shortfalls_for(prepared, planned, run_id, meter)
    selection.blockers.append(_capacity_blocker(prepared, planned, run_id, shortfalls, meter))
    selection.leave_out(prepared, Unplaced(run_id, UnplacedReason.BLOCKED, shortfalls=shortfalls))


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
) -> tuple[SpoolShortfall, ...]:
    """For each spool the run may use: how much more on it makes the run fit beside the others."""
    needs = prepared.needs({*planned, run_id})
    own = [need for need in needs if need.run_id == run_id]

    return spool_shortfalls(prepared, needs, own, prepared.capacities, meter)


def spool_shortfalls(
    prepared: Prepared,
    needs: list[Need],
    own: list[Need],
    capacities: tuple[int, ...],
    meter: Meter,
) -> tuple[SpoolShortfall, ...]:
    shortfalls: list[SpoolShortfall] = []
    groups = [group for group in components(needs) if any(need in group for need in own)]

    for group in groups:
        others_fit = all(
            check_fit(other, capacities, _share(meter)) is not Fit.IMPOSSIBLE
            for other in groups
            if other is not group
        )

        # Short on two separate filaments: no single spool is the answer.
        if not others_fit:
            continue

        for spool in sorted({spool for need in own if need in group for spool in need.spools}):
            least = least_on_spool(group, capacities, spool, _share(meter))

            if least is not None and least > capacities[spool]:
                shortfalls.append(
                    SpoolShortfall(
                        spool_id=prepared.spools[spool].id,
                        needed_g=to_grams(least),
                        available_g=to_grams(capacities[spool]),
                        short_g=to_grams(least - capacities[spool]),
                    )
                )

    return tuple(sorted(shortfalls, key=lambda item: (item.short_g, item.spool_id)))


def _capacity_blocker(
    prepared: Prepared,
    planned: set[str],
    run_id: str,
    shortfalls: tuple[SpoolShortfall, ...],
    meter: Meter,
) -> Blocker:
    pin_is_to_blame = _fits_without_its_pins(prepared, planned, run_id, meter)
    kind = BlockerKind.SPOOL_PIN if pin_is_to_blame else BlockerKind.SPOOL_CAPACITY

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
