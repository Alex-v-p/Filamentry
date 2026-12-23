"""HTTP routes of the planner module. Thin: validation and calls to the service."""

from fastapi import APIRouter

router = APIRouter(prefix="/planner", tags=["planner"])
