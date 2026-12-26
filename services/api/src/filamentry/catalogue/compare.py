"""Two revisions side by side, with what differs as codes and numbers (D2, "Compare").

Every difference says how the second one is, compared with the first.
"""

from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.catalogue.model_page import estimated_grams, plates_with, shape_files
from filamentry.catalogue.schemas_model import (
    ComparedRow,
    ComparedSide,
    Difference,
    DifferenceCode,
    DifferenceUnit,
    ModelComparison,
    RowDifference,
)
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library.schemas_page import ComparedRevision

# Sizes are shown with one decimal, so less than that is no difference.
_SHOWN_MM = Decimal("0.1")

_SAME = Difference(code=DifferenceCode.SAME)
_CANT_COMPARE = Difference(code=DifferenceCode.CANT_COMPARE)


def compare(session: Session, first_id: UUID, second_id: UUID) -> ModelComparison:
    sides = library.compared_sides(
        session,
        first_id,
        second_id,
        shape_files=lambda revisions: shape_files(session, revisions),
    )
    first = _with_figures(session, sides.first)
    second = _with_figures(session, sides.second)
    rows = [
        _height(first, second),
        _footprint(first, second),
        _without_difference(ComparedRow.NOTE, first.note, second.note),
        _material(first, second),
        _used(first, second),
        _estimate(first, second),
        _print_time(first, second),
        RowDifference(row=ComparedRow.RESULT, differences=[]),
    ]

    return ModelComparison(
        first=first,
        second=second,
        is_same_model=first.model_id == second.model_id,
        rows=[row for row in rows if row is not None],
    )


def _with_figures(session: Session, side: ComparedRevision) -> ComparedSide:
    plates = plates_with(imports.plates_for_revision(session, side.revision_id), side.revision_id)
    estimate = estimated_grams(plates) if plates else None
    times = [plate.duration_s if imports.counts(plate) else None for plate in plates]
    known_times = [one for one in times if one is not None]
    is_time_known = bool(times) and len(known_times) == len(times)

    return ComparedSide(
        **side.model_dump(),
        used_g=side.last_good_print.grams if side.last_good_print else None,
        estimate=estimate if estimate and estimate.known_g is not None else None,
        print_time_s=sum(known_times) if is_time_known else None,
    )


# --- Rows -----------------------------------------------------------------------------------------


def _without_difference(
    row: ComparedRow, first: str | None, second: str | None
) -> RowDifference | None:
    return RowDifference(row=row, differences=[]) if first or second else None


def _compared(
    first: Decimal | None,
    second: Decimal | None,
    codes: tuple[DifferenceCode, DifferenceCode],
    unit: DifferenceUnit,
) -> Difference:
    """``codes``: for a second one that is larger, and for one that is smaller."""
    if first is None or second is None:
        return _CANT_COMPARE

    amount = second - first

    if unit is DifferenceUnit.MM:
        amount = amount.quantize(_SHOWN_MM)

    if amount == 0:
        return _SAME

    larger, smaller = codes

    return Difference(code=larger if amount > 0 else smaller, amount=abs(amount), unit=unit)


def _height(first: ComparedSide, second: ComparedSide) -> RowDifference | None:
    one, other = first.size.value, second.size.value

    if one is None and other is None:
        return None

    difference = _compared(
        one.z if one else None,
        other.z if other else None,
        (DifferenceCode.TALLER, DifferenceCode.SHORTER),
        DifferenceUnit.MM,
    )

    return RowDifference(row=ComparedRow.HEIGHT, differences=[difference])


def _footprint(first: ComparedSide, second: ComparedSide) -> RowDifference | None:
    one, other = first.size.value, second.size.value

    if one is None and other is None:
        return None

    if one is None or other is None:
        return RowDifference(row=ComparedRow.FOOTPRINT, differences=[_CANT_COMPARE])

    both_ways = [
        _compared(
            one.x, other.x, (DifferenceCode.WIDER, DifferenceCode.NARROWER), DifferenceUnit.MM
        ),
        _compared(
            one.y, other.y, (DifferenceCode.DEEPER, DifferenceCode.LESS_DEEP), DifferenceUnit.MM
        ),
    ]
    differences = [found for found in both_ways if found.code is not DifferenceCode.SAME]

    return RowDifference(row=ComparedRow.FOOTPRINT, differences=differences or [_SAME])


def _material(first: ComparedSide, second: ComparedSide) -> RowDifference | None:
    one, other = first.material, second.material

    if one is None and other is None:
        return None

    if one is None or other is None:
        found = _CANT_COMPARE
    elif _names(first) == _names(second):
        found = _SAME
    else:
        found = Difference(code=DifferenceCode.DIFFERENT)

    return RowDifference(row=ComparedRow.MATERIAL, differences=[found])


def _names(side: ComparedSide) -> set[tuple[str, str]]:
    return {
        ((one.material or "").casefold(), (one.colour_name or "").casefold())
        for one in (side.material.filaments if side.material else ())
    }


def _used(first: ComparedSide, second: ComparedSide) -> RowDifference | None:
    if first.last_good_print is None and second.last_good_print is None:
        return None

    copies = [
        one.last_good_print.copies if one.last_good_print else None for one in (first, second)
    ]
    # The grams of two copies say nothing about those of one.
    is_as_many = copies[0] == copies[1]
    difference = _compared(
        first.used_g,
        second.used_g if is_as_many else None,
        (DifferenceCode.MORE, DifferenceCode.LESS),
        DifferenceUnit.GRAMS,
    )

    return RowDifference(row=ComparedRow.USED, differences=[difference])


def _complete_grams(side: ComparedSide) -> Decimal | None:
    """An "at least" can't be compared."""
    return side.estimate.known_g if side.estimate and side.estimate.is_complete else None


def _estimate(first: ComparedSide, second: ComparedSide) -> RowDifference | None:
    if first.estimate is None and second.estimate is None:
        return None

    difference = _compared(
        _complete_grams(first),
        _complete_grams(second),
        (DifferenceCode.MORE, DifferenceCode.LESS),
        DifferenceUnit.GRAMS,
    )

    return RowDifference(row=ComparedRow.ESTIMATE, differences=[difference])


def _print_time(first: ComparedSide, second: ComparedSide) -> RowDifference | None:
    one, other = first.print_time_s, second.print_time_s

    if one is None and other is None:
        return None

    difference = _compared(
        None if one is None else Decimal(one),
        None if other is None else Decimal(other),
        (DifferenceCode.LONGER, DifferenceCode.LESS_LONG),
        DifferenceUnit.SECONDS,
    )

    return RowDifference(row=ComparedRow.PRINT_TIME, differences=[difference])
