"""HTTP routes of the alerts module. Thin: validation and calls to the service."""

from fastapi import APIRouter

router = APIRouter(prefix="/alerts", tags=["alerts"])
