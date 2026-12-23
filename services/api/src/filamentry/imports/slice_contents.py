"""Keeping what the current slice printed in step with parts that are linked or corrected later."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import plates
from filamentry.imports.models import ImportRecord, Plate, Slice, SlicerProject
from filamentry.imports.objects import objects_on_plate
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.values import plate_key


def update_current_slice(session: Session, plate: Plate) -> None:
    """The slice follows a correction, unless the plate was changed by a file after it."""
    current = plates.current_slice(session, plate.id)

    if current is None or not _still_describes(session, plate, current):
        return

    current.contents = plates.snapshot(plates.contents_of(session, plate.id)) or current.contents


def _still_describes(session: Session, plate: Plate, current: Slice) -> bool:
    """Whether the plate has the objects and shapes it had when this slice was stored."""
    project = session.get(SlicerProject, plate.project_id) if plate.project_id else None

    if project is None:
        return False

    # References get rising ids when a file is attached; a record can wait for an answer first.
    records = session.scalars(
        select(ImportRecord)
        .where(
            ImportRecord.project_id == project.id,
            ImportRecord.model_file_id <= current.model_file_id,
            ImportRecord.found.is_not(None),
        )
        .order_by(ImportRecord.model_file_id)
    )
    fingerprint: str | None = None
    objects: dict[str, int] = {}

    for record in records:
        parsed = ParsedFile.model_validate(record.found)

        if parsed.geometry is not None:
            fingerprint = parsed.geometry.fingerprint

        for parsed_plate in parsed.plates:
            if plate_key(parsed_plate.slicer_plate_id) == plate_key(plate.slicer_plate_id):
                objects = objects_on_plate(parsed_plate) or objects

    return fingerprint == project.fingerprint and objects == plate.objects
