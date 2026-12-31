"""What a piece that nobody recognised looks like: "Drive rail, but 2 mm longer" (D10, Q16.6).

Only a hint. The owner says what the piece is.
"""

from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports.grouping import name_key
from filamentry.imports.manual import load_plate
from filamentry.imports.models import ProjectObject, Shape
from filamentry.imports.objects import object_rows
from filamentry.imports.placed_shapes import fingerprints_of
from filamentry.library import service as library

# Sides that differ more than this share of the part aren't "looks like" any more.
_MOST_DIFFERENT = Decimal("0.1")
# A difference that nobody measures.
_SAME_SIDE_MM = Decimal("0.05")

type _Sides = tuple[Decimal, Decimal, Decimal]  # in mm, the shortest first


class HintReason(StrEnum):
    SAME_NAME = "same_name"
    ALMOST_SAME_SIZE = "almost_same_size"


class Side(StrEnum):
    SHORTEST = "shortest"
    MIDDLE = "middle"
    LONGEST = "longest"


@dataclass(frozen=True)
class ObjectHint:
    object_key: str
    name: str
    copies: int
    # None: it looks like no part, or nobody knows its size and its name says nothing.
    part_id: UUID | None = None
    reason: HintReason | None = None
    # The side that differs most, and by how much. Below 0: this piece is smaller. None: the sides
    # are the same, or one of the two sizes isn't known.
    side: Side | None = None
    difference_mm: Decimal | None = None


def hints_for(session: Session, plate_id: UUID) -> list[ObjectHint]:
    """One per object on this plate that is no part yet."""
    plate = load_plate(session, plate_id)

    if plate.project_id is None:
        return []

    rows = object_rows(session, plate.project_id)
    unknown = [
        rows[key]
        for key in plate.objects
        if key in rows and rows[key].revision_id is None and plate.unassigned_objects
    ]
    parts = [part for part in library.parts_of(session, plate.model_id) if part.best_revision]
    revision_ids = {
        part.best_revision.revision_id: part.part_id for part in parts if part.best_revision
    }
    names = {name_key(part.name): part.part_id for part in parts if part.name}
    sides = _sides_of_parts(session, revision_ids)
    own_sides = _sides_by_shape(session, {row.fingerprint for row in unknown if row.fingerprint})

    return [
        _hint(row, plate.objects[row.key], names, sides, own_sides.get(row.fingerprint or ""))
        for row in unknown
    ]


def _hint(
    row: ProjectObject,
    copies: int,
    names: dict[str, UUID],
    sides: dict[UUID, _Sides],
    own: _Sides | None,
) -> ObjectHint:
    by_name = names.get(name_key(row.name))

    if by_name is not None:
        side, difference = _difference(own, sides.get(by_name))

        return ObjectHint(
            row.key, row.name, copies, by_name, HintReason.SAME_NAME, side, difference
        )

    close = [
        (sum(abs(one - other) for one, other in zip(own, known, strict=True)), part_id)
        for part_id, known in sides.items()
        if own is not None and _is_close(own, known)
    ]

    if not close:
        return ObjectHint(row.key, row.name, copies)

    _, nearest = min(close)
    side, difference = _difference(own, sides[nearest])

    return ObjectHint(
        row.key, row.name, copies, nearest, HintReason.ALMOST_SAME_SIZE, side, difference
    )


def _is_close(own: _Sides, known: _Sides) -> bool:
    return all(
        abs(one - other) <= other * _MOST_DIFFERENT for one, other in zip(own, known, strict=True)
    )


def _difference(own: _Sides | None, known: _Sides | None) -> tuple[Side | None, Decimal | None]:
    if own is None or known is None:
        return None, None

    differences = [one - other for one, other in zip(own, known, strict=True)]
    side, largest = max(zip(Side, differences, strict=True), key=lambda one: abs(one[1]))

    return (side, largest) if abs(largest) > _SAME_SIDE_MM else (None, None)


def _sides_of_parts(session: Session, part_of: dict[UUID, UUID]) -> dict[UUID, _Sides]:
    """A part of several objects has no size of its own here."""
    shape_of = {
        part_of[revision_id]: fingerprints[0]
        for revision_id, fingerprints in fingerprints_of(session, part_of.keys()).items()
        if len(fingerprints) == 1
    }
    sides = _sides_by_shape(session, shape_of.values())

    return {part_id: sides[one] for part_id, one in shape_of.items() if one in sides}


def _sides_by_shape(session: Session, fingerprints: Collection[str]) -> dict[str, _Sides]:
    rows = session.scalars(select(Shape).where(Shape.fingerprint.in_(fingerprints)))

    return {
        row.fingerprint: (row.shortest_mm, row.middle_mm, row.longest_mm)
        for row in rows
        if row.shortest_mm is not None and row.middle_mm is not None and row.longest_mm is not None
    }
