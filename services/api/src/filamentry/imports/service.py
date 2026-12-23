"""Public functions of the imports module. Other modules call these, never the tables."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports.contracts import (
    ExternalJobHint,
    MatchCandidate,
    PlateQuery,
    PlateRequirement,
    PlateSearchResult,
)


def plate_requirements(session: Session, plate_ids: Sequence[UUID]) -> dict[UUID, PlateRequirement]:
    """The current requirements per plate; unknown IDs are left out."""
    raise NotImplementedError("B4")


def plates_for_revision(session: Session, revision_id: UUID) -> list[PlateRequirement]:
    """Every plate that prints this revision, alone or together with other parts."""
    raise NotImplementedError("B4")


def plates_for_model(session: Session, model_id: UUID) -> list[PlateRequirement]:
    """The model's current plates in slicer order."""
    raise NotImplementedError("B4")


def match_candidates(session: Session, hint: ExternalJobHint) -> list[MatchCandidate]:
    """Plausible plates for an externally started job, best first."""
    raise NotImplementedError("B4")


def find_plates(session: Session, query: PlateQuery) -> PlateSearchResult:
    raise NotImplementedError("B4")
