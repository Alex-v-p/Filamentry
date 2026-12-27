"""Asking for a calculation, looking how it goes, and stopping it."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_calculate import CalculationRequest, CalculationView, NightsRequest


def start_calculation(session: Session, request: CalculationRequest) -> CalculationView:
    """Replaces a proposal that is being calculated. Nothing is reserved."""
    not_built()


def start_nights(session: Session, request: NightsRequest) -> CalculationView:
    """The three night plans at once. It leaves a proposal that is being calculated alone."""
    not_built()


def read_calculation(session: Session, calculation_id: UUID) -> CalculationView:
    not_built()


def cancel_calculation(session: Session, calculation_id: UUID) -> CalculationView:
    """One that is over stays as it ended."""
    not_built()


def look_longer(session: Session, calculation_id: UUID) -> CalculationView:
    """Starts the same calculation again, with five minutes."""
    not_built()
