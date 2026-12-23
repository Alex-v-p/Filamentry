"""Which runs can be planned at all, and the numbers of what stops the others.

These checks look at one run at a time, or at the filament alone. Whether the rest also fits in
time is for the search to find out.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from filamentry.planner.engine.calendar import AttendedHours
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
from filamentry.planner.engine.prepare import Prepared, used_channels
from filamentry.planner.engine.types import (
    Blocker,
    BlockerKind,
    GateState,
    Run,
    SpoolShortfall,
    Unplaced,
    UnplacedReason,
)

_LEAST_STEPS = 2_000


@dataclass
class Selection:
    """The runs that go on to the search, and why the others do not."""

    run_ids: set[str]
    unplaced: dict[str, Unplaced] = field(default_factory=dict)
    blockers: list[Blocker] = field(default_factory=list)

    def leave_out(self, prepared: Prepared, unplaced: Unplaced) -> None:
        """Without this run everything that waits for it has to stay out too."""
        self.unplaced[unplaced.run_id] = unplaced
        self.run_ids.discard(unplaced.run_id)

        out = prepared.with_dependents(self.unplaced)

        for run_id in sorted(out - set(self.unplaced)):
            waits_for = tuple(sorted(prepared.waits_for[run_id] & out))
            self.unplaced[run_id] = Unplaced(
                run_id, UnplacedReason.WAITS_FOR_UNPLACED, waits_for=waits_for
            )
            self.run_ids.discard(run_id)

    def block(self, prepared: Prepared, blocker: Blocker) -> None:
        self.blockers.append(blocker)

        for run_id in blocker.run_ids:
            if run_id in self.run_ids:
                self.leave_out(prepared, Unplaced(run_id, UnplacedReason.BLOCKED))


def screen(prepared: Prepared, meter: Meter) -> Selection:
    selection = Selection(set(prepared.runs))

    for run in prepared.runs.values():
        unplaced = _not_ready(prepared, run)

        if unplaced is not None:
            selection.leave_out(prepared, unplaced)

    for run in prepared.runs.values():
        if run.id not in selection.run_ids:
            continue

        blocker = _own_blocker(prepared, run)

        if blocker is not None:
            selection.block(prepared, blocker)

    _fit_filament(prepared, selection, meter)

    return selection


# --- Runs that lack something --------------------------------------------------------------------


def _not_ready(prepared: Prepared, run: Run) -> Unplaced | None:
    if run.holds_older_version and not run.older_version_allowed:
        return Unplaced(run.id, UnplacedReason.OLDER_VERSION)

    failed = [
        gate.id
        for gate in prepared.problem.gates
        if gate.state is GateState.FAILED and run.id in gate.dependents
    ]

    if failed:
        return Unplaced(run.id, UnplacedReason.GATE_FAILED, waits_for=tuple(sorted(failed)))

    missing = _missing_estimates(run)

    if missing:
        return Unplaced(run.id, UnplacedReason.MISSING_ESTIMATE, missing=missing)

    unknown = _unknown_filament(prepared, run)

    if unknown:
        return Unplaced(run.id, UnplacedReason.UNKNOWN_FILAMENT, missing=unknown)

    unweighed = [
        spool_id
        for need in run.channels
        if need.reserve_g and not prepared.accepted_spools(run, need)
        for spool_id in unweighed_spools(prepared, run)
    ]

    if unweighed:
        missing = tuple(f"spool:{spool_id}" for spool_id in sorted(set(unweighed)))
        return Unplaced(run.id, UnplacedReason.UNKNOWN_SPOOL_AMOUNT, missing=missing)

    return None


def _missing_estimates(run: Run) -> tuple[str, ...]:
    missing = [] if run.duration_s is not None else ["duration"]
    missing += [
        f"grams:{need.channel}"
        for need in run.channels
        if need.grams is None or need.reserve_g is None
    ]

    # A plate without any channel is one nobody knows the filament of. It never costs nothing.
    if not run.channels:
        missing.append("grams")

    return tuple(missing)


def _unknown_filament(prepared: Prepared, run: Run) -> tuple[str, ...]:
    unknown: list[str] = []

    for need in run.channels:
        is_named = need.alternatives or (run.id, need.channel) in prepared.pins

        if is_named or need.reserve_g == 0:
            continue

        if need.material is None:
            unknown.append(f"material:{need.channel}")

        if need.colour is None:
            unknown.append(f"colour:{need.channel}")

    return tuple(unknown)


def unweighed_spools(prepared: Prepared, run: Run) -> list[str]:
    """Spools the run could use if somebody knew how much is on them."""
    return sorted(
        spool.id
        for spool in prepared.problem.spools
        if spool.available_g is None
        and any(
            need.reserve_g and is_accepted(spool, need, prepared.pins.get((run.id, need.channel)))
            for need in run.channels
        )
    )


# --- Runs that cannot be printed, whatever the others do -----------------------------------------


def _own_blocker(prepared: Prepared, run: Run) -> Blocker | None:
    return (
        _printer_blocker(prepared, run)
        or _spool_blocker(prepared, run)
        or _time_blocker(prepared, run)
    )


def _printer_blocker(prepared: Prepared, run: Run) -> Blocker | None:
    if prepared.printers_for(run):
        return None

    capable = [
        printer
        for printer in prepared.printers
        if (run.printer_ids is None or printer.id in run.printer_ids)
        and run.requires <= printer.capabilities
    ]

    if not capable:
        return Blocker(BlockerKind.PRINTER_CAPABILITY, (run.id,))

    return Blocker(
        BlockerKind.CHANNEL_COUNT,
        (run.id,),
        needed_channels=used_channels(run),
        available_channels=max(printer.channel_count for printer in capable),
    )


def _spool_blocker(prepared: Prepared, run: Run) -> Blocker | None:
    for need in run.channels:
        if not need.reserve_g or prepared.accepted_spools(run, need):
            continue

        pin = prepared.pins.get((run.id, need.channel))

        if pin is not None:
            return Blocker(BlockerKind.SPOOL_PIN, (run.id,), spool_id=pin.spool_id)

        return Blocker(BlockerKind.NO_MATCHING_SPOOL, (run.id,), needed_g=need.reserve_g)

    return None


def _time_blocker(prepared: Prepared, run: Run) -> Blocker | None:
    calendar = prepared.calendar
    hours = calendar.attended_hours(no_overnight_swaps=prepared.no_swaps_at_night(run.id))
    handling = prepared.problem.allowances.handling_s
    longest = max((segment.end - segment.begin for segment in hours.segments), default=0)
    duration = run.duration_s or 0

    if not hours.segments or longest < handling:
        return Blocker(
            BlockerKind.OPERATOR_WINDOWS, (run.id,), needed_s=handling, available_s=longest
        )

    if prepared.no_running_at_night(run) and calendar.sleeps:
        awake = calendar.longest_awake_print(hours)

        if duration > awake:
            return Blocker(
                BlockerKind.NO_OVERNIGHT_RUNNING, (run.id,), needed_s=duration, available_s=awake
            )

    if run.id in prepared.start_pins and not _pin_is_possible(prepared, run, hours):
        return Blocker(BlockerKind.START_PIN, (run.id,))

    return None


def _pin_is_possible(prepared: Prepared, run: Run, hours: AttendedHours) -> bool:
    pinned = prepared.start_pins[run.id]

    if pinned < prepared.start or not hours.contains(pinned, pinned):
        return False

    if not prepared.no_running_at_night(run):
        return True

    return prepared.calendar.sleep_during(pinned, pinned + (run.duration_s or 0)) is None


# --- Filament for all of them together -----------------------------------------------------------


def _fit_filament(prepared: Prepared, selection: Selection, meter: Meter) -> None:
    """Leave out as little as possible. A group that is not decided in time stays in."""
    for group in components(prepared.needs(selection.run_ids)):
        members = {need.run_id for need in group} & selection.run_ids
        needs = [need for need in group if need.run_id in members]

        if check_fit(needs, prepared.capacities, _share(meter)) is not Fit.IMPOSSIBLE:
            continue

        left_out = _least_to_leave_out(prepared, members, meter)
        planned = selection.run_ids - prepared.with_dependents(left_out)

        for run_id in left_out:
            shortfalls = shortfalls_for(prepared, planned, run_id, meter)
            unweighed = unweighed_spools(prepared, prepared.runs[run_id])

            if unweighed:
                reason = UnplacedReason.UNKNOWN_SPOOL_AMOUNT
            else:
                reason = UnplacedReason.BLOCKED
                selection.blockers.append(_capacity_blocker(prepared, run_id, shortfalls))

            missing = tuple(f"spool:{spool_id}" for spool_id in unweighed)
            selection.leave_out(
                prepared, Unplaced(run_id, reason, shortfalls=shortfalls, missing=missing)
            )


def _least_to_leave_out(prepared: Prepared, members: set[str], meter: Meter) -> list[str]:
    """One run if that is enough, otherwise what is left after adding the runs one by one."""
    enough: list[tuple[tuple[int, int, int, int, str], str]] = []

    for run_id in sorted(members):
        dropped = prepared.with_dependents([run_id]) & members

        if _fits(prepared, members - dropped, meter):
            needed = sum(1 for other in dropped if not prepared.runs[other].optional)
            shortfalls = shortfalls_for(prepared, members - dropped, run_id, meter)
            short = min((int(item.short_g * 1000) for item in shortfalls), default=1 << 60)
            enough.append(
                ((needed, len(dropped), short, _reserve(prepared, run_id), run_id), run_id)
            )

    best_alone = min(enough, default=None)

    if best_alone is not None and best_alone[0][0] == 0:
        return [best_alone[1]]

    one_by_one = _add_one_by_one(prepared, members, meter)
    dropped = prepared.with_dependents(one_by_one) & members
    needed = sum(1 for other in dropped if not prepared.runs[other].optional)

    # Two optional plates are easier to miss than one that the project needs.
    if best_alone is None or needed < best_alone[0][0]:
        return one_by_one

    return [best_alone[1]]


def _add_one_by_one(prepared: Prepared, members: set[str], meter: Meter) -> list[str]:
    """What is left over when the runs are added in order as long as they fit."""
    kept: set[str] = set()
    left_out: list[str] = []

    for run_id in _easiest_first(prepared, members):
        if prepared.waits_for[run_id] & members - kept:
            continue

        if _fits(prepared, kept | {run_id}, meter):
            kept.add(run_id)
        else:
            left_out.append(run_id)

    return left_out


def _easiest_first(prepared: Prepared, members: set[str]) -> list[str]:
    """Needed runs before optional ones, small before large, but never before what they wait for."""
    ordered: list[str] = []
    left = set(members)

    while left:
        free = [run_id for run_id in left if not prepared.waits_for[run_id] & left]
        following = min(free, key=lambda r: (prepared.runs[r].optional, _reserve(prepared, r), r))
        ordered.append(following)
        left.remove(following)

    return ordered


def _fits(prepared: Prepared, run_ids: Iterable[str], meter: Meter) -> bool:
    return check_fit(prepared.needs(run_ids), prepared.capacities, _share(meter)) is Fit.FITS


def _reserve(prepared: Prepared, run_id: str) -> int:
    return sum(need.reserve_mg for need in prepared.needs([run_id]))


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
    group = next((g for g in components(needs) if own and own[0] in g), [])

    for spool in sorted({spool for need in own for spool in need.spools}):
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
    prepared: Prepared, run_id: str, shortfalls: tuple[SpoolShortfall, ...]
) -> Blocker:
    pinned = [pin.spool_id for pin in prepared.problem.spool_pins if pin.run_id == run_id]
    kind = BlockerKind.SPOOL_PIN if pinned else BlockerKind.SPOOL_CAPACITY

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


def _share(meter: Meter) -> Meter:
    """Hard questions get less as the budget shrinks, but every question gets a fair try."""
    return meter.part(max(_LEAST_STEPS, meter.remaining // 6))
