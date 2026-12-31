"""Reading plates the way other modules need them."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.imports.contracts import (
    EstimateOrigin,
    EstimateState,
    KnownTotals,
    PlateContent,
    PlateQuery,
    PlateReadiness,
    PlateRequirement,
    PlateSearchResult,
)
from filamentry.imports.estimate_state import JudgedEstimate, counts, judge_plates, values_out
from filamentry.imports.figure_catch_up import present_states
from filamentry.imports.figure_views import (
    FilesOfRevisions,
    choices_of,
    files_of,
    project_of,
    questions_of,
    slice_first,
    summary_of,
)
from filamentry.imports.figures.plate_state import PlateState
from filamentry.imports.figures.rows import Row
from filamentry.imports.models import Plate, PlateContentRow, Slice, SlicerProject
from filamentry.imports.plates import content_of
from filamentry.imports.values import conflicts_from_json, shown_figures, total_of


def readiness_of(judged: JudgedEstimate | None, current: Slice | None) -> PlateReadiness:
    if judged is None:
        return PlateReadiness.NO_ESTIMATE

    channels, total_grams, duration_s = shown_figures(judged.estimate)
    grams = [total_grams, *(channel.grams for channel in channels)]

    if duration_s is None and all(value is None for value in grams):
        return PlateReadiness.NO_ESTIMATE

    if judged.state is EstimateState.INCOMPLETE:
        return PlateReadiness.PARTIAL

    # Figures that don't count don't make a slice ready.
    belongs = judged.state is EstimateState.CURRENT and (
        judged.estimate.slice_id is None
        or (current is not None and judged.estimate.slice_id == current.id)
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

    states = present_states(session, plate_ids)
    judged = judge_plates(session, plate_ids, states)
    contents = _contents(session, plate_ids, states)
    files = files_of(session, states.values())

    slices = {
        row.plate_id: row
        for row in session.scalars(
            select(Slice).where(Slice.plate_id.in_(plate_ids), Slice.is_current)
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
            contents[plate.id],
            states[plate.id],
            judged.get(plate.id),
            slices.get(plate.id),
            projects.get(plate.project_id) if plate.project_id else None,
            files,
        )
        for plate in plates
    ]


def _contents(
    session: Session, plate_ids: Sequence[UUID], states: Mapping[UUID, PlateState]
) -> dict[UUID, tuple[PlateContent, ...]]:
    """What each plate prints: the revisions in use, also when nothing was stored about that yet."""
    channels: defaultdict[UUID, dict[UUID, tuple[int, ...] | None]] = defaultdict(dict)
    rows = session.scalars(
        select(PlateContentRow)
        .where(PlateContentRow.plate_id.in_(plate_ids))
        .order_by(PlateContentRow.plate_id, PlateContentRow.revision_id)
    )

    for row in rows:
        channels[row.plate_id][row.revision_id] = content_of(row).channels

    return {
        plate_id: tuple(
            sorted(
                (
                    PlateContent(
                        UUID(one.revision), one.copies, channels[plate_id].get(UUID(one.revision))
                    )
                    for one in states[plate_id].contents
                    if one.revision is not None
                ),
                key=lambda one: one.revision_id,
            )
        )
        for plate_id in plate_ids
    }


def _was_made_for_older_version(judged: JudgedEstimate | None) -> bool:
    """The figures in use are about another revision than the plate has now."""
    return judged is not None and any(
        one.row == Row.SHAPE.code for one in judged.verdict.differences
    )


def _requirement(
    plate: Plate,
    contents: tuple[PlateContent, ...],
    state: PlateState,
    judged: JudgedEstimate | None,
    current: Slice | None,
    project: SlicerProject | None,
    files: FilesOfRevisions,
) -> PlateRequirement:
    estimate = judged.estimate if judged else None
    channels, total_grams, duration_s = shown_figures(estimate) if estimate else ((), None, None)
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
        holds_older_version=_was_made_for_older_version(judged),
        slicer_plate_id=plate.slicer_plate_id,
        name=plate.name,
        channels=channels,
        total_grams=total_grams,
        duration_s=duration_s,
        estimate_provenance=Provenance(estimate.source) if estimate else None,
        estimate_stale=judged is not None and judged.state is not EstimateState.CURRENT,
        grams_include_waste=estimate.grams_include_waste if estimate else None,
        readiness=readiness_of(judged, current),
        slice_id=current.id if current else None,
        printer_model=source.printer_model if source else None,
        nozzle_mm=source.nozzle_mm if source else None,
        conflicts=conflicts_from_json(estimate.conflicts) if estimate else (),
        state=judged.verdict if judged else None,
        shape_not_checked=judged is not None and judged.is_without_shape,
        estimate_origin=cast(EstimateOrigin, estimate.origin) if estimate else None,
        colour_change_waste=(
            "probably_missing" if judged and judged.entry.figures.misses_waste else None
        ),
        beside=tuple(
            summary_of(state, entry)
            for entry in state.sets.values()
            if judged is None or entry is not judged.entry
        ),
        project=project_of(state),
        slice_first=slice_first(state, files),
        project_questions=questions_of(plate.id, state),
        choices=choices_of(state),
        replaced_changes=values_out(state.replaced),
    )


def totals_of(plates: Sequence[PlateRequirement]) -> KnownTotals:
    """Figures that don't count are unknown. A sum of which nothing is known is None, not 0."""
    grams = [plate.total_grams if counts(plate) else None for plate in plates]
    seconds = [plate.duration_s if counts(plate) else None for plate in plates]
    known_grams = [value for value in grams if value is not None]
    known_seconds = [value for value in seconds if value is not None]

    return KnownTotals(
        known_grams=sum(known_grams, Decimal(0)) if known_grams else None,
        plates_without_grams=len(grams) - len(known_grams),
        known_duration_s=sum(known_seconds) if known_seconds else None,
        plates_without_duration=len(seconds) - len(known_seconds),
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
    is_counted = counts(plate)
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

    # Old or unconfirmed figures say nothing about grams or time.
    has_limit = query.max_grams is not None or query.max_duration_s is not None

    if has_limit and not is_counted:
        return None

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
