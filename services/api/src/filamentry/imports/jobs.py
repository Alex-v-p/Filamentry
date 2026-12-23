"""Background work of the imports module."""

from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.jobs import JobContext, JobRegistry, Lane, LoopTask
from filamentry.imports import pipeline, watched
from filamentry.imports.watched_preview import SCAN_JOB

SCAN_INTERVAL_S = 60
RECOVERY_INTERVAL_S = 60


def scan_job(context: JobContext, _: dict[str, Any]) -> None:
    watched.scan(context.session_factory)


def scan_loop(session_factory: sessionmaker[Session]) -> None:
    watched.scan(session_factory)


def register(registry: JobRegistry) -> None:
    registry.handler(pipeline.PARSE_JOB, pipeline.parse_job, Lane.PARSING)
    registry.handler(SCAN_JOB, scan_job, Lane.BACKGROUND)
    registry.loop(LoopTask("imports.watched_scan", SCAN_INTERVAL_S, scan_loop))
    registry.loop(LoopTask("imports.abandoned", RECOVERY_INTERVAL_S, pipeline.fail_abandoned))
