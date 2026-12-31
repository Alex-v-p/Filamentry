"""A worker that stops during a scan still tells what was taken in (R2)."""

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.models import ActivityRecord
from filamentry.core.jobs import JobCancelled, JobReleased
from filamentry.imports import watched
from tests.test_imports_support import fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes"]

pytestmark = pytest.mark.postgres


def _files_told_as_found(session_factory: sessionmaker[Session]) -> list[int]:
    """Per entry about a scan, oldest first."""
    with session_factory() as session:
        entries = session.scalars(
            select(ActivityRecord)
            .where(ActivityRecord.action == "scan.completed")
            .order_by(ActivityRecord.id)
        )

        return [entry.facts["files"] for entry in entries]


@pytest.mark.parametrize("stop", [JobReleased, JobCancelled])
def test_files_taken_in_before_a_stop_are_told_once(
    folder: Folder, session_factory: sessionmaker[Session], stop: type[Exception]
) -> None:
    folder.write("first.3mf", b"first")
    folder.settle()
    folder.accept_all()
    told_before = _files_told_as_found(session_factory)

    for name in ("a", "b", "c"):
        folder.write(f"{name}.3mf", name.encode(), shape=name)

    folder.scan()
    files_started = 0

    def stop_at_the_third_file() -> None:
        nonlocal files_started
        files_started += 1

        # The accepted file is looked at too and comes in name order with the new ones.
        if files_started == 3:
            raise stop

    # The new files have stayed the same for long enough by now.
    folder.now += timedelta(minutes=1)

    with pytest.raises(stop):
        watched.scan(session_factory, folder.now, between_files=stop_at_the_third_file)

    assert _files_told_as_found(session_factory) == [*told_before, 2]

    folder.settle()

    assert _files_told_as_found(session_factory) == [*told_before, 2, 1]
