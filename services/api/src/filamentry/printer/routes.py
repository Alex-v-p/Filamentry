"""HTTP routes of the printer module. Thin: validation and calls to the service."""

from fastapi import APIRouter

router = APIRouter(prefix="/printer", tags=["printer"])
