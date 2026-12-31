"""The table "Plates in order", with search, filter and order."""

from collections.abc import Callable, Sequence
from decimal import Decimal

from sqlalchemy.orm import Session

from filamentry.planner.follow.facts import read_plan_now
from filamentry.planner.follow.filament import PlanFilament
from filamentry.planner.follow.forecast import forecast_of
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.rows import PlanRows
from filamentry.planner.plan_contracts import RowStatus
from filamentry.planner.schemas_follow import (
    AcceptedRowView,
    PlannerPlateFilter,
    PlateSort,
    PlatesView,
)

# What is behind the owner, whatever became of it.
_PRINTED = (
    RowStatus.FAILED,
    RowStatus.PARTLY_GOOD,
    RowStatus.CANCELLED,
    RowStatus.FINISHED,
)

_BELONGS: dict[PlannerPlateFilter, Callable[[AcceptedRowView], bool]] = {
    PlannerPlateFilter.ALL: lambda _: True,
    PlannerPlateFilter.TO_PRINT: lambda row: row.place is not None and not row.has_started,
    PlannerPlateFilter.LEFT_OUT: lambda row: row.place is None,
    PlannerPlateFilter.TO_CONFIRM: lambda row: row.status is RowStatus.TO_CONFIRM,
    PlannerPlateFilter.FINISHED: lambda row: row.status in _PRINTED,
}


def list_plates(
    session: Session,
    *,
    search: str,
    chosen: PlannerPlateFilter,
    sort: PlateSort,
    limit: int,
    offset: int,
) -> PlatesView:
    """Of the accepted plan. Without one the list is empty."""
    now = read_plan_now(session)
    rows: list[AcceptedRowView] = []

    if now is not None:
        rows = PlanRows(now, forecast_of(now), Names(now), PlanFilament(now)).all

    found = [row for row in rows if _BELONGS[chosen](row) and _matches(row, search)]
    in_order = _sorted(found, sort)

    return PlatesView(
        items=in_order[offset : offset + limit],
        total=len(in_order),
        limit=limit,
        offset=offset,
        counts={one: sum(belongs(row) for row in rows) for one, belongs in _BELONGS.items()},
    )


def _matches(row: AcceptedRowView, search: str) -> bool:
    """By the number and name of the plate, and the names of its parts."""
    wanted = search.strip().casefold()
    texts = (row.plate.number, row.plate.name, *row.plate.part_names)

    return any(wanted in text.casefold() for text in texts if text is not None) or not wanted


def _sorted(rows: Sequence[AcceptedRowView], sort: PlateSort) -> list[AcceptedRowView]:
    """What is unknown comes last. Equal ones keep the order of the plan."""
    match sort:
        case PlateSort.PLAN:
            return list(rows)
        case PlateSort.NUMBER:
            return sorted(rows, key=lambda row: (row.plate.number is None, row.plate.number or ""))
        case PlateSort.LONGEST:
            return sorted(rows, key=lambda row: (row.duration_s is None, -(row.duration_s or 0)))
        case PlateSort.MOST_FILAMENT:
            return sorted(rows, key=_most_filament_first)


def _most_filament_first(row: AcceptedRowView) -> tuple[bool, Decimal]:
    grams = [line.estimate_g for line in row.lines if line.estimate_g is not None]

    # Two colours without their colour-change waste are never added up.
    if not grams or len(grams) != len(row.lines):
        return True, Decimal(0)

    return False, -(max(grams) if row.waste_missing else sum(grams, Decimal(0)))
