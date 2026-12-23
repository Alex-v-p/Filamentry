"""Health checks and facts about this installation."""

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from filamentry.core.database import SessionDep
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
