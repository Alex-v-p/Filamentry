"""What the history says about the watched folder."""

from contextlib import AbstractContextManager
from pathlib import Path
from typing import BinaryIO

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER, ActivityOutcome, ActorType, UndoAvailability
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError
from filamentry.imports import views, watched, watched_acceptance, watched_files, watched_preview
from filamentry.imports.folder_reading import open_inside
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
    folder.write("copy.stl", b"vase", shape="vase")
    folder.write("rail.3mf", b"rail")
    folder.write("vase.stl", b"vase", shape="vase")
    folder.settle()

    with session_factory() as session:
        found = the_entry(session, "scan.completed")

    name = folder.root.name
    assert written_out(found.sentence) == f"Found 3 new files in **{name}**"
    assert written_out(found.detail) == "**copy.stl**, **rail.3mf** and **vase.stl**"
    assert (found.actor_type, found.outcome) == (ActorType.APP, ActivityOutcome.SEEN)

    folder.accept_all()
    folder.accept_all()
    folder.scan()

    with session_factory() as session:
        accepted = the_entry(session, "folder.accepted")
        # The one entry says it all, also which file each model was made from.
        assert entries(session, "model.added", "file.attached") == []
        # The accepted files were found before, so copying them finds nothing new.
        assert len(entries(session, "scan.completed")) == 1

    # The third file holds the same as the first one, so it made no model.
    model_ids = {item.id for item in accepted.items if item.kind == "model"}
    files: dict[str | None, str] = {"copy": "copy.stl", "rail": "rail.3mf"}
    assert len(model_ids) == 2
    check_entry(
        accepted,
        reads="Added 2 models",
        under="[copy] and [rail]",
        linked={*model_ids, watched_acceptance.WATCHED_FOLDER_ID},
        # As if each of them was added alone, with the file it was made from.
        own={
            item.id: ("You added it", f"From **{files[item.name]}**. 1 part, no estimate yet.")
            for item in accepted.items
            if item.kind == "model"
        },
    )
    assert accepted.actor_type is ActorType.OWNER
    assert accepted.undo.availability is UndoAvailability.POSSIBLE


def test_one_accepted_model_has_only_the_entry_of_its_own(
    folder: Folder, session_factory: Factory
) -> None:
    folder.write("rail.3mf", b"rail")
    folder.write("rail.stl", b"rail, as a mesh")
    folder.settle()
    folder.accept_all()

    with session_factory() as session:
        added = the_entry(session, "model.added")
        assert entries(session, "folder.accepted") == []
        second_file = the_entry(session, "file.attached")

    assert (written_out(added.sentence), added.actor_type) == ("Added [rail]", ActorType.OWNER)
    assert written_out(added.detail) == "From **rail.3mf**. 1 part, no estimate yet."
    # The model was made from the first one only.
    assert written_out(second_file.sentence) == "Added **rail.stl** to [rail]"


def test_the_entry_waits_for_a_file_that_is_still_being_written(
    folder: Folder, session_factory: Factory
) -> None:
    for name in ("a", "b", "c"):
        folder.write(f"{name}.3mf", name.encode(), shape=name)

    folder.settle()

    with unit_of_work(session_factory) as session:
        watched_preview.accept_preview(session)

    folder.write("c.3mf", b"c, longer", shape="c")
    folder.scan()

    with session_factory() as session:
        assert entries(session, "model.added", "folder.accepted") == []

    folder.scan()

    with session_factory() as session:
        accepted = the_entry(session, "folder.accepted")

    assert written_out(accepted.detail) == "[a], [b] and [c]"


