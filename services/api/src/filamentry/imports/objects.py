"""The objects a file places on its plates, and which part revision each one is a copy of."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import plates
from filamentry.imports.contracts import PlateContent
from filamentry.imports.models import Plate, ProjectObject
from filamentry.imports.parsing.types import ParsedFile, ParsedPlate
from filamentry.imports.values import file_stem


@dataclass(frozen=True)
class SeenObject:
    """One object of a file, with its copies over all plates."""

    key: str
    name: str
    fingerprint: str | None
    copies: int


def objects_on_plate(plate: ParsedPlate) -> dict[str, int]:
    """Object key to copies. A file that only lists names has one name per placed object."""
    if not plate.objects:
        return dict(Counter(plate.object_names))

    copies: Counter[str] = Counter()

    for entry in plate.objects:
        copies[entry.key] += entry.copies

    return dict(copies)


def seen_objects(parsed: ParsedFile) -> list[SeenObject]:
    copies: Counter[str] = Counter()

    for plate in parsed.plates:
        copies.update(objects_on_plate(plate))

    described = {entry.key: entry for entry in parsed.objects}
    # A file without plates, such as a plain mesh, still has its objects, once each.
    keys = list(dict.fromkeys([*described, *copies]))
    seen = []

    for key in keys:
        entry = described.get(key)
        seen.append(
            SeenObject(
                key=key,
                name=(entry.name if entry else None) or key,
                fingerprint=entry.fingerprint if entry else None,
                copies=copies[key] or 1,
            )
        )

    return seen


def file_objects(parsed: ParsedFile, file_name: str) -> list[SeenObject]:
    """The objects to link. A mesh that lists none, such as an STL, is one object itself."""
    seen = seen_objects(parsed)

    if seen or parsed.plates or parsed.geometry is None:
        return seen

    name = file_stem(file_name)

    return [SeenObject(name, name, parsed.geometry.fingerprint, 1)]


def object_rows(session: Session, project_id: UUID) -> dict[str, ProjectObject]:
    statement = select(ProjectObject).where(ProjectObject.project_id == project_id)

    return {row.key: row for row in session.scalars(statement)}


def store_objects(
    session: Session,
    project_id: UUID,
    seen: Sequence[SeenObject],
    revision_of_key: Mapping[str, UUID],
) -> dict[str, ProjectObject]:
    """Adds or updates the project's objects.

    ``revision_of_key`` holds every link that is certain for this file. An earlier link that is not
    in it does not fit the object as it is now, so it goes: kept, it would vouch for the new shape.
    """
    rows = object_rows(session, project_id)

    for entry in seen:
        row = rows.get(entry.key)

        if row is None:
            row = ProjectObject(project_id=project_id, key=entry.key, name=entry.name)
            session.add(row)
            rows[entry.key] = row

        # A sliced export has no meshes, so it must not wipe a known shape.
        row.fingerprint = entry.fingerprint or row.fingerprint
        row.revision_id = revision_of_key.get(entry.key)

    session.flush()

    return rows


def refresh_plate(session: Session, plate: Plate, rows: Mapping[str, ProjectObject]) -> bool:
    """Derives the plate's contents from its objects.

    Returns False when none of them is linked: contents the plate already had then stay.
    """
    copies: Counter[UUID] = Counter()
    unassigned: list[str] = []

    for key, count in plate.objects.items():
        row = rows.get(key)

        if row is not None and row.revision_id is not None:
            copies[row.revision_id] += count
        else:
            unassigned.extend([row.name if row else key] * count)

    plate.unassigned_objects = sorted(unassigned)

    if not copies:
        return False

    plates.set_contents(
        session,
        plate.id,
        [PlateContent(revision_id, count) for revision_id, count in copies.items()],
    )

    return True
