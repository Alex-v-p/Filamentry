"""A subfolder on a file system of its own, such as a share, that isn't there (D3, "Offline").

A test can't mount anything, so the device number of the share's folder is replaced. The files and
folders are real.
"""

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.imports import folder_reading
from filamentry.imports.models import WatchedFile
from filamentry.library import models as library_models
from tests.test_imports_support import LibraryNotes, fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, count, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]

FOLDER = "/api/v1/imports/watched"


class Share:
    """``shares/nas`` in the watched folder. Its files wait outside the folder while unmounted."""

    def __init__(self, folder: Folder, away: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.path = folder.root / "shares" / "nas"
        self.away = away
        self.is_mounted = True
        device_of = folder_reading.device_of

        def with_the_share(path: Path | str) -> int:
            is_on_share = self.is_mounted and Path(path).is_relative_to(self.path)

            return device_of(path) + 1 if is_on_share else device_of(path)

        monkeypatch.setattr(folder_reading, "device_of", with_the_share)

    def unmount(self) -> None:
        """The mount point stays, empty, on the file system of the folder around it."""
        self.path.rename(self.away)
        self.path.mkdir()
        self.is_mounted = False

    def mount_another(self) -> None:
        """Another disk in the same place. The files of the known one are away."""
        self.path.rename(self.away)
        self.path.mkdir()

    def mount(self) -> None:
        shutil.rmtree(self.path)
        self.away.rename(self.path)
        self.is_mounted = True


@pytest.fixture
def share(folder: Folder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Share:
    share = Share(folder, tmp_path / "away", monkeypatch)
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.write("shares/nas/knob.3mf", b"knob", shape="knob")
    folder.write("shares/nas/deep/hook.3mf", b"hook", shape="hook")
    folder.settle()
    folder.accept_all()

    return share


def known_paths(session_factory: Factory) -> list[str]:
    with session_factory() as session:
        return list(session.scalars(select(WatchedFile.path).order_by(WatchedFile.path)))


@pytest.mark.parametrize("left_behind", [None, "readme.txt", "placeholder.3mf"])
def test_nothing_of_a_share_that_is_not_there_goes_missing(
    folder: Folder,
    share: Share,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    left_behind: str | None,
) -> None:
    share.unmount()

    if left_behind is not None:
        folder.write(f"shares/nas/{left_behind}", b"not mounted", shape="placeholder")

    for _ in range(3):
        assert folder.scan().available

    status = client.get(FOLDER).json()
    assert status["missing_files"] == []
    assert library_notes.missing == {}
    assert any(line.startswith("shares/nas/ ") for line in status["skipped"])
    assert {"shares/nas/deep/hook.3mf", "shares/nas/knob.3mf"} <= set(known_paths(session_factory))
    models = count(session_factory, library_models.Model)

    share.mount()
    folder.settle()

    status = client.get(FOLDER).json()
    # Only the file that stood in for the share is gone now.
    stood_in = [f"shares/nas/{left_behind}"] if left_behind == "placeholder.3mf" else []
    assert (status["missing_files"], status["skipped"]) == (stood_in, [])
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


@pytest.mark.parametrize("removed", ["shares/nas/knob.3mf", "shares"])
def test_what_is_really_gone_is_missing(
    folder: Folder, share: Share, client: TestClient, removed: str
) -> None:
    """One file of a share that is there, or the mount point itself."""
    path = folder.root / removed

    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()

    folder.settle()

    assert "shares/nas/knob.3mf" in client.get(FOLDER).json()["missing_files"]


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
    assert (status["missing_files"], status["skipped"]) == (["shares/nas/deep/hook.3mf"], [])
    assert status["duplicate_files"] == []
    assert "knob.3mf" in known_paths(session_factory)
    assert "shares/nas/knob.3mf" not in known_paths(session_factory)


def test_another_disk_in_the_place_of_a_share_makes_nothing_missing(
    folder: Folder, share: Share, client: TestClient, library_notes: LibraryNotes
) -> None:
    share.mount_another()
    folder.write("shares/nas/foreign.3mf", b"foreign", shape="foreign")

    for _ in range(4):
        folder.scan()

    status = client.get(FOLDER).json()
    assert status["missing_files"] == []
    assert library_notes.missing == {}
    assert any(line.startswith("shares/nas/ ") for line in status["skipped"])


def test_the_returned_share_is_checked_as_before(
    folder: Folder, share: Share, client: TestClient
) -> None:
    """Files that were taken in from the other disk don't hide what is gone from this one."""
    share.mount_another()
    folder.write("shares/nas/foreign.3mf", b"foreign", shape="foreign")
    folder.settle()
    folder.scan()
    share.mount()
    folder.settle()
    status = client.get(FOLDER).json()
    # The other disk's files can't be reached, but the share the folder knows is back.
    assert (status["missing_files"], status["skipped"]) == ([], [])

    (share.path / "knob.3mf").unlink()
    folder.settle()

    assert client.get(FOLDER).json()["missing_files"] == ["shares/nas/knob.3mf"]


def test_a_share_with_another_number_is_the_same_share(
    folder: Folder, share: Share, client: TestClient
) -> None:
    """A share can get other numbers at every mount. One known file in place is enough."""
    share.path.rename(share.away)
    shutil.copytree(share.away, share.path)
    (share.path / "knob.3mf").unlink()
    folder.settle()

    status = client.get(FOLDER).json()
    assert (status["missing_files"], status["skipped"]) == (["shares/nas/knob.3mf"], [])
