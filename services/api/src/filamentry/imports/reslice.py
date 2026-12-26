"""Whether a file is a new version of a project, or another project of the same model.

Plate numbers repeat in every project, so a number alone never lets one file replace a plate. Nor
does one shared object: a file with only a spare rail is not a new version of the whole kit.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from filamentry.imports import plates
from filamentry.imports.grouping import name_key
from filamentry.imports.models import Plate, ProjectObject, SlicerProject
from filamentry.imports.objects import file_objects, object_rows, objects_on_plate
from filamentry.imports.parsing.types import ParsedFile, ParsedPlate
from filamentry.imports.values import normalised_name, plate_key


@dataclass(frozen=True)
class Placed:
    """An object with everything it can be recognised by, and its number of copies."""

    identities: frozenset[tuple[str, str]]
    copies: int


def newest_version(
    session: Session, projects: Sequence[SlicerProject], parsed: ParsedFile, file_name: str
) -> SlicerProject | None:
    """The project this file is a new version of. None: it replaces nothing that is stored.

    ``projects`` come in the order of their files, the newest last.
    """
    versions = [
        project for project in projects if _is_new_version(session, project, parsed, file_name)
    ]
    same_file = [project for project in versions if _is_same_file(project, file_name)]
    best = same_file or versions

    return best[-1] if best else None


def contradicts(
    session: Session, project: SlicerProject, parsed: ParsedFile, file_name: str
) -> bool:
    """Whether a slice holds something else than the project's plate with the same number."""
    rows = object_rows(session, project.id)
    known = _plates_by_key(session, project)
    same_file = _is_same_file(project, file_name)

    return any(
        not _corresponds(parsed, parsed_plate, known[key], rows, same_file)
        for parsed_plate in parsed.plates
        if (key := plate_key(parsed_plate.slicer_plate_id)) in known
        and not plates.is_only_listed(parsed_plate)
    )


def _is_new_version(
    session: Session, project: SlicerProject, parsed: ParsedFile, file_name: str
) -> bool:
    """Same shape, or plates that agree. Differences are accepted from the same file name only."""
    if parsed.geometry and project.fingerprint == parsed.geometry.fingerprint:
        return True

    rows = object_rows(session, project.id)
    known = _plates_by_key(session, project)
    same_file = _is_same_file(project, file_name)

    if not known:
        old = [_placed(row.name, row.fingerprint, 1) for row in rows.values()]
        new = [
            _placed(entry.name, entry.fingerprint, 1) for entry in file_objects(parsed, file_name)
        ]

        return _have_overlap(old, new) and (same_file or _are_equal(old, new))

    incoming = {plate_key(plate.slicer_plate_id): plate for plate in parsed.plates}
    shared = known.keys() & incoming.keys()

    if not shared or (known.keys() != incoming.keys() and not same_file):
        return False

    return all(_corresponds(parsed, incoming[key], known[key], rows, same_file) for key in shared)


def _plates_by_key(session: Session, project: SlicerProject) -> dict[str, Plate]:
    return {
        plate_key(plate.slicer_plate_id): plate
        for plate in plates.project_plates(session, project.id)
    }


def _is_same_file(project: SlicerProject, file_name: str) -> bool:
    return normalised_name(project.display_name) == normalised_name(file_name)


def _corresponds(
    parsed: ParsedFile,
    parsed_plate: ParsedPlate,
    plate: Plate,
    rows: Mapping[str, ProjectObject],
    same_file: bool,
) -> bool:
    same_name = parsed_plate.name is None or (
        normalised_name(parsed_plate.name) == normalised_name(plate.name)
    )
    on_new = objects_on_plate(parsed_plate)

    # Without objects on one side, only the names can disagree.
    if not on_new or not plate.objects:
        return same_name

    described = {entry.key: entry for entry in parsed.objects}
    new = []
    old = []

    for key, copies in on_new.items():
        entry = described.get(key)
        name = (entry.name if entry else None) or key
        new.append(_placed(name, entry.fingerprint if entry else None, copies))

    for key, copies in plate.objects.items():
        row = rows.get(key)
        old.append(_placed(row.name if row else key, row.fingerprint if row else None, copies))

    # Objects added to or taken off a plate: only the same plate of the same file says so.
    return _have_overlap(old, new) and ((same_file and same_name) or _are_equal(old, new))


def _placed(name: str, fingerprint: str | None, copies: int) -> Placed:
    identities = {("name", name_key(name))}

    if fingerprint:
        identities.add(("shape", fingerprint))

    return Placed(frozenset(identities), copies)


def _have_overlap(old: Sequence[Placed], new: Sequence[Placed]) -> bool:
    return any(before.identities & after.identities for before in old for after in new)


def _are_equal(old: Sequence[Placed], new: Sequence[Placed]) -> bool:
    """The same objects by name or shape, in the same numbers. A shape may have changed."""
    return (
        _all_found(old, new)
        and _all_found(new, old)
        and sum(entry.copies for entry in old) == sum(entry.copies for entry in new)
    )


def _all_found(wanted: Sequence[Placed], among: Sequence[Placed]) -> bool:
    return all(any(entry.identities & other.identities for other in among) for entry in wanted)
