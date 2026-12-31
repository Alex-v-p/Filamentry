"""The background worker: ``python -m filamentry.worker``."""

import hashlib
import logging
import os
import signal
import threading
from datetime import UTC, datetime

from sqlalchemy import Connection, text
from sqlalchemy.orm import Session, sessionmaker

from filamentry import heartbeat
from filamentry.ai import frames
from filamentry.core.correlation import correlation
from filamentry.core.database import get_lock_engine, get_session_factory
from filamentry.core.jobs import JobRegistry, Lane, LoopTask, run_next_job
from filamentry.core.logs import configure_logging
from filamentry.modules import build_job_registry
from filamentry.storage import service as storage
from filamentry.storage.contracts import SignOfLife

logger = logging.getLogger(__name__)

IDLE_WAIT_S = 1.0
# How long a job may go without any progress. A longer job reports progress (``JobContext``), so it
# may take hours.
LANE_MAX_SILENCE_S = 1800
WATCH_INTERVAL_S = 15


def _advisory_key(name: str) -> int:
    return int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], signed=True)


def _run_jobs(
    factory: sessionmaker[Session], registry: JobRegistry, lane: Lane, stopping: threading.Event
) -> None:
    part = f"jobs-{lane}"

    def show_life() -> None:
        heartbeat.beat(part, LANE_MAX_SILENCE_S)

    while not stopping.is_set():
        try:
            found_work = run_next_job(
                factory, registry, lane, is_stopping=stopping.is_set, on_progress=show_life
            )
        except Exception:
            logger.exception("The job queue is not reachable")
            found_work = False

        # Also after a failure: a beat means "still turning", only a hang stays silent.
        show_life()

        if not found_work:
            stopping.wait(IDLE_WAIT_S)


def _max_silence_s(task: LoopTask) -> float:
    return task.interval_s * 2 + task.max_run_s


def _run_loop(factory: sessionmaker[Session], task: LoopTask, stopping: threading.Event) -> None:
    """Runs one loop task while holding its advisory lock, so a second worker stays idle."""
    while not stopping.is_set():
        try:
            with (
                get_lock_engine()
                .connect()
                .execution_options(isolation_level="AUTOCOMMIT") as connection
            ):
                key = {"key": _advisory_key(f"loop:{task.name}")}

                if connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), key):
                    try:
                        _repeat_while_locked(factory, task, stopping, connection)
                    finally:
                        connection.execute(text("SELECT pg_advisory_unlock(:key)"), key)
        except Exception:
            logger.exception("Loop %s lost the database", task.name)

        heartbeat.beat(f"loop-{task.name}", _max_silence_s(task))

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

        # Also after a failure, for example while the printer is switched off.
        heartbeat.beat(f"loop-{task.name}", _max_silence_s(task))

        stopping.wait(task.interval_s)


def _watch(stopping: threading.Event) -> None:
    """Ends the process when a part hangs; the container then starts a fresh worker."""
    while not stopping.wait(WATCH_INTERVAL_S):
        if silent := heartbeat.silent_parts():
            logger.critical("No sign of life from %s: restarting", ", ".join(silent))
            # A hung thread cannot be stopped from here, and joining it would hang as well.
            os._exit(1)


def _report_life(factory: sessionmaker[Session], stopping: threading.Event) -> None:
    """Tells the storage page which parts work. The app can't see the files of this container.

    A thread of its own: ``_watch`` must go on when the database hangs.
    """
    while not stopping.is_set():
        try:
            signs = [
                SignOfLife(name, datetime.fromtimestamp(last_sign, UTC), max_silence_s)
                for name, last_sign, max_silence_s in heartbeat.signs_of_life()
            ]
            storage.report_parts(factory, signs)
        except Exception as error:
            # One line: while the database is away this fails every round.
            logger.warning("The signs of life were not stored (%s)", type(error).__name__)

        stopping.wait(WATCH_INTERVAL_S)


def main() -> None:
    configure_logging()

    stopping = threading.Event()

    for signal_number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signal_number, lambda *_: stopping.set())

    heartbeat.reset()
    frames.move_out_of_cache()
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

    # A first beat for each part, so one that never completes a round is noticed as well.
    for thread in threads:
        heartbeat.beat(thread.name, LANE_MAX_SILENCE_S)
        thread.start()

    # Not waited for at a stop, because it may hang on the database.
    threading.Thread(
        target=_report_life, args=(factory, stopping), name="report-life", daemon=True
    ).start()
    _watch(stopping)

    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()
