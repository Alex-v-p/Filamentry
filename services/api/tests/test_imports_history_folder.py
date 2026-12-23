"""What the history says about the watched folder."""

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER, ActivityOutcome, ActorType, UndoAvailability
from filamentry.core.database import unit_of_work
from filamentry.imports import watched_preview
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_imports_history_files import entries
from tests.test_imports_support import fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


def test_the_first_look_and_its_acceptance_are_one_entry_each(
    folder: Folder, session_factory: Factory
) -> None:
    folder.write("rail/rail.3mf", b"rail")
    folder.write("vase.stl", b"vase", shape="vase")
    folder.settle()

    with session_factory() as session:
        found = the_entry(session, "scan.completed")

    name = folder.root.name
    assert written_out(found.sentence) == f"Found 2 new files in **{name}**"
    assert written_out(found.detail) == "**rail.3mf** and **vase.stl**"
    assert (found.actor_type, found.outcome) == (ActorType.APP, ActivityOutcome.SEEN)

    folder.accept_all()
    folder.accept_all()

    with session_factory() as session:
        accepted = the_entry(session, "folder.accepted")
        models = entries(session, "model.added")
        # The accepted files were found before, so copying them finds nothing new.
        assert len(entries(session, "scan.completed")) == 1

    check_entry(accepted, reads="Added 2 models", under="**rail** and **vase**")
    assert accepted.undo.availability is UndoAvailability.POSSIBLE
    assert {written_out(model.detail) for model in models} == {
        "From **rail.3mf**.",
        "From **vase.stl**.",
    }
    assert {model.actor_type for model in models} == {ActorType.OWNER}


def test_a_later_file_is_found_and_added_by_the_app(
    folder: Folder, session_factory: Factory
) -> None:
    folder.write("a.3mf", b"a")
    folder.settle()
    folder.accept_all()
    folder.write("b.3mf", b"b", shape="b")
    folder.settle()
    folder.scan()

    with session_factory() as session:
        newest, _ = entries(session, "scan.completed")
        added = entries(session, "model.added")[0]

    assert written_out(newest.detail) == "**b.3mf**"
    assert (written_out(added.sentence), added.actor_type) == ("Added [b]", ActorType.APP)


def test_a_changed_file_is_no_new_file_and_a_moved_one_gets_a_new_place(
    folder: Folder, session_factory: Factory
) -> None:
    path = folder.write("a.3mf", b"a")
    folder.settle()
    folder.accept_all()

    folder.write("a.3mf", b"a, changed")
    folder.settle()
    (folder.root / "new").mkdir()
    path.rename(folder.root / "new" / "b.3mf")
    folder.settle()

    with session_factory() as session:
        moved = the_entry(session, "file.moved")
        assert len(entries(session, "scan.completed")) == 1

    assert written_out(moved.sentence) == "Set a new place for **b.3mf**"
    assert written_out(moved.detail) == "a.3mf to new/b.3mf"
    assert {item.kind for item in moved.items} == {"file", "model"}


def test_losing_and_reaching_the_folder_are_one_entry_each(
    folder: Folder, session_factory: Factory
) -> None:
    path = folder.write("a.3mf", b"a")
    folder.settle()
    folder.accept_all()
    path.unlink()

    for _ in range(3):
        folder.scan()

    folder.write("a.3mf", b"a")
    folder.settle()

    name = folder.root.name

    with session_factory() as session:
        lost = the_entry(session, "folder.unavailable")
        back = the_entry(session, "folder.available")

    check_entry(lost, reads=f"Couldn't reach the folder **{name}**", under="Its models stay.")
    check_entry(back, reads=f"Reached the folder **{name}** again")
    assert lost.outcome is ActivityOutcome.FAILED


def test_the_folder_is_confirmed_once_and_never_shown_with_its_path(
    folder: Folder, session_factory: Factory
) -> None:
    folder.scan()

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            watched_preview.trust_root(session, OWNER)

    with session_factory() as session:
        confirmed = the_entry(session, "folder.trusted")

    assert written_out(confirmed.sentence) == f"Changed the folder **{folder.root.name}**"
    assert str(folder.root) not in confirmed.summary
