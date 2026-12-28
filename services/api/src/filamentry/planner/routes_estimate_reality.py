"""The S15 filament comparison reads the saved settings and current print results."""

from fastapi import APIRouter

from filamentry.core.database import SessionDep
from filamentry.planner.estimate_reality import EstimateRealityView, read_comparison

router = APIRouter(prefix="/planner", tags=["planner"])


@router.get("/estimate-reality")
def get_estimate_reality(session: SessionDep) -> EstimateRealityView:
    return read_comparison(session)