def test_a_file_that_cannot_be_read_does_not_hold_up_the_others(
    folder: Folder, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("a", "b", "c", "d"):
        folder.write(f"{name}.3mf", name.encode(), shape=name)

    folder.settle()

    def refuse_two(root: Path, path: str) -> AbstractContextManager[BinaryIO]:
        if path in ("c.3mf", "d.3mf"):
            raise PermissionError(path)

        return open_inside(root, path)

    monkeypatch.setattr(watched_files, "open_inside", refuse_two)
    folder.accept_all()

    with session_factory() as session:
        assert written_out(the_entry(session, "folder.accepted").detail) == "[a] and [b]"

    monkeypatch.setattr(watched_files, "open_inside", open_inside)
    folder.scan()

    with session_factory() as session:
        assert len(entries(session, "folder.accepted")) == 1
        added = entries(session, "model.added")

    # Read later, so each has an entry of its own.
    assert {written_out(entry.sentence) for entry in added} == {"Added [c]", "Added [d]"}


def test_a_duplicate_that_is_saved_again_is_no_added_model(
    folder: Folder, session_factory: Factory
) -> None:
    folder.write("old.3mf", b"old", shape="old")
    folder.settle()
    folder.accept_all()
    folder.write("copy.3mf", b"old", shape="old")
    folder.write("a.3mf", b"a", shape="a")
    folder.write("b.3mf", b"b", shape="b")
    folder.write("c.3mf", b"c", shape="c")

    # As if they came with the first look: the owner accepts these four in one step.
    with unit_of_work(session_factory) as session:
        watched.lock_folder(session).preview_accepted_at = None

    folder.settle()

    with unit_of_work(session_factory) as session:
        watched_preview.accept_preview(session)

    # One file is still being written while the copy is saved again, with other content.
    folder.write("c.3mf", b"c, longer", shape="c")
    folder.scan()
    folder.write("copy.3mf", b"old, changed", shape="old")
    folder.scan()
    folder.write("c.3mf", b"c, longer still", shape="c")
    folder.settle()
    folder.scan()

    with session_factory() as session:
        accepted = the_entry(session, "folder.accepted")

    assert written_out(accepted.sentence) == "Added 3 models"
    assert written_out(accepted.detail) == "[a], [b] and [c]"


def test_a_proposed_file_that_is_saved_again_is_found_once(
    folder: Folder, session_factory: Factory
) -> None:
    folder.write("a.3mf", b"a")
    folder.settle()
    folder.write("a.3mf", b"a, saved again")
    folder.settle()

    with session_factory() as session:
        the_entry(session, "scan.completed")
        assert len(watched_preview.proposed_groups(session)) == 1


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

    assert written_out(moved.sentence) == "Found **b.3mf** in a new place"
    assert written_out(moved.detail) == "a.3mf to new/b.3mf"
    assert {item.kind for item in moved.items} == {"file", "model"}


def test_a_missing_file_that_returns_under_another_name_is_one_entry(
    folder: Folder, session_factory: Factory
) -> None:
    path = folder.write("a.3mf", b"a")
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.settle()
    folder.accept_all()

    path.unlink()
    folder.settle()
    folder.write("b.3mf", b"a")
    folder.settle()

    with session_factory() as session:
        the_entry(session, "file.missing")
        [moved] = entries(session, "file.returned", "file.moved")

    assert written_out(moved.sentence) == "Found **b.3mf** in a new place"
    assert written_out(moved.detail) == "a.3mf to b.3mf"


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
    folder.change_disk()
    folder.scan()

    with session_factory() as session:
        question_id = views.watched_status(session).disk_question_id

    assert question_id is not None

    with unit_of_work(session_factory) as session:
        watched_preview.answer_disk_question(session, OWNER, question_id)

    with pytest.raises(ConflictError), unit_of_work(session_factory) as session:
        watched_preview.answer_disk_question(session, OWNER, question_id)

    with session_factory() as session:
        confirmed = the_entry(session, "folder.trusted")

    name = folder.root.name
    assert written_out(confirmed.sentence) == f"Confirmed the folder **{name}** on another disk"
    assert written_out(confirmed.detail) == "Files that were copied stay."
    assert str(folder.root) not in confirmed.summary
