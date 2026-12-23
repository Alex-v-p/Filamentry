"""Which plate a plain G-code file is. The file does not say, so its number means nothing."""

import re
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports.contracts import PlateRequirement
from filamentry.imports.models import Plate
from filamentry.imports.parsing.types import ImportKind, ParsedFile, ParsedPlate
from filamentry.imports.queries import load_requirements
from filamentry.imports.values import plate_key

PLATE_IN_NAME = re.compile(r"plate[ _-]?(\d+)", re.IGNORECASE)
# The same tolerance as for matching printer jobs.
DURATION_TOLERANCE = 0.05


def is_unplaced_gcode(parsed: ParsedFile) -> bool:
    return (
        parsed.kind is ImportKind.GCODE
        and len(parsed.plates) == 1
        and parsed.plates[0].name is None
    )


def plates_to_choose(
    session: Session, model_id: UUID, revision_id: UUID | None, project_id: UUID | None
) -> list[PlateRequirement]:
    """The model's plates the file could be, narrowed to a revision or a chosen project."""
    conditions = [Plate.model_id == model_id]

    if project_id is not None:
        conditions.append(Plate.project_id == project_id)

    return [
        plate
        for plate in load_requirements(session, *conditions)
        if revision_id is None
        or not plate.contents
        or any(content.revision_id == revision_id for content in plate.contents)
    ]


def is_certain(
    session: Session, model_id: UUID, revision_id: UUID | None, choices: list[PlateRequirement]
) -> bool:
    """Whether the G-code can replace the slice of the only plate left without asking.

    For an upload to a revision, a plate that also prints other parts, or whose contents nobody
    knows, may well be another plate. Unknown contents are fine on the model's only plate.
    """
    if len(choices) != 1:
        return False

    contents = choices[0].contents

    if revision_id is None:
        return True

    if not contents:
        return len(plates_to_choose(session, model_id, None, None)) == 1

    return all(content.revision_id == revision_id for content in contents)


def plate_question(
    parsed_plate: ParsedPlate, file_name: str, plates: list[PlateRequirement]
) -> dict[str, Any]:
    """The plates to pick from, with the best guess first when anything speaks for one."""
    scored = []

    for plate in plates:
        score, reasons = _score(parsed_plate, file_name, plate)
        scored.append((score, plate, reasons))

    # A stable sort: without any hint the plates stay in their display order.
    scored.sort(key=lambda entry: -entry[0])
    best_score, best, _ = scored[0]
    is_clear = best_score > 0 and (len(scored) == 1 or best_score > scored[1][0])

    return {
        "plate_id": str(best.plate_id) if is_clear else None,
        "plates": [
            {
                "plate_id": str(plate.plate_id),
                "slicer_plate_id": plate.slicer_plate_id,
                "name": plate.name,
                "reasons": reasons,
            }
            for _, plate, reasons in scored
        ],
    }


def _score(
    parsed_plate: ParsedPlate, file_name: str, plate: PlateRequirement
) -> tuple[float, list[str]]:
    score = 0.0
    reasons = []
    in_name = PLATE_IN_NAME.search(file_name)

    if in_name and plate_key(in_name[1]) == plate_key(plate.slicer_plate_id):
        score += 0.6
        reasons.append("file_name_number")

    if parsed_plate.duration_s and plate.duration_s:
        difference = abs(parsed_plate.duration_s - plate.duration_s) / plate.duration_s

        if difference <= DURATION_TOLERANCE:
            score += 0.25
            reasons.append("same_duration")

    wanted = {c.material.casefold() for c in parsed_plate.channels if c.material}
    known = {c.material.casefold() for c in plate.channels if c.material}

    if wanted and wanted == known:
        score += 0.15
        reasons.append("same_materials")

    return score, reasons
