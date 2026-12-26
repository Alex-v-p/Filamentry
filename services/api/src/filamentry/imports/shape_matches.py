"""Finding known shapes that a new file may hold too, and comparing them exactly.

Equal fingerprints need no comparison. Another export of the same design gets another fingerprint,
so shapes of about the same size, or with as many triangles, are laid on each other by the reader.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.errors import NotFoundError
from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.models import ImportRecord, Shape
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import ParsedFile, ParsedObject
from filamentry.library import service as library

# A shape that lies on another side has its sides in another order, so they are sorted. One that was
# turned at an angle has other sides, and is found by its number of triangles.
_SIDE_MARGIN_MM = Decimal("0.1")
_MAX_PER_SHAPE = 8
_MAX_SHAPES = 40

_MM_PER_UNIT = {
    "um": Decimal("0.001"),
    "mm": Decimal(1),
    "cm": Decimal(10),
    "inch": Decimal("25.4"),
    "ft": Decimal("304.8"),
    "m": Decimal(1000),
}


@dataclass(frozen=True)
class Candidate:
    fingerprint: str
    path: Path


@dataclass(frozen=True)
class Match:
    """How a shape of the file compares with one that was known."""

    fingerprint: str
    known: str
    result: ShapeMatch


def _sides(entry: ParsedObject, unit: str | None) -> list[Decimal] | None:
    if entry.size_x is None or entry.size_y is None or entry.size_z is None:
        return None

    scale = _MM_PER_UNIT.get(unit or "mm")

    if scale is None:
        return None

    return sorted(side * scale for side in (entry.size_x, entry.size_y, entry.size_z))


def note_shapes(session: Session, parsed: ParsedFile, stored_file_id: UUID, file_name: str) -> None:
    """Remembers the size of every shape and one file that holds it."""
    unit = parsed.geometry.unit if parsed.geometry else None
    noted = {entry.fingerprint: entry for entry in parsed.objects if entry.fingerprint}

    # In one order, so that two files with the same shapes never wait for each other in a circle.
    for fingerprint, entry in sorted(noted.items()):
        sides = _sides(entry, unit)

        if sides is None:
            continue

        values = {
            "triangle_count": entry.triangle_count,
            "shortest_mm": sides[0],
            "middle_mm": sides[1],
            "longest_mm": sides[2],
            "stored_file_id": stored_file_id,
            "file_name": file_name,
            "object_key": entry.key,
        }
        session.execute(
            insert(Shape)
            .values(fingerprint=fingerprint, same_as=None, **values)
            .on_conflict_do_update(index_elements=[Shape.fingerprint], set_=values)
        )


def candidates(
    session: Session, parsed: ParsedFile, stored_file_id: UUID
) -> dict[str, list[Candidate]]:
    """Per shape of the file the known ones worth comparing, the newest first."""
    unit = parsed.geometry.unit if parsed.geometry else None
    own = {entry.fingerprint for entry in parsed.objects if entry.fingerprint}
    found: dict[str, list[Candidate]] = {}

    for entry in parsed.objects[:_MAX_SHAPES]:
        sides = _sides(entry, unit)

        if entry.fingerprint is None or sides is None or entry.fingerprint in found:
            continue

        by_size = and_(
            *(
                column.between(side - _SIDE_MARGIN_MM, side + _SIDE_MARGIN_MM)
                for column, side in zip(
                    (Shape.shortest_mm, Shape.middle_mm, Shape.longest_mm), sides, strict=True
                )
            )
        )
        rows = session.scalars(
            select(Shape)
            .where(
                or_(by_size, Shape.triangle_count == entry.triangle_count),
                Shape.fingerprint.not_in(own),
                Shape.stored_file_id.is_not(None),
                Shape.stored_file_id != stored_file_id,
            )
            .order_by(by_size.desc(), Shape.stored_file_id.desc())
            .limit(_MAX_PER_SHAPE)
        ).all()
        found[entry.fingerprint] = [
            Candidate(row.fingerprint, path)
            for row in rows
            if (path := _path_of_shape(session, row, except_file=stored_file_id))
        ]

    return {fingerprint: known for fingerprint, known in found.items() if known}


def _path_of_shape(session: Session, shape: Shape, *, except_file: UUID) -> Path | None:
    """A file that holds the shape. The noted one can be gone, such as a copy that was discarded,
    while a model still has another file with the shape."""
    if shape.stored_file_id is not None and (path := _path_of(session, shape.stored_file_id)):
        return path

    others = session.execute(
        select(ImportRecord.stored_file_id, ImportRecord.file_name)
        .where(
            ImportRecord.found.contains({"objects": [{"fingerprint": shape.fingerprint}]}),
            ImportRecord.stored_file_id != except_file,
        )
        # A file of the library stays longer than one that waits.
        .order_by(ImportRecord.model_id.is_(None), ImportRecord.id.desc())
    ).all()

    for stored_file_id, file_name in others:
        if path := _path_of(session, stored_file_id):
            shape.stored_file_id = stored_file_id
            shape.file_name = file_name

            return path

    # Nobody can compare it any more, so nothing is called the same.
    return None


def _path_of(session: Session, stored_file_id: UUID) -> Path | None:
    try:
        return library.stored_file_path(session, stored_file_id)
    except NotFoundError:
        return None


def compare(
    path: Path,
    to_compare: dict[str, list[Candidate]],
    *,
    while_waiting: Callable[[], None] = lambda: None,
) -> list[Match]:
    matches = []

    for fingerprint, known in to_compare.items():
        results = reader.compare_shapes(
            (path, fingerprint),
            [(one.path, one.fingerprint) for one in known],
            while_waiting=while_waiting,
        )
        matches += [
            Match(fingerprint, one.fingerprint, result)
            for one, result in zip(known, results, strict=True)
            if result is not ShapeMatch.DIFFERENT
        ]

    return matches


def link_same(session: Session, matches: Sequence[Match]) -> None:
    """Shapes that turned out to be the same count as one from now on (``shapes.same_shape``)."""
    for match in matches:
        if match.result is not ShapeMatch.SAME:
            continue

        root = session.scalar(select(Shape.same_as).where(Shape.fingerprint == match.known))
        root = root or match.known

        if root == match.fingerprint:
            continue

        # One step to the first shape, never a chain.
        session.execute(
            update(Shape)
            .where(or_(Shape.fingerprint == match.fingerprint, Shape.same_as == match.fingerprint))
            .where(Shape.fingerprint != root)
            .values(same_as=root)
        )
        session.execute(update(Shape).where(Shape.fingerprint == root).values(same_as=None))


def to_json(matches: Sequence[Match]) -> list[dict[str, Any]] | None:
    return [
        {"fingerprint": one.fingerprint, "known": one.known, "result": one.result.value}
        for one in matches
    ] or None


def from_json(data: Sequence[dict[str, Any]] | None) -> list[Match]:
    return [
        Match(one["fingerprint"], one["known"], ShapeMatch(one["result"])) for one in data or ()
    ]
