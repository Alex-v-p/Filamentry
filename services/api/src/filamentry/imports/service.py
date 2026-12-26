"""Public functions of the imports module. Other modules call these, never the tables."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core import colours
from filamentry.imports import (
    estimate_state,
    history,
    manual,
    matching,
    pipeline,
    queries,
    removal,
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
colour_name = colours.colour_name

# Whether an estimate is current, old or not confirmed. Nobody else decides that.
estimate_states = estimate_state.estimate_states

# For deleting a model for good.
files_still_used = removal.files_still_used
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
    """What all plates of a model need together, with the number that is not known."""
    return queries.totals_of(plates_for_model(session, model_id))


def match_candidates(session: Session, hint: ExternalJobHint) -> list[MatchCandidate]:
    """Plausible plates for an externally started job, best first."""
    return matching.match_job(session, hint)


def find_plates(session: Session, query: PlateQuery) -> PlateSearchResult:
    return queries.search_plates(session, query)
