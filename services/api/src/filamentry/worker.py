"""The background worker: ``python -m filamentry.worker``."""

import hashlib
import logging
import signal
import threading
from pathlib import Path

from sqlalchemy import Connection, text
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.correlation import correlation
from filamentry.core.database import get_engine, get_session_factory
from filamentry.core.jobs import JobRegistry, Lane, LoopTask, run_next_job
from filamentry.core.logs import configure_logging
from filamentry.modules import build_job_registry

logger = logging.getLogger(__name__)

IDLE_WAIT_S = 1.0
HEARTBEAT_FILE = Path("/tmp/filamentry-worker-heartbeat")  # noqa: S108 - container-local health file


def _advisory_key(name: str) -> int:
    return int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], signed=True)


def _run_jobs(
    factory: sessionmaker[Session], registry: JobRegistry, lane: Lane, stopping: threading.Event
) -> None:
    while not stopping.is_set():
        try:
            HEARTBEAT_FILE.touch()
            found_work = run_next_job(factory, registry, lane)
        except Exception:
            logger.exception("The job queue is not reachable")
            found_work = False

        if not found_work:
            stopping.wait(IDLE_WAIT_S)


def _run_loop(factory: sessionmaker[Session], task: LoopTask, stopping: threading.Event) -> None:
    """Runs one loop task while holding its advisory lock, so a second worker stays idle."""
    while not stopping.is_set():
        try:
            with (
                get_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as connection
            ):
                key = {"key": _advisory_key(f"loop:{task.name}")}

                if connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), key):
                    try:
                        _repeat_while_locked(factory, task, stopping, connection)
                    finally:
                        connection.execute(text("SELECT pg_advisory_unlock(:key)"), key)
        except Exception:
            logger.exception("Loop %s lost the database", task.name)

        stopping.wait(max(task.interval_s, 5))


def _repeat_while_locked(
    factory: sessionmaker[Session],
    task: LoopTask,
    stopping: threading.Event,
    connection: Connection,
) -> None:
    while not stopping.is_set():
        # Raises when the connection, and with it the lock, is gone.
        connection.exec_driver_sql("SELECT 1")

        try:
            with correlation():
                task.run(factory)
        except Exception:
            logger.exception("Loop %s failed; it runs again", task.name)

        stopping.wait(task.interval_s)


def main() -> None:
    configure_logging()

    stopping = threading.Event()

    for signal_number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signal_number, lambda *_: stopping.set())

    factory = get_session_factory()
    registry = build_job_registry()
    threads = [
        threading.Thread(
            target=_run_jobs, args=(factory, registry, lane, stopping), name=f"jobs-{lane}"
        )
        for lane in Lane
        if registry.kinds(lane) or lane is Lane.DEFAULT
    ]
    threads += [
        threading.Thread(target=_run_loop, args=(factory, task, stopping), name=f"loop-{task.name}")
        for task in registry.loops
    ]

    logger.info(
        "Worker started: %d job kinds, %d loops", len(registry.handlers), len(registry.loops)
    )

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()
