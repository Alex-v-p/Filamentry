"""HTTP routes of the spools module. Thin: validation and calls to the service."""

from fastapi import APIRouter

router = APIRouter(prefix="/spools", tags=["spools"])
