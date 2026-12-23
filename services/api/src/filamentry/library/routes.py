"""HTTP routes of the library module. Thin: validation and calls to the service."""

from fastapi import APIRouter

router = APIRouter(prefix="/library", tags=["library"])
