"""Reserved for the quick flow. Replace these refusals in this module."""

from fastapi import APIRouter

from filamentry.core.errors import not_built_yet

router = APIRouter(prefix="/planner/queue", tags=["planner"])


@router.get("/forecast")
def queue_forecast() -> None:
    not_built_yet()
