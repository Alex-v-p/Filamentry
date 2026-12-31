"""What makes a set of runs impossible in time on one printer.

First what the owner fixed: hard deadlines, start times and places. When the runs do not even fit
without those, the fewest runs that have to stay out.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace

from filamentry.planner.engine.calendar import to_instant, to_seconds
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.one_printer import OnePrinter
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.selection import least_to_leave_out
from filamentry.planner.engine.time_screening import most_loading_s
from filamentry.planner.engine.types import (
    Blocker,
    BlockerKind,
    Deadline,
    PlacePin,
    Printer,
    StartPin,
)

_LEAST_STEPS = 2_000


type _Wish = Deadline | StartPin | PlacePin


@dataclass(frozen=True)
class _Fixed:
    deadlines: tuple[Deadline, ...] = ()
    pins: tuple[StartPin, ...] = ()
    places: tuple[PlacePin, ...] = ()

    def without(self, item: _Wish) -> _Fixed:
        return _Fixed(
            tuple(deadline for deadline in self.deadlines if deadline != item),
            tuple(pin for pin in self.pins if pin != item),
            tuple(pin for pin in self.places if pin != item),
        )


def time_blockers(
    prepared: Prepared, printer: Printer, run_ids: Iterable[str], meter: Meter
) -> list[Blocker]:
    """The fewest fixed moments that have to give way, for runs that are proven not to fit."""
    planned = sorted(run_ids)
    frozen = {run.run_id for run in prepared.problem.active}
    concerned = set(planned) | frozen

    fixed = _Fixed(
        tuple(d for d in prepared.problem.deadlines if d.hard and concerned & set(d.run_ids)),
        tuple(pin for pin in prepared.problem.start_pins if pin.run_id in planned),
        tuple(pin for pin in prepared.problem.place_pins if pin.run_id in planned),
    )
    wished = fixed
    blamed: list[_Wish] = []

    def fits(moments: _Fixed) -> bool:
        late, _ = _least_late(prepared, moments, printer, planned, meter)

        return late is not None

    while not fits(fixed):
        items: list[_Wish] = [
            *sorted(fixed.deadlines, key=lambda item: item.id),
            *sorted(fixed.pins, key=lambda item: item.run_id),
            *sorted(fixed.places, key=lambda item: item.run_id),
        ]

        if not items:
            return _hours_blockers(prepared, printer, planned, meter)

        culprit = next((item for item in items if fits(fixed.without(item))), items[0])
        blamed.append(culprit)
        fixed = fixed.without(culprit)

    return [
        replace(
            _blocker(prepared, printer, planned, fixed, item, meter),
            leave_out_run_id=_enough_to_leave_out(prepared, printer, planned, wished, item, meter),
        )
        for item in blamed
    ]


def _enough_to_leave_out(
    prepared: Prepared,
    printer: Printer,
    planned: list[str],
    wished: _Fixed,
    item: _Wish,
    meter: Meter,
) -> str | None:
    """The run of this deadline without which all that the owner fixed can be kept, the one with
    the highest rank first. Each is tried for real; one that others wait for would take those along,
    so it isn't offered."""
    if not isinstance(item, Deadline):
        return None

    members = set(planned)
    alone = [
        run_id
        for run_id in planned
        if run_id in item.run_ids and prepared.with_dependents([run_id]) & members == {run_id}
    ]
    # Whether runs fit is asked often here, and a narrow search nearly always finds that out.
    steps = max(_LEAST_STEPS, meter.max_steps // (10 * len(planned)))

    for run_id in sorted(alone, key=lambda one: (-prepared.runs[one].rank, one)):
        rest = [one for one in planned if one != run_id]
        kept = _Fixed(
            wished.deadlines,
            tuple(pin for pin in wished.pins if pin.run_id != run_id),
            tuple(pin for pin in wished.places if pin.run_id != run_id),
        )

        if not rest and not prepared.problem.active:
            return run_id

        late, _ = _least_late(prepared, kept, printer, rest, meter.aside(steps))

        if late is not None:
            return run_id

    return None


def _hours_blockers(
    prepared: Prepared, printer: Printer, planned: list[str], meter: Meter
) -> list[Blocker]:
    """The runs cannot all be handled in the owner's windows. Name the fewest that stay out."""
    if not planned:
        return [Blocker(BlockerKind.OPERATOR_WINDOWS, ())]

    # Whether runs fit is asked often here, and a narrow search nearly always finds that out.
    steps = max(_LEAST_STEPS, meter.max_steps // (10 * len(planned)))

    def fits(run_ids: set[str]) -> bool:
        if not run_ids and not prepared.problem.active:
            return True

        late, _ = _least_late(prepared, _Fixed(), printer, sorted(run_ids), meter.aside(steps))

        return late is not None

    def loading(run_id: str) -> int:
        return most_loading_s(prepared, prepared.runs[run_id])

    left_out = least_to_leave_out(
        prepared,
        set(planned),
        fits=fits,
        size=loading,
        # The run with the most to load is what stands in the way.
        short=lambda run_id, _: -loading(run_id),
    )

    return [_hours_blocker(prepared, run_id) for run_id in left_out or planned]


def _hours_blocker(prepared: Prepared, run_id: str) -> Blocker:
    quiet = prepared.no_swaps_at_night(run_id)
    longest = prepared.calendar.attended_hours(no_overnight_swaps=quiet).longest
    needed = most_loading_s(prepared, prepared.runs[run_id])

    if needed <= longest:
        # Only impossible together with the others: these two numbers would explain nothing.
        return Blocker(BlockerKind.OPERATOR_WINDOWS, (run_id,))

    return Blocker(BlockerKind.OPERATOR_WINDOWS, (run_id,), needed_s=needed, available_s=longest)


def _blocker(
    prepared: Prepared,
    printer: Printer,
    planned: list[str],
    fixed: _Fixed,
    item: _Wish,
    meter: Meter,
) -> Blocker:
    if isinstance(item, StartPin):
        return Blocker(BlockerKind.START_PIN, (item.run_id,))

    if isinstance(item, PlacePin):
        return Blocker(BlockerKind.PLACE_PIN, (item.run_id,), place=item.place)

    # As the only soft deadline it ranks first, so the plan is late by as little as possible.
    softened = replace(fixed, deadlines=(*fixed.deadlines, replace(item, hard=False)))
    late, is_proven = _least_late(prepared, softened, printer, planned, meter)
    earliest = None if late is None else to_instant(to_seconds(item.at) + late)

    return Blocker(
        BlockerKind.HARD_DEADLINE,
        tuple(run_id for run_id in planned if run_id in item.run_ids),
        deadline_id=item.id,
        earliest_at=earliest,
        earliest_is_proven=late is not None and is_proven,
    )


def _least_late(
    prepared: Prepared, fixed: _Fixed, printer: Printer, planned: list[str], meter: Meter
) -> tuple[int | None, bool]:
    """Seconds late with only these fixed moments, and whether no plan can be earlier. None: the
    runs do not fit in time."""
    problem = replace(
        prepared.problem, deadlines=fixed.deadlines, start_pins=fixed.pins, place_pins=fixed.places
    )
    variant = Prepared(problem, prepared.calendar)

    return OnePrinter(variant, printer, planned, meter.aside(meter.max_steps)).least_late()
