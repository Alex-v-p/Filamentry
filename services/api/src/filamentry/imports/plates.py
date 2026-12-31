"""Writing plates, their contents and slices. Slices are append-only."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.core.text import visible_text
from filamentry.imports.contracts import PlateContent
from filamentry.imports.models import Estimate, Plate, PlateContentRow, Slice, SlicerProject
from filamentry.imports.parsing.types import ParsedFile, ParsedPlate
from filamentry.imports.values import (
    channel_from_json,
    has_figures,
    normalised_name,
    plate_key,
)
from filamentry.library import service as library
from filamentry.library.contracts import Filament


def project_plates(session: Session, project_id: UUID) -> list[Plate]:
    statement = select(Plate).where(Plate.project_id == project_id).order_by(Plate.position)

    return list(session.scalars(statement))


def next_position(session: Session, model_id: UUID) -> int:
    last = session.scalar(select(func.max(Plate.position)).where(Plate.model_id == model_id))

    return 0 if last is None else last + 1


def _merge_channels(
    first: tuple[int, ...] | None, second: tuple[int, ...] | None
) -> tuple[int, ...] | None:
    if first is None or second is None:
        return None

    return tuple(sorted({*first, *second}))


def contents_of(session: Session, plate_id: UUID) -> list[PlateContent]:
    rows = session.scalars(
        select(PlateContentRow)
        .where(PlateContentRow.plate_id == plate_id)
        .order_by(PlateContentRow.revision_id)
    )

    return [content_of(row) for row in rows]


def content_of(row: PlateContentRow) -> PlateContent:
    channels = None if row.channels is None else tuple(row.channels)

    return PlateContent(row.revision_id, row.copies, channels)


def merged_contents(contents: Sequence[PlateContent]) -> list[PlateContent]:
    """One entry per revision, ordered as in ``contents_of``. Repeated ones add up their copies."""
    merged: dict[UUID, PlateContent] = {}

    for content in contents:
        if previous := merged.get(content.revision_id):
            content = PlateContent(
                content.revision_id,
                previous.copies + content.copies,
                _merge_channels(previous.channels, content.channels),
            )

        merged[content.revision_id] = content

    return sorted(merged.values(), key=lambda content: content.revision_id)


def set_contents(session: Session, plate_id: UUID, contents: Sequence[PlateContent]) -> None:
    """Replaces what a plate prints."""
    session.execute(delete(PlateContentRow).where(PlateContentRow.plate_id == plate_id))
    session.add_all(
        PlateContentRow(
            plate_id=plate_id,
            revision_id=content.revision_id,
            copies=content.copies,
            channels=None if content.channels is None else list(content.channels),
        )
        for content in merged_contents(contents)
    )
    session.flush()


def find_or_create_plate(session: Session, project: SlicerProject, parsed: ParsedPlate) -> Plate:
    """The project's plate with this slicer number, or a plate by hand it now backs."""
    wanted = plate_key(parsed.slicer_plate_id)

    for plate in project_plates(session, project.id):
        if plate_key(plate.slicer_plate_id) == wanted:
            return plate

    by_hand = _plate_by_hand(session, project.model_id, parsed)

    if by_hand is not None:
        by_hand.project_id = project.id
        session.flush()

        return by_hand

    plate = Plate(
        project_id=project.id,
        model_id=project.model_id,
        slicer_plate_id=parsed.slicer_plate_id,
        position=next_position(session, project.model_id),
        name=visible_text(parsed.name) or f"Plate {parsed.slicer_plate_id}",
        objects={},
        unassigned_objects=[],
    )
    session.add(plate)
    session.flush()

    return plate


def _plate_by_hand(session: Session, model_id: UUID, parsed: ParsedPlate) -> Plate | None:
    """A plate without a file that carries this plate number and name."""
    if parsed.name is None:
        return None

    candidates = session.scalars(
        select(Plate).where(
            Plate.model_id == model_id, Plate.project_id.is_(None), Plate.archived_at.is_(None)
        )
    )

    for plate in candidates:
        if plate_key(plate.slicer_plate_id) == plate_key(parsed.slicer_plate_id) and (
            normalised_name(plate.name) == normalised_name(parsed.name)
        ):
            return plate

    return None


