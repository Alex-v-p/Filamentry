"""HTTP routes of the activity module. Thin: validation and calls to the service."""

from fastapi import APIRouter

router = APIRouter(prefix="/activity", tags=["activity"])
