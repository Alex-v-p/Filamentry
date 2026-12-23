"""HTTP routes of the ai module. Thin: validation and calls to the service."""

from fastapi import APIRouter

router = APIRouter(prefix="/ai", tags=["ai"])
