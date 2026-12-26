"""Health checks, facts about this installation and the look-up of a save without an answer."""

from typing import Annotated

from fastapi import APIRouter, Path
from pydantic import BaseModel
from sqlalchemy import text

from filamentry.core.database import SessionDep
from filamentry.core.idempotency import KEY_LIMITS, SaveOutcome, look_up_save
from filamentry.core.settings import get_settings

health_router = APIRouter(tags=["health"])
router = APIRouter(prefix="/system", tags=["system"])


class Health(BaseModel):
    status: str


class SystemInfo(BaseModel):
    demo: bool
    timezone: str


@health_router.get("/health/live")
def live() -> Health:
    return Health(status="ok")


@health_router.get("/health/ready")
def ready(session: SessionDep) -> Health:
    session.execute(text("SELECT 1"))

    return Health(status="ok")


@router.get("/info")
def info() -> SystemInfo:
    settings = get_settings()

    return SystemInfo(demo=settings.demo, timezone=settings.timezone)


@router.post("/saves/{key}/outcome")
def look_up_save_outcome(
    session: SessionDep, key: Annotated[str, Path(**KEY_LIMITS)]
) -> SaveOutcome:
    """For a page whose save got no answer. A POST, because it closes a key that saved nothing."""
    return look_up_save(session, key)
