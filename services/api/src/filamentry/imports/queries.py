"""Reading plates the way other modules need them."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.imports.contracts import (
    ChannelRequirement,
    KnownTotals,
    PlateContent,
    PlateQuery,
    PlateReadiness,
    PlateRequirement,
    PlateSearchResult,
)
from filamentry.imports.models import Estimate, Plate, PlateContentRow, Slice, SlicerProject
from filamentry.imports.plates import content_of
from filamentry.imports.values import channel_from_json, total_of
from filamentry.library import service as library


def readiness_of(
    estimate: Estimate | None,
    channels: Sequence[ChannelRequirement],
    total_grams: Decimal | None,
    current: Slice | None,
) -> PlateReadiness:
    has_figures = (
        total_grams is not None
        or (estimate is not None and estimate.duration_s is not None)
        or any(channel.grams is not None for channel in channels)
    )

    if estimate is None or not has_figures:
        return PlateReadiness.NO_ESTIMATE

    if (
        total_grams is None
        or estimate.duration_s is None
        or any(channel.grams is None for channel in channels)
    ):
        return PlateReadiness.PARTIAL

    # A slicer figure of an older slice does not make the current one ready.
    belongs = estimate.stale_reason is None and (
        estimate.slice_id is None or (current is not None and estimate.slice_id == current.id)
    )

    if current is not None and current.has_printable_payload and belongs:
        return PlateReadiness.SLICED

    return PlateReadiness.ESTIMATED


def load_requirements(
    session: Session, *conditions: ColumnElement[bool], include_archived: bool = False
) -> list[PlateRequirement]:
    """The plates that match, with their current slice and estimate, in display order."""
    statement = select(Plate).where(*conditions).order_by(Plate.model_id, Plate.position, Plate.id)

    if not include_archived:
        statement = statement.where(Plate.archived_at.is_(None))

    plates = list(session.scalars(statement))
    plate_ids = [plate.id for plate in plates]

    contents: defaultdict[UUID, list[PlateContent]] = defaultdict(list)
    content_rows = session.scalars(
        select(PlateContentRow)
        .where(PlateContentRow.plate_id.in_(plate_ids))
        .order_by(PlateContentRow.plate_id, PlateContentRow.revision_id)
    )

    for row in content_rows:
        contents[row.plate_id].append(content_of(row))

    older = _older_revisions(session, contents.values())

    slices = {
        row.plate_id: row
        for row in session.scalars(
            select(Slice).where(Slice.plate_id.in_(plate_ids), Slice.is_current)
        )
    }

    # Ordered oldest first, so the newest accepted estimate of a plate is the one that stays.
    estimates = {
        row.plate_id: row
        for row in session.scalars(
            select(Estimate)
            .where(
                Estimate.plate_id.in_(plate_ids),
                Estimate.superseded_by_id.is_(None),
                Estimate.accepted_at.is_not(None),
            )
            .order_by(Estimate.accepted_at, Estimate.id)
        )
    }

    projects = {
        row.id: row
        for row in session.scalars(
            select(SlicerProject).where(
                SlicerProject.id.in_([plate.project_id for plate in plates if plate.project_id])
            )
        )
    }

    return [
        _requirement(
            plate,
            tuple(contents[plate.id]),
            any(content.revision_id in older for content in contents[plate.id]),
            estimates.get(plate.id),
            slices.get(plate.id),
            projects.get(plate.project_id) if plate.project_id else None,
        )
        for plate in plates
    ]


def _older_revisions(session: Session, contents: Iterable[Sequence[PlateContent]]) -> set[UUID]:
    """Revisions on these plates that are no longer the one in use for their part."""
    revision_ids = {content.revision_id for plate in contents for content in plate}

    if not revision_ids:
        return set()

    refs = library.revision_refs(session, list(revision_ids))
    in_use = {
        part.part_id: part.best_revision.revision_id
        for model_id in {ref.model_id for ref in refs.values()}
        for part in library.parts_of(session, model_id)
        if part.best_revision is not None
    }

    return {
        revision_id
        for revision_id, ref in refs.items()
        if in_use.get(ref.part_id, revision_id) != revision_id
    }


def _requirement(
    plate: Plate,
    contents: tuple[PlateContent, ...],
    holds_older_version: bool,
    estimate: Estimate | None,
    current: Slice | None,
    project: SlicerProject | None,
) -> PlateRequirement:
    channels = tuple(channel_from_json(data) for data in estimate.channels) if estimate else ()
    total_grams = total_of(estimate.total_grams, channels) if estimate else None
    source: Any = current or project

    return PlateRequirement(
        plate_id=plate.id,
        slicer_project_id=plate.project_id,
        model_file_id=current.model_file_id
        if current
        else (project.model_file_id if project else None),
        estimate_id=estimate.id if estimate else None,
        model_id=plate.model_id,
        contents=contents,
        unassigned_objects=tuple(plate.unassigned_objects),
        contents_known=bool(contents) or bool(plate.objects),
        holds_older_version=holds_older_version,
        slicer_plate_id=plate.slicer_plate_id,
        name=plate.name,
        channels=channels,
        total_grams=total_grams,
        duration_s=estimate.duration_s if estimate else None,
        estimate_provenance=Provenance(estimate.source) if estimate else None,
        estimate_stale=bool(estimate and estimate.stale_reason),
        grams_include_waste=estimate.grams_include_waste if estimate else None,
        readiness=readiness_of(estimate, channels, total_grams, current),
        slice_id=current.id if current else None,
        printer_model=source.printer_model if source else None,
        nozzle_mm=source.nozzle_mm if source else None,
        conflicts=tuple(estimate.conflicts) if estimate else (),
    )


def totals_of(plates: Sequence[PlateRequirement]) -> KnownTotals:
    return KnownTotals(
        known_grams=sum(
            (plate.total_grams for plate in plates if plate.total_grams is not None), Decimal(0)
        ),
        plates_without_grams=sum(plate.total_grams is None for plate in plates),
        known_duration_s=sum(plate.duration_s or 0 for plate in plates),
        plates_without_duration=sum(plate.duration_s is None for plate in plates),
    )


def search_plates(session: Session, query: PlateQuery) -> PlateSearchResult:
    """Plates that fit the limits, and apart from them those we know too little about."""
    matching: list[PlateRequirement] = []
    missing: list[PlateRequirement] = []
    wanted_revisions = None if query.revision_ids is None else set(query.revision_ids)

    for plate in load_requirements(session):
        if wanted_revisions is not None and not wanted_revisions & {
            content.revision_id for content in plate.contents
        }:
            continue

        verdict = _fits(plate, query)

        if verdict is None:
            missing.append(plate)
        elif verdict:
            matching.append(plate)

    return PlateSearchResult(matching=tuple(matching), missing_estimate=tuple(missing))


def _same(wanted: str | None, actual: str | None) -> bool:
    return wanted is None or (actual or "").casefold() == wanted.casefold()


def _fits(plate: PlateRequirement, query: PlateQuery) -> bool | None:
    """True or False when the known figures decide it, None when something needed is unknown."""
    grams = plate.total_grams

    if query.material is not None or query.colour_name is not None:
        # A filament listed with a known 0 g is not used by the plate.
        used = [channel for channel in plate.channels if channel.grams != 0]
        wanted = [
            channel
            for channel in used
            if _same(query.material, channel.material)
            and _same(query.colour_name, channel.colour_name)
        ]
        described = used and all(
            (query.material is None or channel.material)
            and (query.colour_name is None or channel.colour_name)
            for channel in used
        )

        if not wanted:
            return False if described else None

        grams = total_of(None, wanted)

    if (query.max_grams is not None and grams is None) or (
        query.max_duration_s is not None and plate.duration_s is None
    ):
        return None

    if plate.readiness is PlateReadiness.NO_ESTIMATE:
        return None

    too_heavy = query.max_grams is not None and grams is not None and grams > query.max_grams
    too_long = (
        query.max_duration_s is not None
        and plate.duration_s is not None
        and plate.duration_s > query.max_duration_s
    )

    return not too_heavy and not too_long
