"""Whether a file is a new version of a project, or another project of the same model.

Plate numbers repeat in every project, so a number alone never lets one file replace a plate.
"""

from sqlalchemy.orm import Session

from filamentry.imports import parts, plates
from filamentry.imports.models import Plate, ProjectObject, SlicerProject
from filamentry.imports.objects import file_objects, object_rows, objects_on_plate
from filamentry.imports.parsing.types import ParsedFile, ParsedPlate
from filamentry.imports.values import normalised_name, plate_key


def is_new_version(
    session: Session, project: SlicerProject, parsed: ParsedFile, file_name: str
) -> bool:
    """Same shape, or every plate number both have also agrees on objects (or name)."""
    if parsed.geometry and project.fingerprint == parsed.geometry.fingerprint:
        return True

    rows = object_rows(session, project.id)
    known = {
        plate_key(plate.slicer_plate_id): plate
        for plate in plates.project_plates(session, project.id)
    }

    if not known:
        identities = {
            identity
            for entry in file_objects(parsed, file_name)
            for identity in _identities(entry.name, entry.fingerprint)
        }

        return any(identities & _identities(row.name, row.fingerprint) for row in rows.values())

    pairs = [
        (parsed_plate, known[key])
        for parsed_plate in parsed.plates
        if (key := plate_key(parsed_plate.slicer_plate_id)) in known
    ]

    return bool(pairs) and all(
        _corresponds(parsed, parsed_plate, plate, rows) for parsed_plate, plate in pairs
    )


def _identities(name: str, fingerprint: str | None) -> set[tuple[str, str]]:
    found = {("name", parts.name_key(name))}

    if fingerprint:
        found.add(("shape", fingerprint))

    return found


def _corresponds(
    parsed: ParsedFile,
    parsed_plate: ParsedPlate,
    plate: Plate,
    rows: dict[str, ProjectObject],
) -> bool:
    on_new = objects_on_plate(parsed_plate)

    # Without objects on one side, only the names can disagree.
    if not on_new or not plate.objects:
        return parsed_plate.name is None or normalised_name(parsed_plate.name) == normalised_name(
            plate.name
        )

    described = {entry.key: entry for entry in parsed.objects}
    new_identities: set[tuple[str, str]] = set()
    old_identities: set[tuple[str, str]] = set()

    for key in on_new:
        entry = described.get(key)
        new_identities |= _identities(
            (entry.name if entry else None) or key, entry.fingerprint if entry else None
        )

    for key in plate.objects:
        row = rows.get(key)
        old_identities |= _identities(row.name if row else key, row.fingerprint if row else None)

    return bool(new_identities & old_identities)
