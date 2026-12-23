"""HTTP routes of the auth module. Thin: validation and calls to the service."""

from fastapi import APIRouter

router = APIRouter(prefix="/auth", tags=["auth"])
