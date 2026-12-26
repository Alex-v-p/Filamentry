"""From an order with times and a division over spools to a draft with slots and loads."""

from collections.abc import Collection

from filamentry.planner.engine.drafts import Draft, Placement, Takeoff, Undated
from filamentry.planner.engine.material import Allocation, Portion
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.run_rules import in_waiting_order, swaps_before_first
from filamentry.planner.engine.slot_board import SlotBoard
from filamentry.planner.engine.timing import Timeline
from filamentry.planner.engine.types import Printer

type Portions = tuple[tuple[int, tuple[Portion, ...]], ...]


def undated_runs_of(
    prepared: Prepared, run_ids: Collection[str], allocation: Allocation
) -> tuple[Undated, ...]:
    """The planned runs without times: each after what it waits for, on the first printer that
    can take it."""
    in_order, _ = in_waiting_order(prepared.problem)

    return tuple(
        Undated(
            run_id,
            prepared.printers_for(prepared.runs[run_id])[0].id,
            portions_of(allocation, run_id),
        )
        for run_id in in_order
        if run_id in run_ids and run_id in prepared.undated
    )


def build_draft(
    prepared: Prepared,
    printer: Printer,
    run_ids: Collection[str],
    timeline: Timeline,
    allocation: Allocation,
) -> Draft:
    spools = prepared.spools
    board = SlotBoard(printer)
    steps = timeline.steps
    portions = [portions_of(allocation, step.job.run_id) for step in steps if step.job]
    used = [[spools[index].id for index in _spools_of(item)] for item in portions]
    active = prepared.active_on(printer.id)
    allowances = prepared.problem.allowances
    placements: list[Placement] = []

    for position, step in enumerate(steps):
        if step.job is None:
            continue

        next_use = {
            spool_id: later
            for later in range(len(steps) - 1, position, -1)
            for spool_id in used[later]
        }
        keep = frozenset(spools[index].id for index in step.loaded)
        loads = board.load(used[position], keep, next_use)
        is_last = position == len(steps) - 1
        removal = timeline.last_removal if is_last else steps[position + 1].removal
        swaps_first = (
            position == 0 and active is None and swaps_before_first(prepared.problem, printer)
        )

        if removal is None:
            raise RuntimeError("every print is taken off before the next one")

        placements.append(
            Placement(
                run_id=step.job.run_id,
                printer_id=printer.id,
                portions=portions[position],
                slots=tuple(
                    (index, board.slot_of(spools[index].id))
                    for index in _spools_of(portions[position])
                ),
                loads=loads,
                loading_start=step.start - len(loads) * allowances.loading_s,
                start=step.start,
                finish=step.finish,
                removal=removal,
                swap=allowances.handling_s if swaps_first else 0,
            )
        )

    undated = undated_runs_of(prepared, run_ids, allocation)

    if active is None:
        return Draft(tuple(placements), undated=undated)

    block = steps[0].removal if steps else timeline.last_removal

    if block is None:
        raise RuntimeError("the running print is taken off first")

    return Draft(tuple(placements), (Takeoff(active.run_id, printer.id, block),), undated)


def portions_of(allocation: Allocation, run_id: str) -> Portions:
    return tuple(
        (channel, portions) for (owner, channel), portions in allocation.items() if owner == run_id
    )


def _spools_of(portions: Portions) -> list[int]:
    return sorted({portion.spool for _, items in portions for portion in items})
