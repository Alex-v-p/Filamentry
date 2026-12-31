"""Reading the figures of plates for other modules and for the routes."""

from collections.abc import Collection, Mapping, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone, utc_now
from filamentry.imports.contracts import (
    EstimateState,
    FiguresChoice,
    FigureSetView,
    FigureSummary,
    FigureVerdict,
    FilamentChoice,
    NotPlannable,
    PlanFigures,
    PlateChange,
    PlateProject,
    PrintChoice,
    ProjectQuestion,
    SliceFirst,
)
from filamentry.imports.estimate_state import (
    date_out,
    outcome_key,
    rows_by_id,
    state_out,
    verdict_out,
)
from filamentry.imports.figure_catch_up import present_states
from filamentry.imports.figure_events import as_filaments
from filamentry.imports.figure_facts import moment_at
from filamentry.imports.figure_plate_changes import plate_changed
from filamentry.imports.figures.events import RevisionInUse
from filamentry.imports.figures.facts import Origin
from filamentry.imports.figures.fold import apply
from filamentry.imports.figures.plate_state import PlateState, SetState
from filamentry.imports.models import Estimate, ImportRecord
from filamentry.imports.parsing.types import FileContainer
from filamentry.imports.values import conflicts_from_json, shown_figures
from filamentry.library import service as library


def figure_sets(session: Session, plate_ids: Sequence[UUID]) -> dict[UUID, list[FigureSetView]]:
    """All sets of each plate with their lines, state and place: in use first, then the newest."""
    states = present_states(session, plate_ids)
    rows = rows_by_id(session, [UUID(set_id) for state in states.values() for set_id in state.sets])

    return {
        plate_id: [
            _view(state, entry, rows[UUID(set_id)])
            for set_id, entry in sorted(
                state.sets.items(),
                key=lambda pair: (pair[1].place.value != "in_use", -pair[1].figures.number),
            )
            if UUID(set_id) in rows
        ]
        for plate_id, state in states.items()
    }


def _view(state: PlateState, entry: SetState, row: Estimate) -> FigureSetView:
    verdict = state.verdict(entry.figures.id)
    channels, total_grams, duration_s = shown_figures(row, with_left_out=True)

    return FigureSetView(
        summary=summary_of(state, entry),
        channels=channels,
        not_used=tuple(line.channel for line in entry.figures.lines if line.not_used),
        total_grams=total_grams,
        duration_s=duration_s,
        state_of_grams=state_out(verdict.state_of_grams),
        verdict=verdict_out(verdict),
        shape_not_checked=verdict.shape_not_checked,
        grams_include_waste=row.grams_include_waste,
        colour_change_waste="probably_missing" if entry.figures.misses_waste else None,
        conflicts=conflicts_from_json(row.conflicts),
        is_confirmed=bool(entry.figures.confirmations),
        asks_shape=state.asks_shape(entry.figures.id),
        more_file_ids=tuple(UUID(file) for file in entry.more_files),
        outcome_key=outcome_key(state, entry.figures.id),
    )


def summary_of(state: PlateState, entry: SetState) -> FigureSummary:
    figures = entry.figures
    waits = sorted(figures.given_to) if state.waits_for_revision(figures) else []

    return FigureSummary(
        estimate_id=UUID(figures.id),
        origin=figures.origin.value,
        place=entry.place.value,
        state=state_out(state.verdict(figures.id).state),
        model_file_id=UUID(figures.file) if figures.file and _is_file(figures.origin) else None,
        for_filaments=(
            None
            if figures.for_filaments is None
            else tuple(FilamentChoice(one.material, one.colour) for one in figures.for_filaments)
        ),
        waits_for_revision_id=UUID(waits[0]) if waits else None,
    )


def _is_file(origin: Origin) -> bool:
    return origin.is_slicer


# --- For a new plan -------------------------------------------------------------------------------


def figures_for_new_plan(
    session: Session,
    plate_ids: Sequence[UUID],
    *,
    filaments: Mapping[UUID, Sequence[FilamentChoice]] | None = None,
    waiting_for_new_slice: Collection[UUID] = (),
) -> dict[UUID, PlanFigures | NotPlannable]:
    """The only function that gives grams for a new reservation, and it gives only current ones.

    ``filaments``: another filament than the plate has, per plate. ``waiting_for_new_slice`` is the
    one exception (board K7): such a plate gives its old grams, marked as a placeholder.
    """
    states = present_states(session, plate_ids)
    chosen = {
        plate_id: _in_use_for(states[plate_id], (filaments or {}).get(plate_id))
        for plate_id in plate_ids
    }
    rows = rows_by_id(session, [UUID(one.figures.id) for one in chosen.values() if one])
    answers: dict[UUID, PlanFigures | NotPlannable] = {}

    for plate_id, entry in chosen.items():
        if entry is None:
            answers[plate_id] = NotPlannable(plate_id, None)
            continue

        state = state_out(states[plate_id].verdict(entry.figures.id).state)
        is_placeholder = plate_id in waiting_for_new_slice and state in (
            EstimateState.OLD,
            EstimateState.COULDNT_COMPARE,
        )

        if state is not EstimateState.CURRENT and not is_placeholder:
            answers[plate_id] = NotPlannable(plate_id, state)
            continue

        channels, total_grams, duration_s = shown_figures(rows[UUID(entry.figures.id)])
        answers[plate_id] = PlanFigures(
            plate_id=plate_id,
            estimate_id=UUID(entry.figures.id),
            channels=channels,
            total_grams=total_grams,
            duration_s=duration_s,
            colour_change_waste="probably_missing" if entry.figures.misses_waste else None,
            is_placeholder=is_placeholder,
        )

    return answers


