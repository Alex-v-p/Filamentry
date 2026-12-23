"""HTTP routes of the imports module. Thin: validation and calls to the service."""

from fastapi import APIRouter

router = APIRouter(prefix="/imports", tags=["imports"])
