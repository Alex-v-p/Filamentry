"""The filament of planned prints: what a plan asks for, and what is held now.

Only ``spools`` holds and frees. Here is which lines that is about.
"""

from collections.abc import Collection, Iterable
from dataclasses import asdict
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import PlanRun
from filamentry.printer import service as printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationLine, ReservationState

_STILL_RESERVED = (ReservationState.HELD, ReservationState.AWAITING_SETTLEMENT)

_PROVENANCE = {"typed": Provenance.MANUAL, "last_print": Provenance.HISTORICAL}


def started_runs(session: Session, run_ids: Collection[UUID]) -> set[UUID]:
    """Those with a print, whatever became of it."""
    return {
        attempt.planned_run_id
        for attempt in printer.attempts_for_runs(session, sorted(run_ids))
        if attempt.planned_run_id is not None
    }


def without_a_record(session: Session, run_ids: Collection[UUID]) -> set[UUID]:
    """Those that aren't in the planning list. What such a print held could never be found again."""
    return set(run_ids) - set(session.scalars(select(RunRow.id).where(RunRow.id.in_(run_ids))))


def held_without_a_print(session: Session) -> dict[UUID, list[ReservationLine]]:
    """What planned prints that haven't started hold now, also one that is in no plan any more."""
    run_ids = session.scalars(select(RunRow.id)).all()
    held = {
        run_id: [one.line for one in found if one.state is ReservationState.HELD]
        for run_id, found in spools.reservations_for_runs(session, run_ids).items()
    }
    holding = {run_id for run_id, lines in held.items() if lines}

    return {run_id: held[run_id] for run_id in sorted(holding - started_runs(session, holding))}


def reserved_for(session: Session, run_ids: Collection[UUID]) -> list[ReservationLine]:
    """Everything that is still reserved for these, also for a print that runs or waits."""
    found = spools.reservations_for_runs(session, sorted(run_ids))

    return [one.line for of_run in found.values() for one in of_run if one.state in _STILL_RESERVED]


def total_g(lines: Iterable[ReservationLine]) -> Decimal:
    return sum((line.reserved_g for line in lines), Decimal(0))


def lines_to_reserve(session: Session, runs: Iterable[PlanRun]) -> list[ReservationLine]:
    """What accepting these holds: a colour with unknown grams, or without a spool, holds nothing.

    A print that had started when the plan was made keeps what it has.
    """
    planned = [run for run in runs if run.place is not None and not run.had_started]
    plate_ids = sorted({run.plate_id for run in planned})
    plates = imports.plate_requirements(session, plate_ids)
    origins = {
        one.summary.estimate_id: one.summary.origin
        for sets in imports.figure_sets(session, sorted(plates)).values()
        for one in sets
    }

    return [
        ReservationLine(
            planned_run_id=run.run_id,
            spool_id=line.spool_id,
            channel=line.channel,
            reserved_g=line.reserved_g,
            estimate_g=line.estimate_g,
            estimate_provenance=_PROVENANCE.get(
                "" if run.estimate_id is None else origins.get(run.estimate_id, ""),
                Provenance.SLICER,
            ),
            label=(
                f"Plate {plates[run.plate_id].slicer_plate_id} · {plates[run.plate_id].name}"
                if run.plate_id in plates
                else "A plate that is gone"
            ),
            simulated=run.is_demo,
            waste_missing=line.waste_missing,
        )
        for run in planned
        for line in run.lines
        if line.spool_id is not None and line.reserved_g and line.estimate_g is not None
    ]


# --- Kept with the plan, for Undo -----------------------------------------------------------------


def as_stored(lines: Iterable[ReservationLine]) -> list[dict[str, Any]]:
    return [
        {
            **asdict(line),
            "planned_run_id": str(line.planned_run_id),
            "spool_id": str(line.spool_id),
            "reserved_g": format_decimal(line.reserved_g),
            "estimate_g": format_decimal(line.estimate_g),
        }
        for line in lines
    ]


def read_lines(stored: Iterable[dict[str, Any]]) -> list[ReservationLine]:
    return [
        ReservationLine(
            **{
                **line,
                "planned_run_id": UUID(line["planned_run_id"]),
                "spool_id": UUID(line["spool_id"]),
                "reserved_g": Decimal(line["reserved_g"]),
                "estimate_g": Decimal(line["estimate_g"]),
                "estimate_provenance": Provenance(line["estimate_provenance"]),
            }
        )
        for line in stored
    ]


def stored_revisions(session: Session) -> dict[str, int]:
    """The stock number of every spool, as this transaction leaves it."""
    return {
        str(spool_id): stock.revision
        for spool_id, stock in spools.stock_for_plan(session, planned_runs=()).items()
    }


def read_revisions(stored: dict[str, int]) -> dict[UUID, int]:
    return {UUID(spool_id): revision for spool_id, revision in stored.items()}
