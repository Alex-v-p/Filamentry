"""What the clean-up leaves alone after a restore: the replaced data still needs it (B13)."""

import io
import os
import time
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from filamentry.ai.retention import remove_old_frames
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job, JobStatus, enqueue
from filamentry.core.settings import get_settings
from filamentry.library.originals import REMOVE_JOB
from filamentry.storage import restores, server_steps
from tests.test_storage_server_steps import NAME, archive_of
from tests.test_storage_support import Factory

HOUR_S = 3600


def _picture(name: str, *, age_s: float) -> Path:
    """An alert picture that the database in use doesn't name."""
    path = get_settings().pictures_dir / "ai/evidence" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"picture")
    written_at = time.time() - age_s
    os.utime(path, (written_at, written_at))

    return path


@pytest.mark.postgres
def test_the_clean_up_leaves_restored_pictures_alone(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = archive_of({"files/pictures/ai/evidence/restored.jpg": b"picture"})
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(archive))
    assert server_steps.main(["put-back-files"]) == 0

    remove_old_frames(session_factory)

    assert (get_settings().pictures_dir / "ai/evidence/restored.jpg").read_bytes() == b"picture"


@pytest.mark.postgres
def test_pictures_of_the_replaced_data_stay_until_the_next_good_backup(
    session_factory: Factory,
) -> None:
    of_replaced_data = _picture("before.jpg", age_s=HOUR_S)
    assert server_steps.main(["keep-pictures"]) == 0

    remove_old_frames(session_factory)
    assert of_replaced_data.exists()

    server_steps.main(["backup-failed", NAME, "no_room"])
    remove_old_frames(session_factory)
    assert of_replaced_data.exists()

    server_steps.main(["backup-finished", "2026-01-16-0300", "5"])
    remove_old_frames(session_factory)
    assert not of_replaced_data.exists()


@pytest.mark.postgres
def test_pictures_made_after_a_restore_are_cleaned_up_as_always(session_factory: Factory) -> None:
    server_steps.main(["keep-pictures"])
    [mark] = [path for path in get_settings().pictures_dir.iterdir() if path.is_file()]
    os.utime(mark, (time.time() - 2 * HOUR_S,) * 2)
    unused = _picture("after.jpg", age_s=HOUR_S)

    remove_old_frames(session_factory)

    assert not unused.exists()


@pytest.mark.postgres
def test_a_restored_database_removes_no_originals_that_were_waiting(
    session_factory: Factory,
) -> None:
    with unit_of_work(session_factory) as session:
        enqueue(session, REMOVE_JOB, {"sha256": "a" * 64, "derived": []})
        # Its worker was busy with it when the backup was made.
        running = session.get_one(
            Job, enqueue(session, REMOVE_JOB, {"sha256": "b" * 64, "derived": []})
        )
        running.status = JobStatus.RUNNING
        enqueue(session, "imports.other", {})

    with unit_of_work(session_factory) as session:
        restores.note_restored(session, NAME, utc_now() - timedelta(hours=1))

    with session_factory() as session:
        jobs = session.scalars(select(Job).order_by(Job.payload["sha256"].astext))
        found = [(job.kind, job.status, job.cancel_requested) for job in jobs]

    assert found == [
        (REMOVE_JOB, JobStatus.CANCELLED, True),
        # The queue ends this one itself, without running it again.
        (REMOVE_JOB, JobStatus.RUNNING, True),
        ("imports.other", JobStatus.QUEUED, False),
    ]
