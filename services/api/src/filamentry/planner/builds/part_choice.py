"""What "Parts and colours" does to the plates of a project (Q21 opened from K1).

Q21 decides which parts and how many sets; K1 decides the copies of each plate (D5). So only what
differs between the old and the new choice reaches the copies: extra ones that the owner asked for
stay, and so does a print that waits to be printed again. Copies that are only still there because
they were printed are used first when more are needed.
"""

from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import PartInfo
from filamentry.planner.builds.adding import new_part, plate_rows
from filamentry.planner.builds.runs import started_copies
from filamentry.planner.builds.wanted import pieces_wanted, plates_for_parts
from filamentry.planner.items import MOST_COPIES
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow
from filamentry.planner.schemas_draft import PartsChange

type Pieces = Counter[UUID]  # by part


@dataclass(frozen=True)
class ChosenPlates:
    # Of every plate that the project has or gets. 0: it goes out of the project.
    copies: dict[UUID, int]
    # Those that print a chosen part: asking for them takes back that one was removed.
    asked_for: frozenset[UUID]


def choose(session: Session, project: ProjectRow, change: PartsChange) -> ChosenPlates:
    """What the plates become with this choice, on top of what is stored. It changes nothing."""
    before = part_rows(session, project.id)
    after = [*_with_choice(before, change), *newly_answered(session, project, change)]
    rows = plate_rows(session, project.id)
    offered = imports.plates_for_model(session, project.model_id)
    was_needed = plates_for_parts(session, before, offered, project.sets)
    is_needed = plates_for_parts(session, after, offered, change.sets)

    plates = {plate.plate_id: plate for plate in offered}
    known = plates | imports.plate_requirements(session, [row.plate_id for row in rows])
    pieces = _pieces_on(session, known)
    wanted = {part.part_id: pieces_wanted(part, change.sets) for part in after if part.is_included}
    copies: dict[UUID, int] = {}

    for row in rows:
        plate_id = row.plate_id
        is_dropped = plate_id in was_needed and plate_id not in is_needed
        is_wanted = (
            plate_id in plates and not is_dropped and _is_for(pieces.get(plate_id), wanted.keys())
        )
        copies[plate_id] = _copies_of(
            session,
            row,
            was_needed.get(plate_id, 0),
            is_needed.get(plate_id, 0),
            is_wanted=is_wanted,
        )

    _add_what_is_missing(copies, is_needed, wanted, pieces)

    return ChosenPlates(
        copies,
        frozenset(
            plate_id
            for plate_id, number in copies.items()
            if number and pieces.get(plate_id, Counter()).keys() & wanted.keys()
        ),
    )


def part_rows(session: Session, project_id: UUID) -> list[ProjectPartRow]:
    return list(
        session.scalars(
            select(ProjectPartRow)
            .where(ProjectPartRow.project_id == project_id)
            .order_by(ProjectPartRow.part_id)
        )
    )


def parts_without_choice(session: Session, project: ProjectRow) -> list[PartInfo]:
    """Parts that the project says nothing about, because they got their first file after it was
    made. The owner is asked about them."""
    known = {part.part_id for part in part_rows(session, project.id)}

    return [
        part
        for part in library.parts_of(session, project.model_id)
        if part.best_revision is not None and part.part_id not in known
    ]


def newly_answered(
    session: Session, project: ProjectRow, change: PartsChange
) -> list[ProjectPartRow]:
    """The project's own copies of those parts, once the owner answered. They aren't stored."""
    choices = {one.part_id: one for one in change.parts}

    return [
        new_part(project.id, part, choices[part.part_id])
        for part in parts_without_choice(session, project)
        if part.part_id in choices
    ]


def _with_choice(parts: list[ProjectPartRow], change: PartsChange) -> list[ProjectPartRow]:
    """Copies that belong to no session, so nothing is stored."""
    is_included = {one.part_id: one.is_included for one in change.parts}

    return [
        ProjectPartRow(
            part_id=part.part_id,
            revision_id=part.revision_id,
            needed=part.needed,
            kind=part.kind,
            is_included=is_included.get(part.part_id, part.is_included),
        )
        for part in parts
    ]


def _pieces_on(session: Session, plates: Mapping[UUID, PlateRequirement]) -> dict[UUID, Pieces]:
    """Only of plates whose contents are known."""
    refs = library.revision_refs(
        session, sorted({one.revision_id for plate in plates.values() for one in plate.contents})
    )
    found: dict[UUID, Pieces] = {}

    for plate_id, plate in plates.items():
        if not plate.contents_known:
            continue

        found[plate_id] = Counter()

        for one in plate.contents:
            if one.revision_id in refs:
                found[plate_id][refs[one.revision_id].part_id] += one.copies

    return found


def _is_for(pieces: Pieces | None, part_ids: Collection[UUID]) -> bool:
    """A plate of which nobody knows the contents stays."""
    return not pieces or any(part_id in part_ids for part_id in pieces)


def _copies_of(
    session: Session, row: ProjectPlateRow, was_needed: int, is_needed: int, *, is_wanted: bool
) -> int:
    if row.is_removed:
        return 0

    started = started_copies(session, row.project_id, row.plate_id)

    if not is_wanted:
        return started

    if was_needed == 0:
        copies = max(row.copies, is_needed)
    else:
        more = is_needed - was_needed
        # Printed or printing, and above what the old choice needed: these are there already.
        printed_extra = max(min(started, row.copies) - was_needed, 0)
        copies = row.copies + more - min(printed_extra, max(more, 0))

    return min(max(copies, started, 1), MOST_COPIES)


def _add_what_is_missing(
    copies: dict[UUID, int],
    is_needed: Mapping[UUID, int],
    wanted: Mapping[UUID, int],
    pieces: Mapping[UUID, Pieces],
) -> None:
    """A plate that isn't there, or was removed, comes (back) when a chosen part needs it."""
    covered: Pieces = Counter()

    for plate_id, number in copies.items():
        for part_id, on_plate in pieces.get(plate_id, Counter()).items():
            covered[part_id] += number * on_plate

    for plate_id, number in is_needed.items():
        if copies.get(plate_id):
            continue

        if any(covered[part_id] < wanted.get(part_id, 0) for part_id in pieces[plate_id]):
            copies[plate_id] = min(number, MOST_COPIES)

            for part_id, on_plate in pieces[plate_id].items():
                covered[part_id] += copies[plate_id] * on_plate
