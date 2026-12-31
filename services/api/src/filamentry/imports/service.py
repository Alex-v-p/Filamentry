"""Public functions of the imports module. Other modules call these, never the tables."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core import colours
from filamentry.imports import (
    adding,
    as_printed,
    estimate_state,
    figure_answers,
    figure_files,
    figure_last_print,
    figure_moves,
    figure_plate_changes,
    figure_views,
    file_to_print,
    full_preview,
    history,
    locks,
    manual,
    matching,
    open_files,
    pipeline,
    placed_shapes,
    plate_contents,
    queries,
    removal,
    review_page,
    revision_plates,
    shapes,
    undo_values,
)
from filamentry.imports import model_facts as facts_of_models
from filamentry.imports.contracts import (
    ExternalJobHint,
    KnownTotals,
    MatchCandidate,
    PlateQuery,
    PlateRequirement,
    PlateSearchResult,
)
from filamentry.imports.folders import service as folders
from filamentry.imports.models import Plate, PlateContentRow

# Plates entered by hand, with their estimates; the demo seed uses this with a source key.
create_plate = manual.create_plate
set_plate_contents = manual.set_plate_contents
set_manual_estimate = manual.set_manual_estimate
accept_estimate = manual.accept_estimate

# For loading demo data: everything in this block, also in the library, is marked as a sample.
recorded_as_demo = history.recorded_as_demo
queue_pictures = pipeline.queue_pictures

# For ``ends_undo`` of an entry that plans or prints this plate for the first time.
plate_unused = undo_values.plate_unused

# For lists of many models: plates with their estimates, and what the tiles say about files.
model_facts = facts_of_models.model_facts
models_of_plates = facts_of_models.models_of_plates
watched_progress = facts_of_models.watched_progress
offline_folders = folders.offline_folders
colour_name = colours.colour_name

# Whether figures count: "When figures count as current" in D3. Nobody else decides that.
# ``estimate_states`` reads the state of many plates at once; ``counts`` is for one that was read.
# ``states_of_known_grams`` is for the filament of a print that has started: the time plays no part.
estimate_states = estimate_state.estimate_states
states_of_known_grams = estimate_state.states_of_known_grams
counts = estimate_state.counts

# All sets of figures of a plate, and how they compare with another choice for one print.
figure_sets = figure_views.figure_sets
compare_for = figure_views.compare_for

# The plates of one revision with their figures, and the file to open for a print of them.
plates_of_revision = revision_plates.revision_plates
files_to_print = file_to_print.files_to_print

# The only function that gives grams for a new reservation.
figures_for_new_plan = figure_views.figures_for_new_plan

# What the owner says about figures, the project and the plate, and taking that back.
confirm_figures = figure_answers.confirm_figures
choose_figures = manual.accept_estimate
answer_project = figure_answers.answer_project
answer_shape = figure_answers.answer_shape
change_plate = figure_plate_changes.change_plate
undo_event = figure_answers.undo_event

# What happens to the files of a plate, for the module that moves or deletes them.
file_moved = figure_moves.file_moved
file_deleted = figure_moves.file_deleted
file_replaced = figure_moves.file_replaced
read_again = figure_files.read_again
shape_given = figure_files.shape_given
unit_changed = figure_files.unit_changed

# The last good print of a plate, as figures that count while nothing else does.
record_last_print = figure_last_print.record_last_print
forget_last_print = figure_last_print.forget_last_print
is_as_printed = as_printed.is_as_printed

# The shape of a revision, for merging parts and for the 3D view.
shapes_of = shapes.shapes_of
shape_file = shapes.shape_file

# Editing parts: which ones have the same shape, and what their plates hold (D10).
shape_keys = placed_shapes.shape_keys
PartCopies = plate_contents.PartCopies
say_contents = plate_contents.say_contents
refuse_shared_objects = plate_contents.refuse_shared_objects
give_own_revisions = plate_contents.give_own_revisions

# Which version of the 3D view answers a request, and since when a missing one is waited for.
kind_to_serve = full_preview.kind_to_serve
telling_since = full_preview.telling_since

# Files of open imports: in no model yet, and with pictures on a page.
awaits_pictures = open_files.awaits_pictures


def folders_of_open_imports(session: Session) -> frozenset[str]:
    """Below the derived folder. They are never cleared."""
    return open_files.folders_of(open_files.stored_files(session))


names_to_draw = open_files.names_to_draw

# For deleting a model for good.
files_still_used = removal.files_still_used
lock_files_of_model = locks.lock_files_of_model

# "Undo" right after a file was added, in this order; ``catalogue`` looks at plans and prints in
# between.
lock_to_take_back = adding.lock_to_take_back
take_back = adding.take_back
import_detail = review_page.detail
remove_model = removal.remove_model


def plate_requirements(session: Session, plate_ids: Sequence[UUID]) -> dict[UUID, PlateRequirement]:
    """The current requirements per plate; unknown IDs are left out."""
    # A planned run may point at a plate that was archived since, so those are included.
    found = queries.load_requirements(session, Plate.id.in_(plate_ids), include_archived=True)

    return {plate.plate_id: plate for plate in found}


def plates_for_revision(session: Session, revision_id: UUID) -> list[PlateRequirement]:
    """Every plate that prints this revision, alone or together with other parts."""
    printing_it = select(PlateContentRow.plate_id).where(PlateContentRow.revision_id == revision_id)

    return queries.load_requirements(session, Plate.id.in_(printing_it))


def plates_for_model(session: Session, model_id: UUID) -> list[PlateRequirement]:
    """The model's current plates in slicer order."""
    return queries.load_requirements(session, Plate.model_id == model_id)


def totals_for_model(session: Session, model_id: UUID) -> KnownTotals:
    """What all plates of a model need together. Figures that don't count are unknown."""
    return queries.totals_of(plates_for_model(session, model_id))


def match_candidates(session: Session, hint: ExternalJobHint) -> list[MatchCandidate]:
    """Plausible plates for an externally started job, best first."""
    return matching.match_job(session, hint)


def find_plates(session: Session, query: PlateQuery) -> PlateSearchResult:
    return queries.search_plates(session, query)
