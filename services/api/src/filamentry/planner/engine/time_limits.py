"""Which fixed moments make a set of runs impossible in time: hard deadlines and start times."""

from collections.abc import Iterable
from dataclasses import dataclass, replace

from filamentry.planner.engine.calendar import to_instant, to_seconds
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.one_printer import OnePrinter
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.types import Blocker, BlockerKind, Deadline, Printer, StartPin


@dataclass(frozen=True)
class _Fixed:
    deadlines: tuple[Deadline, ...]
    pins: tuple[StartPin, ...]

    def without(self, item: Deadline | StartPin) -> _Fixed:
        return _Fixed(
            tuple(deadline for deadline in self.deadlines if deadline != item),
            tuple(pin for pin in self.pins if pin != item),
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
    )
    blamed: list[Deadline | StartPin] = []

    def fits(moments: _Fixed) -> bool:
        return _least_late(prepared, moments, printer, planned, meter) is not None

    while not fits(fixed):
        items: list[Deadline | StartPin] = [
            *sorted(fixed.deadlines, key=lambda item: item.id),
            *sorted(fixed.pins, key=lambda item: item.run_id),
        ]

        if not items:
            return [Blocker(BlockerKind.OPERATOR_WINDOWS, tuple(planned))]

        culprit = next((item for item in items if fits(fixed.without(item))), items[0])
        blamed.append(culprit)
        fixed = fixed.without(culprit)

    return [_blocker(prepared, printer, planned, fixed, item, meter) for item in blamed]


def _blocker(
    prepared: Prepared,
    printer: Printer,
    planned: list[str],
    fixed: _Fixed,
    item: Deadline | StartPin,
    meter: Meter,
) -> Blocker:
    if isinstance(item, StartPin):
        return Blocker(BlockerKind.START_PIN, (item.run_id,))

    # As the only soft deadline it ranks first, so the plan is late by as little as possible.
    softened = replace(fixed, deadlines=(*fixed.deadlines, replace(item, hard=False)))
    late = _least_late(prepared, softened, printer, planned, meter)
    earliest = None if late is None else to_instant(to_seconds(item.at) + late)

    return Blocker(
        BlockerKind.HARD_DEADLINE,
        tuple(run_id for run_id in planned if run_id in item.run_ids),
        deadline_id=item.id,
        earliest_at=earliest,
    )


def _least_late(
    prepared: Prepared, fixed: _Fixed, printer: Printer, planned: list[str], meter: Meter
) -> int | None:
    """Seconds late with only these fixed moments. None: the runs do not fit in time."""
    problem = replace(prepared.problem, deadlines=fixed.deadlines, start_pins=fixed.pins)
    variant = Prepared(problem, prepared.calendar)

    return OnePrinter(variant, printer, planned, meter.aside(meter.max_steps)).least_late()
