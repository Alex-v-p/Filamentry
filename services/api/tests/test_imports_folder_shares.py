"""A subfolder on a file system of its own, such as a share (D3, criterion 64)."""

import shutil
from contextlib import AbstractContextManager
from pathlib import Path
from typing import BinaryIO

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.imports import folder_reading, watched_files
from filamentry.imports.models import ImportRecord
from filamentry.library import models as library_models
from tests.test_imports_folder_share_support import (
    FOLDER,
    Share,
    answer,
    known_paths,
    make_unreadable,
    one_question,
    share,
    waiting,
)
from tests.test_imports_support import LibraryNotes, fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, count, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes", "share"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


@pytest.mark.parametrize(
    ("left_behind", "state"),
    [(None, "empty"), ("readme.txt", "empty"), ("placeholder.3mf", "other_disk")],
)
def test_nothing_of_a_share_that_is_not_there_goes_missing(
    folder: Folder,
    share: Share,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    left_behind: str | None,
    state: str,
) -> None:
    share.unmount()

    if left_behind is not None:
        folder.write(f"shares/nas/{left_behind}", b"not mounted", shape="placeholder")

    for _ in range(3):
        assert folder.scan().available

    assert client.get(FOLDER).json()["missing_files"] == []
    assert library_notes.missing == {}
    assert waiting(client) == [("shares/nas", state)]
    assert {"shares/nas/deep/hook.3mf", "shares/nas/knob.3mf"} <= set(known_paths(session_factory))
    models = count(session_factory, library_models.Model)

    share.mount()
    folder.settle()

    status = client.get(FOLDER).json()
    # Nothing is asked about the returned share. The stand-in was never taken in.
    assert (status["missing_files"], status["subfolders"]) == ([], [])
    assert count(session_factory, library_models.Model) == models


def test_a_file_that_was_written_over_on_a_share_is_not_missing_while_that_is_away(
    folder: Folder, share: Share, client: TestClient, library_notes: LibraryNotes
) -> None:
    (share.path / "knob.3mf").write_bytes((share.path / "deep" / "hook.3mf").read_bytes())
    folder.settle()
    share.unmount()

    for _ in range(3):
        assert folder.scan().available

    assert client.get(FOLDER).json()["missing_files"] == []
    assert library_notes.missing == {}

    share.mount()
    folder.settle()

    assert client.get(FOLDER).json()["missing_files"] == ["shares/nas/knob.3mf"]


def test_an_empty_share_counts_as_not_there(
    folder: Folder, share: Share, library_notes: LibraryNotes
) -> None:
    """As for the whole folder: empty while files were known says nothing about them."""
    shutil.rmtree(share.path)
    share.path.mkdir()
    folder.settle()

    assert library_notes.missing == {}


def test_a_file_that_is_gone_from_a_share_that_is_there_is_missing(
    folder: Folder, share: Share, client: TestClient
) -> None:
    (share.path / "knob.3mf").unlink()
    folder.settle()

    assert client.get(FOLDER).json()["missing_files"] == ["shares/nas/knob.3mf"]
    assert waiting(client) == []


def test_an_emptied_plain_folder_is_not_taken_for_a_share(
    folder: Folder, client: TestClient
) -> None:
    folder.write("keep.3mf", b"keep", shape="keep")
    path = folder.write("plain/knob.3mf", b"knob", shape="knob")
    folder.settle()
    folder.accept_all()
    path.unlink()
    folder.settle()

    assert client.get(FOLDER).json()["missing_files"] == ["plain/knob.3mf"]


def test_the_last_model_file_of_a_share_is_followed_out_of_it(
    folder: Folder, share: Share, client: TestClient, session_factory: Factory
) -> None:
    """Other files are still on the share, so it is there."""
    folder.write("shares/nas/readme.txt", b"about these models")
    shutil.rmtree(share.path / "deep")
    folder.settle()
    (share.path / "knob.3mf").rename(folder.root / "knob.3mf")
    folder.settle()
    folder.scan()

    status = client.get(FOLDER).json()
    assert (status["missing_files"], status["subfolders"]) == (["shares/nas/deep/hook.3mf"], [])
    assert status["duplicate_files"] == []
    assert "knob.3mf" in known_paths(session_factory)
    assert "shares/nas/knob.3mf" not in known_paths(session_factory)