def current_slice(session: Session, plate_id: UUID) -> Slice | None:
    return session.scalar(select(Slice).where(Slice.plate_id == plate_id, Slice.is_current))


def slice_of_file(session: Session, plate_id: UUID, model_file_id: UUID) -> Slice | None:
    return session.scalar(
        select(Slice).where(Slice.plate_id == plate_id, Slice.model_file_id == model_file_id)
    )


def add_slice(
    session: Session,
    plate: Plate,
    parsed: ParsedFile,
    parsed_plate: ParsedPlate,
    *,
    model_file_id: UUID,
    stored_file_id: UUID,
) -> Slice:
    """What a sliced file says about the plate. The same file reference never adds a second one.

    Which slice is the current one follows from the figures in use (``figure_store.py``).
    """
    existing = slice_of_file(session, plate.id, model_file_id)

    if existing is not None:
        return existing

    new_slice = Slice(
        plate_id=plate.id,
        model_file_id=model_file_id,
        stored_file_id=stored_file_id,
        is_current=False,
        has_printable_payload=parsed_plate.has_printable_payload,
        payload_sha256=parsed_plate.payload_sha256,
        printer_model=parsed.printer_model,
        nozzle_mm=parsed.nozzle_mm,
        bed_type=parsed.bed_type,
        layer_height_mm=parsed.layer_height_mm,
        authoring_tool=parsed.authoring_tool,
        estimate_tool=parsed.estimate_tool,
        contents=snapshot(contents_of(session, plate.id)),
    )
    session.add(new_slice)
    session.flush()

    return new_slice


def snapshot(contents: Sequence[PlateContent]) -> list[dict[str, object]] | None:
    """The contents as a slice keeps them."""
    if not contents:
        return None

    return [
        {
            "revision_id": str(content.revision_id),
            "copies": content.copies,
            "channels": None if content.channels is None else list(content.channels),
        }
        for content in contents
    ]


def current_estimate(session: Session, plate_id: UUID) -> Estimate | None:
    """The figures in use on the plate, whether they count or not."""
    return session.scalar(select(Estimate).where(Estimate.plate_id == plate_id, Estimate.is_in_use))


def report_filaments(session: Session, model_id: UUID) -> None:
    """Tells the library what the slicer files of the model say it is printed in, in slicer order.

    The filters for material and colour go by that (D1), and the library can't ask for it.
    """
    of_model = session.execute(
        select(Estimate.plate_id, Estimate.channels)
        .join(Plate, Plate.id == Estimate.plate_id)
        .where(
            Plate.model_id == model_id,
            Plate.archived_at.is_(None),
            Estimate.source == Provenance.SLICER,
            Estimate.place.is_not(None),
        )
        # Per plate the ones in use, else the newest.
        .order_by(Plate.position, Plate.id, Estimate.is_in_use.desc(), Estimate.id.desc())
    )
    per_plate: dict[UUID, list[dict[str, Any]]] = {}

    for plate_id, channels in of_model:
        per_plate.setdefault(plate_id, channels)

    known = [channel_from_json(data) for channels in per_plate.values() for data in channels]
    used = [
        Filament(channel.material, channel.colour_name, channel.colour_hex)
        for channel in known
        # A known 0 g isn't used.
        if channel.grams != 0
    ]

    # One that says nothing is just unknown.
    library.record_filaments(
        session, model_id, [one for one in used if one != Filament(None, None)]
    )


def is_only_listed(plate: ParsedPlate) -> bool:
    """A sliced export names every plate of its project, also the ones it holds nothing about."""
    return not (plate.has_slice or plate.payload_sha256 or has_figures(plate))
