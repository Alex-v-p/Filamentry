"""Yes to "another disk" only ever confirms the disk that was asked about (D3, criterion 62)."""

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.imports import folder_reading, watched, watched_preview
from filamentry.imports.models import WatchedFolder
from filamentry.imports.watched_disk import FolderState
from tests.test_imports_history_files import entries
from tests.test_imports_support import fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


def the_known_disk_is_back(folder: Folder, session_factory: Factory) -> str:
    """The folder asks about another disk, and then the disk it knows is there again."""
    known = folder.write("known.3mf", b"known", shape="known")
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.settle()
    folder.accept_all()
    # Seen once, so the check of the returned disk has a file to copy.
    folder.write("new.3mf", b"new", shape="new")
    folder.scan()
    # The other disk doesn't have one of the known files.
    aside = known.with_suffix(".aside")
    known.rename(aside)
    folder.change_disk()
    folder.scan()
    aside.rename(known)
    identity = folder_reading.identity_of(folder.root)
    assert identity is not None

    with session_factory() as session, session.begin():
        row = session.get_one(WatchedFolder, 1)
        assert row.state == FolderState.OTHER_DISK
        row.root_identity = identity

    return identity


def say_yes(session_factory: Factory) -> None:
    with session_factory() as session, session.begin():
        watched_preview.trust_root(session, OWNER)


def stored_identity(session_factory: Factory) -> str | None:
    with session_factory() as session:
        return session.get_one(WatchedFolder, 1).root_identity


def test_yes_while_the_returned_disk_is_checked_confirms_nothing(
    folder: Folder, session_factory: Factory
) -> None:
    identity = the_known_disk_is_back(folder, session_factory)
    states: list[str] = []

    def press() -> None:
        say_yes(session_factory)

        with session_factory() as session:
            states.append(session.get_one(WatchedFolder, 1).state)

    folder.now += watched.STABLE_AFTER
    watched.scan(session_factory, folder.now, between_files=press)

    assert states and set(states) == {FolderState.CHECKING}
    assert stored_identity(session_factory) == identity

    with session_factory() as session:
        assert entries(session, "folder.trusted") == []
