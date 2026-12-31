"""Background work of the imports module."""

from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.jobs import JobContext, JobRegistry, Lane, LoopTask
from filamentry.core.settings import get_settings
from filamentry.imports import checker, discarding, figure_units, full_preview, pipeline, watched
from filamentry.imports.figure_unit_queue import UNIT_JOB
from filamentry.imports.folders import jobs as folder_jobs
from filamentry.imports.parsing import reader
from filamentry.imports.watched_preview import SCAN_JOB

SCAN_INTERVAL_S = 60
# A scan copies every new file, which takes a while for a large folder.
SCAN_MAX_RUN_S = 3600
RECOVERY_INTERVAL_S = 60
CLEAN_UP_INTERVAL_S = 20


def scan_job(context: JobContext, _: dict[str, Any]) -> None:
    watched.scan(context.session_factory, between_files=context.checkpoint)


def scan_loop(session_factory: sessionmaker[Session]) -> None:
    watched.scan(session_factory)


def cleanup_loop(_: sessionmaker[Session]) -> None:
    reader.remove_abandoned_folders(get_settings().derived_dir / "imports")


def register(registry: JobRegistry) -> None:
    folder_jobs.register(registry)
    registry.handler(pipeline.PARSE_JOB, pipeline.parse_job, Lane.PARSING)
    registry.handler(pipeline.PICTURES_JOB, pipeline.pictures_job, Lane.PARSING)
    registry.handler(full_preview.FULL_PREVIEW_JOB, full_preview.full_preview_job, Lane.PARSING)
    registry.handler(UNIT_JOB, figure_units.read_in_unit_job, Lane.PARSING)
    registry.handler(SCAN_JOB, scan_job, Lane.BACKGROUND)
    registry.loop(
        LoopTask("imports.watched_scan", SCAN_INTERVAL_S, scan_loop, max_run_s=SCAN_MAX_RUN_S)
    )
    registry.loop(LoopTask("imports.checker", checker.SIGN_INTERVAL_S, checker.sign_loop))
    registry.loop(LoopTask("imports.clean_up", CLEAN_UP_INTERVAL_S, discarding.clean_up))
    registry.loop(LoopTask("imports.abandoned", RECOVERY_INTERVAL_S, pipeline.fail_abandoned))
    registry.loop(LoopTask("imports.abandoned_folders", RECOVERY_INTERVAL_S, cleanup_loop))
