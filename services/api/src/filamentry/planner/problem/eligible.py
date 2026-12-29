"""Keep incomplete and conflicting work in the book, outside the timed search."""

from collections import defaultdict, deque
from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal

from filamentry.planner.engine.matching import is_accepted, same_text
from filamentry.planner.engine.run_rules import can_print
from filamentry.planner.engine.types import GateState, PlanningProblem, Run, Spool, SpoolPin

type Pins = Mapping[tuple[str, int], SpoolPin]
type Holds = Mapping[tuple[str, int, str], Decimal]

FIT = "Waiting for a fit check."
BEFORE = "Waiting for another plate."
ORDER = "Check the plate order. These plates wait for each other."
SLICE = "Needs a new slice."
TIME = "Print time unknown."
GRAMS = "Filament grams unknown."
STOCK = "Not enough free filament. Choose a spool or weigh it."
MATERIAL = "Check the material and slice for this spool."
CHANNELS = "This plate needs more slots than the printer has."
RULE = "Check the time or position rule for this plate."


def _missing(run: Run, problem: PlanningProblem, pins: Pins) -> str | None:
    if run.waits_for_slice or (run.holds_older_version and not run.older_version_allowed):
        return SLICE

    if run.duration_s is None or run.duration_s <= 0:
        return TIME

    if not run.channels or any(c.grams is None or c.reserve_g is None for c in run.channels):
        return GRAMS

    if not any(can_print(printer, run) for printer in problem.printers):
        return CHANNELS

    for need in run.channels:
        pin = pins.get((run.id, need.channel))

        if pin is not None:
            spool = next((s for s in problem.spools if s.id == pin.spool_id), None)

            if spool is None or not spool.material:
                return MATERIAL

            if need.material and not same_text(need.material, spool.material):
                return MATERIAL

    return None


def eligible_problem(
    problem: PlanningProblem, excluded: Mapping[str, str] | None = None
) -> tuple[PlanningProblem, dict[str, str]]:
    """Remove only affected branches. A missing predecessor must never become permission."""
    waiting = dict(excluded or {})
    pins = {(p.run_id, p.channel): p for p in problem.spool_pins}
    for run in problem.runs:
        reason = _missing(run, problem, pins)
        if reason:
            waiting.setdefault(run.id, reason)

    places: defaultdict[int, list[str]] = defaultdict(list)
    for position in problem.place_pins:
        places[position.place].append(position.run_id)
    for pinned in places.values():
        if len(pinned) > 1:
            for run_id in pinned:
                waiting.setdefault(run_id, RULE)

    for gate in problem.gates:
        if gate.state is not GateState.PASSED:
            for dependent in gate.dependents:
                waiting.setdefault(dependent, FIT)

    # Topological traversal also catches cycles, their descendants and missing predecessors.
    ids = {run.id for run in problem.runs}
    earlier = {one.run_id for one in (*problem.active, *problem.completed)}
    after: defaultdict[str, list[str]] = defaultdict(list)
    needed = dict.fromkeys(ids, 0)
    for edge in problem.dependencies:
        if edge.after in ids and edge.before not in earlier:
            after[edge.before].append(edge.after)
            needed[edge.after] += 1
            if edge.before not in ids:
                waiting.setdefault(edge.after, BEFORE)

    queue = deque(one for one in needed if needed[one] == 0)
    while queue:
        first = queue.popleft()
        for later in after[first]:
            if first in waiting:
                waiting.setdefault(later, BEFORE)
            needed[later] -= 1
            if not needed[later]:
                queue.append(later)

    for one, count in needed.items():
        if count:
            waiting.setdefault(one, ORDER)

    keep = ids - waiting.keys()
    named = keep | earlier

    eligible = replace(
        problem,
        runs=tuple(run for run in problem.runs if run.id in keep),
        spools=tuple(
            spool if spool.material else replace(spool, available_g=None)
            for spool in problem.spools
        ),
        dependencies=tuple(
            d for d in problem.dependencies if d.before in named and d.after in keep
        ),
        gates=(),
        spool_pins=tuple(p for p in problem.spool_pins if p.run_id in keep),
        place_pins=tuple(p for p in problem.place_pins if p.run_id in keep),
        start_pins=tuple(p for p in problem.start_pins if p.run_id in keep),
        order_pins=tuple(
            replace(p, run_ids=tuple(i for i in p.run_ids if i in keep))
            for p in problem.order_pins
            if any(i in keep for i in p.run_ids)
        ),
        accepted=tuple(p for p in problem.accepted if p.run_id in keep),
        first_run_ids=tuple(i for i in problem.first_run_ids if i in keep),
        deadlines=tuple(
            replace(d, run_ids=tuple(i for i in d.run_ids if i in named))
            for d in problem.deadlines
            if any(i in named for i in d.run_ids)
        ),
    )

    return eligible, waiting


def _free(spool: Spool) -> Decimal | None:
    if spool.available_g is None:
        return None

    return spool.available_g if spool.new_g is None else min(spool.available_g, spool.new_g)


def readiness(
    problem: PlanningProblem,
    *,
    held: Holds | None = None,
    excluded: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """A read-only check in queue order. Never borrow another plate's accepted hold.

    The caller supplies free stock *after* holds. Only the matching channel may reuse its
    own hold. Commit the trial deduction only if all channels fit on distinct spools.
    """
    eligible, waiting = eligible_problem(problem, excluded)
    pins = {(p.run_id, p.channel): p for p in eligible.spool_pins}
    free = {s.id: _free(s) for s in problem.spools}
    reserved = held or {}
    completed = {run.run_id for run in problem.completed}
    for edge in eligible.dependencies:
        if edge.before not in completed:
            waiting[edge.after] = BEFORE

    for run in eligible.runs:
        if run.id in waiting:
            continue

        trial: dict[str, Decimal] = {}
        for need in run.channels:
            amount = need.reserve_g
            if not amount:
                continue

            pin = pins.get((run.id, need.channel))
            candidates = sorted(
                problem.spools,
                key=lambda spool: (run.id, need.channel, spool.id) not in reserved,
            )
            for spool in candidates:
                if spool.id in trial or not spool.material or not is_accepted(spool, need, pin):
                    continue

                own = reserved.get((run.id, need.channel, spool.id), Decimal(0))
                left = free[spool.id]
                extra = max(Decimal(0), amount - own)
                if left is not None and left >= extra:
                    trial[spool.id] = left - extra
                    break
            else:
                waiting[run.id] = STOCK
                break
        else:
            free.update(trial)

    return waiting