def _in_use_for(state: PlateState, choice: Sequence[FilamentChoice] | None) -> SetState | None:
    filaments = as_filaments(choice)

    return state.in_use() if state.is_own_filament(filaments) else state.in_use(filaments)


# --- Another choice for one print -----------------------------------------------------------------


def compare_for(session: Session, plate_id: UUID, choice: PrintChoice) -> list[FigureVerdict]:
    """Every set of the plate against another revision, copies, filament, printer or nozzle."""
    state = present_states(session, [plate_id])[plate_id]
    refs = library.revision_refs(session, list(choice.revision_ids))
    now = moment_at(utc_now(), local_timezone())
    change = PlateChange(choice.filaments, choice.printer_model, choice.nozzle_mm, choice.copies)

    for revision_id, ref in refs.items():
        state = apply(state, RevisionInUse(str(ref.part_id), str(revision_id), now), 0)

    if change != PlateChange():
        state = apply(state, plate_changed(session, change), 0)

    return [
        FigureVerdict(UUID(set_id), verdict_out(verdict))
        for set_id, verdict in state.verdicts.items()
    ]


# --- The project ----------------------------------------------------------------------------------


def project_of(state: PlateState) -> PlateProject | None:
    here = state.project

    if here is None:
        return None

    return PlateProject(
        model_file_id=UUID(here.file.file),
        reason=here.reason.value,
        gone=here.file.gone.value if here.file.gone else None,
        saved_at=date_out(here.file.saved_at) if here.file.saved_at else None,
    )


def questions_of(plate_id: UUID, state: PlateState) -> tuple[ProjectQuestion, ...]:
    """The open ones, the oldest first. Only the first is shown."""
    now = state.combination_of_files
    here = state.project

    return tuple(
        ProjectQuestion(plate_id, UUID(one.new.file), UUID(here.file.file) if here else None)
        for one in state.questions
        if one.combination == now
    )


def choices_of(state: PlateState) -> tuple[FiguresChoice, ...]:
    return tuple(
        FiguresChoice(UUID(one.there), UUID(one.new), one.reason.value) for one in state.choices
    )


type FilesOfRevisions = Mapping[UUID, Sequence[tuple[UUID, str]]]


def files_of(session: Session, states: Collection[PlateState]) -> FilesOfRevisions:
    """Per revision the files that hold its shape, newest first, each with its kind."""
    by_revision = {
        UUID(revision): shapes.current.files
        for state in states
        for revision, shapes in state.revisions.items()
        if shapes.current
    }
    file_ids = {UUID(file) for files in by_revision.values() for file in files}
    rows = session.execute(
        select(ImportRecord.model_file_id, ImportRecord.found["container"].as_string()).where(
            ImportRecord.model_file_id.in_(file_ids), ImportRecord.found.is_not(None)
        )
    )
    kinds = {row[0]: row[1] for row in rows}

    return {
        revision_id: sorted(
            ((UUID(file), kinds.get(UUID(file)) or "") for file in files), reverse=True
        )
        for revision_id, files in by_revision.items()
    }


def slice_first(state: PlateState, files: FilesOfRevisions) -> SliceFirst:
    """Which file to slice: the project of the plate, else what is left with the shape."""
    here = state.project

    if here is not None and here.file.gone is None:
        return SliceFirst(UUID(here.file.file), "project")

    gone = UUID(here.file.file) if here is not None else None
    revisions = {one.revision for one in state.contents if one.revision}

    # The parts come from several files, so no single one can be named.
    if len(revisions) != 1:
        return SliceFirst(None, "none", gone)

    left = [one for one in files.get(UUID(next(iter(revisions))), ()) if one[0] != gone]
    projects = [file for file, kind in left if kind == FileContainer.PROJECT_3MF]
    meshes = [file for file, kind in left if kind == FileContainer.STL]

    if projects:
        saved_last = _saved_last(state, projects)

        return SliceFirst(saved_last, "newest_project", gone)

    return SliceFirst(meshes[0], "stl", gone) if meshes else SliceFirst(None, "none", gone)


def _saved_last(state: PlateState, projects: Sequence[UUID]) -> UUID:
    """The project file saved last; without dates the one that was added last."""
    saved_at = {
        UUID(one.file): (one.saved_at.day, one.saved_at.at.timestamp() if one.saved_at.at else 0.0)
        for one in state.versions
        if one.saved_at is not None
    }
    dated = [file for file in projects if file in saved_at]

    return max(dated, key=lambda file: saved_at[file]) if dated else projects[0]
