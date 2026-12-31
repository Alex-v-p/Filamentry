"""A real worker process is stopped or killed while it reads a file: the file stays readable."""

import io
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

import filamentry
from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import (
    MAX_LOST_RUNS,
    Job,
    JobContext,
    JobRegistry,
    JobReleased,
    JobStatus,
    Lane,
    run_next_job,
)
from filamentry.core.outages import CommitUnansweredError
from filamentry.imports import intake, jobs, pipeline
from filamentry.imports.contracts import ImportStatus, ImportTarget, ImportTargetKind
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import ParseRefused
from filamentry.library import service as library
from tests import parsing_samples as samples

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]

LEASE_S = 2
PATIENCE_S = 20

# The real worker with only the parsing lane, a short lease and a reader that never gets done.
_WORKER = """
import sys
from datetime import timedelta
from pathlib import Path

from filamentry import heartbeat, worker
from filamentry.core import jobs as core_jobs
from filamentry.core.jobs import JobRegistry, Lane
from filamentry.imports import pipeline
from filamentry.imports.parsing import reader

folder = Path(sys.argv[1])
# Leaves its process ID in one step, so the file is never seen half-written.
slow_reader = (
    "import os, pathlib, sys, time; sys.stdin.read();"
    f"started = pathlib.Path({str(folder / 'starting')!r});"
    "started.write_text(str(os.getpid()));"
    f"started.rename({str(folder / 'reading')!r}); time.sleep(60)"
)


def parsing_only():
    registry = JobRegistry()
    registry.handler(pipeline.PARSE_JOB, pipeline.parse_job, Lane.PARSING)
    return registry


core_jobs.LEASE_DURATION = timedelta(seconds=float(sys.argv[2]))
heartbeat.FOLDER = folder / "beats"
reader._child_command = lambda: [sys.executable, "-c", slow_reader]
worker.build_job_registry = parsing_only
worker.main()
"""


def _wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + PATIENCE_S

    while not condition():
        assert time.monotonic() < deadline, "waited too long"
        time.sleep(0.05)


type StartWorker = Callable[[], subprocess.Popen[bytes]]


@pytest.fixture
def start_worker(tmp_path: Path) -> Iterator[StartWorker]:
    """Starts a worker process and returns once it is in the middle of reading."""
    started: list[subprocess.Popen[bytes]] = []
    reading = tmp_path / "reading"
    environment = os.environ | {"PYTHONPATH": str(Path(filamentry.__file__).parents[1])}

    def start() -> subprocess.Popen[bytes]:
        reading.unlink(missing_ok=True)
        process = subprocess.Popen(  # noqa: S603 - fixed command
            [sys.executable, "-c", _WORKER, str(tmp_path), str(LEASE_S)], env=environment
        )
        started.append(process)
        _wait_until(reading.exists)

        return process

    yield start

    for process in started:
        process.kill()
        process.wait()


@pytest.fixture
def record_id(session_factory: Factory, tmp_path: Path) -> UUID:
    """A good file that waits to be read."""
    source = samples.binary_stl(tmp_path / "part.stl")

    with unit_of_work(session_factory) as session:
        stored = library.store_file(session, io.BytesIO(source.read_bytes()))
        (record,) = intake.accept_files(
            session,
            OWNER,
            [intake.HandedFile("part.stl", stored)],
            ImportTarget(ImportTargetKind.NEW_MODEL),
        )

        return record.id


def _load(factory: Factory, record_id: UUID) -> Any:
    """As ``Any``: tests read columns that may be null in general."""
    with factory() as session:
        return session.get_one(ImportRecord, record_id)


def _job(factory: Factory) -> Job:
    with factory() as session:
        return session.scalars(select(Job)).one()


def _run_once(factory: Factory) -> bool:
    registry = JobRegistry()
    jobs.register(registry)

    return run_next_job(factory, registry, Lane.PARSING)


def _make_due(factory: Factory) -> None:
    """Skips the wait of a retry and of a lease."""
    with unit_of_work(factory) as session:
        session.execute(update(Job).values(run_after=utc_now()))
        session.execute(
            update(Job).where(Job.status == JobStatus.RUNNING).values(lease_until=utc_now())
        )


class _Killed(BaseException):
    """Ends a run the way a kill does: nothing is written down afterwards."""


def _kill(*_: Any, **__: Any) -> None:
    raise _Killed