def test_a_replaced_share_waits_while_the_rest_is_checked_as_usual(
    folder: Folder,
    share: Share,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    share.mount_another()
    folder.write("shares/nas/foreign.3mf", b"foreign", shape="foreign")
    (folder.root / "keep.3mf").rename(folder.root / "renamed.3mf")
    folder.write("new.3mf", b"new", shape="new")
    imports = count(session_factory, ImportRecord)

    for _ in range(10):
        assert folder.scan().available

    assert waiting(client) == [("shares/nas", "other_disk")]
    assert client.get(FOLDER).json()["missing_files"] == []
    assert library_notes.missing == {}
    # Only the new file of the folder itself; none of the share.
    assert count(session_factory, ImportRecord) == imports + 1
    assert "shares/nas/foreign.3mf" not in known_paths(session_factory)
    assert "renamed.3mf" in known_paths(session_factory)


def test_yes_use_this_folder_lets_the_old_files_go_and_takes_the_new_ones(
    folder: Folder, share: Share, session_factory: Factory, client: TestClient
) -> None:
    share.mount_another()
    folder.write("shares/nas/foreign.3mf", b"foreign", shape="foreign")
    folder.scan()
    models = count(session_factory, library_models.Model)
    imports = count(session_factory, ImportRecord)

    assert answer(client, one_question(client), "use_folder").status_code == 200
    assert waiting(client) == []

    folder.scan()
    assert client.get(FOLDER).json()["missing_files"] == []
    folder.scan()

    assert client.get(FOLDER).json()["missing_files"] == [
        "shares/nas/deep/hook.3mf",
        "shares/nas/knob.3mf",
    ]
    assert count(session_factory, ImportRecord) == imports + 1
    assert count(session_factory, library_models.Model) >= models
    assert waiting(client) == []


@pytest.mark.parametrize("new_number", [False, True])
def test_a_share_that_comes_back_with_the_same_files_asks_nothing(
    folder: Folder, share: Share, client: TestClient, new_number: bool
) -> None:
    share.unmount()
    folder.scan()
    assert waiting(client) == [("shares/nas", "empty")]
    share.mount()

    if new_number:
        # A copy that keeps sizes and times, as a share that is mounted under another number.
        share.path.rename(share.away)
        shutil.copytree(share.away, share.path)

    folder.settle()

    status = client.get(FOLDER).json()
    assert (status["missing_files"], status["subfolders"]) == ([], [])


def test_a_share_with_another_number_and_a_file_gone_is_asked_about(
    folder: Folder, share: Share, client: TestClient
) -> None:
    share.path.rename(share.away)
    shutil.copytree(share.away, share.path)
    (share.path / "knob.3mf").unlink()
    folder.settle()

    assert waiting(client) == [("shares/nas", "other_disk")]
    assert client.get(FOLDER).json()["missing_files"] == []


def test_a_new_share_with_files_asks_nothing(
    folder: Folder,
    session_factory: Factory,
    client: TestClient,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.settle()
    folder.accept_all()
    imports = count(session_factory, ImportRecord)

    Share(folder, tmp_path_factory.mktemp("away"), monkeypatch)
    folder.write("shares/nas/knob.3mf", b"knob", shape="knob")
    folder.settle()

    assert waiting(client) == []
    assert count(session_factory, ImportRecord) == imports + 1


def test_a_share_that_was_removed_waits_for_yes_it_is_gone(
    folder: Folder,
    share: Share,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    models = count(session_factory, library_models.Model)
    shutil.rmtree(folder.root / "shares")

    for _ in range(10):
        folder.scan()

    assert waiting(client) == [("shares/nas", "gone")]
    assert library_notes.missing == {}

    assert answer(client, one_question(client), "gone").status_code == 200
    folder.scan()
    assert client.get(FOLDER).json()["missing_files"] == []
    folder.scan()

    assert len(client.get(FOLDER).json()["missing_files"]) == 2
    assert count(session_factory, library_models.Model) == models
    assert waiting(client) == []


@pytest.mark.parametrize("another_disk", [False, True])
def test_it_really_is_empty_lets_the_files_go_and_is_not_asked_again(
    folder: Folder, share: Share, client: TestClient, another_disk: bool
) -> None:
    if another_disk:
        share.mount_another()
    else:
        shutil.rmtree(share.path)
        share.path.mkdir()

    folder.scan()
    assert waiting(client) == [("shares/nas", "empty")]

    assert answer(client, one_question(client), "empty").status_code == 200

    for _ in range(4):
        folder.scan()
        assert waiting(client) == []

    assert len(client.get(FOLDER).json()["missing_files"]) == 2


def test_a_share_that_cannot_be_read_only_offers_to_try_again(
    folder: Folder, share: Share, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_unreadable(share, monkeypatch)
    folder.settle()

    [one] = client.get(FOLDER).json()["subfolders"]
    assert (one["state"], one["question_id"]) == ("unreachable", None)
    assert client.get(FOLDER).json()["missing_files"] == []


def test_nothing_in_a_waiting_share_is_read(
    folder: Folder, share: Share, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    share.mount_another()
    # The same size as a file that leaves its place, so a comparison would want to read it.
    folder.write("shares/nas/other.3mf", b"kept", shape="other")
    (folder.root / "keep.3mf").rename(folder.root / "moved.3mf")
    opened: list[str] = []
    open_inside = folder_reading.open_inside

    def note_open(root: Path, relative: str) -> AbstractContextManager[BinaryIO]:
        opened.append(relative)

        return open_inside(root, relative)

    monkeypatch.setattr(folder_reading, "open_inside", note_open)
    monkeypatch.setattr(watched_files, "open_inside", note_open)
    folder.settle()
    folder.scan()

    assert opened and not [path for path in opened if path.startswith("shares/")]


def test_only_the_question_about_the_whole_folder_shows(
    folder: Folder, share: Share, client: TestClient
) -> None:
    share.unmount()
    folder.scan()
    shutil.rmtree(folder.root)
    folder.scan()

    status = client.get(FOLDER).json()
    assert (status["state"], status["subfolders"]) == ("unavailable", [])


def test_a_folder_whose_files_are_all_on_a_missing_share_is_not_offline_itself(
    folder: Folder, share: Share, client: TestClient
) -> None:
    (folder.root / "keep.3mf").unlink()
    folder.settle()
    share.unmount()
    folder.scan()

    assert client.get(FOLDER).json()["state"] == "available"
    assert waiting(client) == [("shares/nas", "empty")]


def test_an_empty_folder_with_another_identity_is_offline_although_its_files_are_on_a_share(
    folder: Folder, share: Share, client: TestClient
) -> None:
    (folder.root / "keep.3mf").unlink()
    folder.settle()
    # What an unmounted disk leaves behind: an empty folder on another device.
    shutil.rmtree(folder.root / "shares")
    folder.change_disk()

    assert not folder.scan().available

    status = client.get(FOLDER).json()
    assert (status["state"], status["disk_question_id"]) == ("unavailable", None)
