"""Which runs can be planned at all, and what stops the others.

These checks look at one run at a time, or at the filament alone. Whether the rest also fits in
time is for the search to find out.
"""

from filamentry.planner.engine.filament_screening import fit_filament, spool_blocker
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.run_rules import used_channels
from filamentry.planner.engine.selection import Selection
from filamentry.planner.engine.time_screening import time_blocker
from filamentry.planner.engine.types import (
    Blocker,
    BlockerKind,
    GateState,
    Run,
    Unplaced,
    UnplacedReason,
)


def screen(prepared: Prepared, meter: Meter) -> Selection:
    selection = Selection(set(prepared.runs))

    for run in prepared.runs.values():
        unplaced = _not_ready(prepared, run)

        if unplaced is not None:
            selection.leave_out(prepared, unplaced)

    ready = frozenset(selection.run_ids)

    for run in prepared.runs.values():
        if run.id not in selection.run_ids:
            continue

        blocker = _own_blocker(prepared, run, ready)

        if blocker is not None:
            selection.block(prepared, blocker)

    fit_filament(prepared, selection, meter)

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

    if run.waits_for_slice:
        # It stays in the plan. What nobody knows about it is left open there.
        return None

    missing = _missing_estimates(run)

    if missing:
        return Unplaced(run.id, UnplacedReason.MISSING_ESTIMATE, missing=missing)

    unknown = _unknown_filament(prepared, run)

    if unknown:
        return Unplaced(run.id, UnplacedReason.UNKNOWN_FILAMENT, missing=unknown)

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


# --- Runs that cannot be printed, whatever the others do -----------------------------------------


def _own_blocker(prepared: Prepared, run: Run, ready: frozenset[str]) -> Blocker | None:
    return (
        _printer_blocker(prepared, run)
        or spool_blocker(prepared, run)
        or time_blocker(prepared, run, ready)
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