def _be_killed(factory: Factory, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch, pytest.raises(_Killed):
        patch.setattr(reader, "read_file", _kill)
        _run_once(factory)

    _make_due(factory)


def _is_running(process_id: int) -> bool:
    try:
        os.kill(process_id, 0)
    except ProcessLookupError:
        return False

    return True


def test_two_stops_during_a_read_leave_a_good_file_readable(
    session_factory: Factory, record_id: UUID, start_worker: StartWorker, tmp_path: Path
) -> None:
    for _ in range(2):
        process = start_worker()
        reader_id = int((tmp_path / "reading").read_text())
        assert _is_running(reader_id)

        process.send_signal(signal.SIGTERM)

        # Compose kills it after 30 s.
        assert process.wait(PATIENCE_S) == 0
        assert not _is_running(reader_id)

        job = _job(session_factory)
        assert (job.status, job.attempts) == (JobStatus.QUEUED, 0)

    assert _run_once(session_factory) is True
    assert _load(session_factory, record_id).status == ImportStatus.DONE


@pytest.mark.parametrize("ending", [JobReleased(), ParseRefused("took_too_long", "Too slow.")])
def test_an_unfinished_read_leaves_the_preview_of_an_earlier_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ending: Exception
) -> None:
    """The same bytes handed in twice share one folder, and the first preview is in use."""
    source = samples.binary_stl(tmp_path / "part.stl")
    folder = tmp_path / "out"
    folder.mkdir()
    preview = folder / reader.PREVIEW_NAME
    preview.write_bytes(b"earlier preview")
    half_a_preview = (
        "import json, pathlib, sys, time; job = json.load(sys.stdin);"
        "pathlib.Path(job['output_dir'], 'preview.glb').write_bytes(b'half'); time.sleep(60)"
    )
    monkeypatch.setattr(reader, "_child_command", lambda: [sys.executable, "-c", half_a_preview])

    def end_once_it_writes() -> None:
        if len(list(folder.rglob(reader.PREVIEW_NAME))) > 1:
            raise ending

    with pytest.raises(type(ending)):
        reader.read_file(source, source.name, folder, while_waiting=end_once_it_writes)

    assert preview.read_bytes() == b"earlier preview"
    assert list(folder.iterdir()) == [preview]


def test_a_killed_worker_loses_its_job_soon_and_a_living_one_never(
    session_factory: Factory, record_id: UUID, start_worker: StartWorker
) -> None:
    process = start_worker()
    still_reading_until = time.monotonic() + LEASE_S * 1.5

    while time.monotonic() < still_reading_until:
        assert _run_once(session_factory) is False
        time.sleep(0.1)

    process.kill()
    process.wait()
    _wait_until(lambda: _run_once(session_factory))

    assert _load(session_factory, record_id).status == ImportStatus.DONE
    assert _job(session_factory).attempts == 1


def test_kills_use_up_no_attempt_of_a_good_file(
    session_factory: Factory, record_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    for _ in range(pipeline.MAX_ATTEMPTS + 1):
        _be_killed(session_factory, monkeypatch)

    _run_once(session_factory)

    assert _load(session_factory, record_id).status == ImportStatus.DONE


def test_a_read_that_never_survives_says_the_app_stopped_and_can_be_tried_again(
    session_factory: Factory, record_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    for _ in range(MAX_LOST_RUNS):
        _be_killed(session_factory, monkeypatch)

    assert _run_once(session_factory) is False
    pipeline.fail_abandoned(session_factory)
    record = _load(session_factory, record_id)

    assert (record.status, record.reason_code) == (ImportStatus.FAILED, pipeline.WORKER_STOPPED)

    with session_factory() as session:
        summaries = session.scalars(
            select(ActivityRecord.summary).where(ActivityRecord.action == "import.failed")
        ).all()

    assert len(summaries) == 1
    assert pipeline.UNREADABLE not in summaries[0]

    with unit_of_work(session_factory) as session:
        intake.retry(session, OWNER, session.get_one(ImportRecord, record_id))

    _run_once(session_factory)

    assert _load(session_factory, record_id).status == ImportStatus.DONE


def test_a_file_that_always_crashes_the_reader_is_given_up(
    session_factory: Factory, record_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    _be_killed(session_factory, monkeypatch)
    crash = [sys.executable, "-c", "import os; os.abort()"]
    monkeypatch.setattr(reader, "_child_command", lambda: crash)

    for _ in range(pipeline.MAX_ATTEMPTS):
        _run_once(session_factory)
        _make_due(session_factory)

    record = _load(session_factory, record_id)

    assert (record.status, record.reason_code) == (ImportStatus.FAILED, "reader_crashed")


def test_a_database_outage_after_the_read_is_not_held_against_the_file(
    session_factory: Factory, record_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    def database_is_away(_: JobContext) -> None:
        raise CommitUnansweredError

    with monkeypatch.context() as patch:
        patch.setattr(JobContext, "checkpoint", database_is_away)

        for _ in range(pipeline.MAX_ATTEMPTS):
            _run_once(session_factory)
            _make_due(session_factory)

    _run_once(session_factory)

    assert _load(session_factory, record_id).status == ImportStatus.DONE
