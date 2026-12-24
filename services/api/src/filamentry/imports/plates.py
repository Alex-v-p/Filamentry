"""Writing plates, their contents, slices and estimates. Slices and estimates are append-only."""

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.signals import Provenance
from filamentry.core.text import visible_text
from filamentry.imports.contracts import ChannelRequirement, PlateContent
from filamentry.imports.models import Estimate, Plate, PlateContentRow, Slice, SlicerProject
from filamentry.imports.parsing.types import ParsedFile, ParsedPlate
from filamentry.imports.values import (
    channel_from_json,
    channel_to_json,
    normalised_name,
    plate_key,
    total_conflict,
)
from filamentry.library import service as library
from filamentry.library.contracts import Filament

# Estimates from these sources count as soon as they exist; the others wait for the owner.
ACCEPTED_ON_ARRIVAL = (Provenance.SLICER, Provenance.MANUAL)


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


def add_slice(
    session: Session,
    plate: Plate,
    parsed: ParsedFile,
    parsed_plate: ParsedPlate,
    *,
    model_file_id: UUID,
    stored_file_id: UUID,
) -> Slice:
    """A new current slice for the plate. The same file reference never adds a second one."""
    existing = session.scalar(
        select(Slice).where(Slice.plate_id == plate.id, Slice.model_file_id == model_file_id)
    )

    if existing is not None:
        return existing

    previous = current_slice(session, plate.id)
    session.execute(update(Slice).where(Slice.plate_id == plate.id).values(is_current=False))
    new_slice = Slice(
        plate_id=plate.id,
        model_file_id=model_file_id,
        stored_file_id=stored_file_id,
        is_current=True,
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

    if previous is not None and (
        (previous.printer_model, previous.nozzle_mm)
        != (new_slice.printer_model, new_slice.nozzle_mm)
    ):
        # The new slice's own estimate is added after this, so only older ones are flagged.
        mark_stale(session, plate.id, "Sliced again for another printer or nozzle.")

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


def mark_stale(
    session: Session,
    plate_id: UUID,
    reason: str,
    *,
    keep_source: Provenance | None = None,
    only_source: Provenance | None = None,
) -> None:
    """Flags the plate's estimates as outdated. They stay usable, but visibly stale."""
    statement = update(Estimate).where(
        Estimate.plate_id == plate_id, Estimate.superseded_by_id.is_(None)
    )

    if keep_source is not None:
        statement = statement.where(Estimate.source != keep_source)

    if only_source is not None:
        statement = statement.where(Estimate.source == only_source)

    session.execute(statement.values(stale_reason=reason))


def current_estimate(session: Session, plate_id: UUID) -> Estimate | None:
    """The newest accepted estimate that nothing replaced."""
    return session.scalar(
        select(Estimate)
        .where(
            Estimate.plate_id == plate_id,
            Estimate.superseded_by_id.is_(None),
            Estimate.accepted_at.is_not(None),
        )
        .order_by(Estimate.accepted_at.desc(), Estimate.id.desc())
        .limit(1)
    )


def add_estimate(
    session: Session,
    plate_id: UUID,
    *,
    source: Provenance,
    channels: Sequence[ChannelRequirement],
    total_grams: Decimal | None,
    duration_s: int | None,
    grams_include_waste: bool | None = None,
    conflicts: Sequence[str] = (),
    slice_id: UUID | None = None,
) -> Estimate:
    """Adds an estimate and replaces the previous one of the same source only."""
    channel_data = [channel_to_json(channel) for channel in channels]
    previous = session.scalar(
        select(Estimate).where(
            Estimate.plate_id == plate_id,
            Estimate.source == source,
            Estimate.superseded_by_id.is_(None),
        )
    )
    mismatch = total_conflict(total_grams, channels)
    estimate = Estimate(
        plate_id=plate_id,
        slice_id=slice_id,
        source=source,
        channels=channel_data,
        total_grams=total_grams,
        duration_s=duration_s,
        grams_include_waste=grams_include_waste,
        conflicts=[*conflicts, *([mismatch] if mismatch else [])],
        accepted_at=utc_now() if source in ACCEPTED_ON_ARRIVAL else None,
    )
    session.add(estimate)
    session.flush()

    if previous is not None:
        previous.superseded_by_id = estimate.id
        session.flush()

        if _materials(previous.channels) != _materials(channel_data):
            mark_stale(session, plate_id, "The material changed.", keep_source=source)

    if source is Provenance.SLICER:
        _report_filaments(session, plate_id)

    return estimate


def _report_filaments(session: Session, plate_id: UUID) -> None:
    """Tells the library what the slicer files of the model say it is printed in, in slicer order.

    The filters for material and colour go by that (D1), and the library can't ask for it.
    """
    model_id = session.scalars(select(Plate.model_id).where(Plate.id == plate_id)).one()
    of_model = session.scalars(
        select(Estimate.channels)
        .join(Plate, Plate.id == Estimate.plate_id)
        .where(
            Plate.model_id == model_id,
            Plate.archived_at.is_(None),
            Estimate.source == Provenance.SLICER,
            Estimate.superseded_by_id.is_(None),
        )
        .order_by(Plate.position, Plate.id)
    )
    channels = [channel_from_json(data) for estimate in of_model for data in estimate]

    used = [
        Filament(channel.material, channel.colour_name, channel.colour_hex)
        for channel in channels
        # A known 0 g isn't used.
        if channel.grams != 0
    ]

    # One that says nothing is just unknown.
    library.record_filaments(
        session, model_id, [one for one in used if one != Filament(None, None)]
    )


def _materials(channels: list[dict[str, str]]) -> set[str]:
    return {
        material for data in channels if (material := channel_from_json(data).material) is not None
    }


def has_figures(plate: ParsedPlate) -> bool:
    return (
        plate.total_grams is not None
        or plate.duration_s is not None
        or any(channel.grams is not None for channel in plate.channels)
    )


def is_only_listed(plate: ParsedPlate) -> bool:
    """A sliced export names every plate of its project, also the ones it holds nothing about."""
    return not (plate.has_slice or plate.payload_sha256 or has_figures(plate))


def apply_slice_data(
    session: Session,
    parsed: ParsedFile,
    parsed_plate: ParsedPlate,
    plate: Plate,
    *,
    model_file_id: UUID,
    stored_file_id: UUID,
) -> None:
    """Records the slice and estimate one file holds for a plate.

    A plate the file only lists (no slice, no figures) keeps everything it already had.
    """
    new_slice = None

    if parsed_plate.has_slice or parsed_plate.payload_sha256:
        new_slice = add_slice(
            session,
            plate,
            parsed,
            parsed_plate,
            model_file_id=model_file_id,
            stored_file_id=stored_file_id,
        )

    if not has_figures(parsed_plate):
        if new_slice is not None:
            # The old figures belong to another slice; this one's are unknown.
            mark_stale(
                session,
                plate.id,
                "Sliced again; the new file has no grams or print time.",
                only_source=Provenance.SLICER,
            )

        return

    add_estimate(
        session,
        plate.id,
        source=Provenance.SLICER,
        channels=[
            ChannelRequirement(
                channel=channel.channel,
                material=channel.material,
                colour_name=None,
                colour_hex=channel.colour_hex,
                grams=channel.grams,
            )
            for channel in parsed_plate.channels
        ],
        total_grams=parsed_plate.total_grams,
        duration_s=parsed_plate.duration_s,
        grams_include_waste=parsed_plate.grams_include_waste,
        conflicts=parsed_plate.conflicts,
        slice_id=None if new_slice is None else new_slice.id,
    )
