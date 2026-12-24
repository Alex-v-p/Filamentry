"""Shares in the watched folder, such as ``shares/nas``, and the questions about them.

A test can't mount anything, so the device number of the share's folder is replaced. The files and
folders are real.
"""

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.imports import folder_reading
from filamentry.imports.models import WatchedFile
from tests.test_imports_watched import Folder

FOLDER = "/api/v1/imports/watched"


class Share:
    """One share in the watched folder. Its files wait outside the folder while unmounted.

    There can be several, also inside each other: each adds to the numbers of the ones before it.
    """

    def __init__(
        self,
        folder: Folder,
        away: Path,
        monkeypatch: pytest.MonkeyPatch,
        place: str = "shares/nas",
    ) -> None:
        self.path = folder.root / place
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


def known_paths(session_factory: sessionmaker[Session]) -> list[str]:
    with session_factory() as session:
        return list(session.scalars(select(WatchedFile.path).order_by(WatchedFile.path)))


def waiting(client: TestClient) -> list[tuple[str, str]]:
    """The shares that wait, with their state."""
    return [(one["path"], one["state"]) for one in client.get(FOLDER).json()["subfolders"]]


def one_question(client: TestClient) -> str:
    [one] = client.get(FOLDER).json()["subfolders"]
    question_id: str = one["question_id"]

    return question_id


def question_about(client: TestClient, place: str) -> str:
    questions = {one["path"]: one["question_id"] for one in client.get(FOLDER).json()["subfolders"]}
    question_id: str = questions[place]

    return question_id


def missing(client: TestClient) -> list[str]:
    paths: list[str] = client.get(FOLDER).json()["missing_files"]

    return paths


def alerts(client: TestClient) -> list[tuple[str, bool]]:
    """The text of each alert about a folder, and whether it is closed."""
    return sorted(
        (item["detail"], item["state"] == "closed")
        for item in client.get("/api/v1/alerts").json()["items"]
        if item["category"] == "folder_out_of_reach"
    )


def make_unreadable(share: Share, monkeypatch: pytest.MonkeyPatch) -> None:
    device_of = folder_reading.device_of

    def without_access(path: Path | str) -> int:
        if Path(path) == share.path:
            raise PermissionError("No access.")

        return device_of(path)

    monkeypatch.setattr(folder_reading, "device_of", without_access)


def answer(client: TestClient, question_id: str, choice: str) -> Response:
    response: Response = client.post(
        f"{FOLDER}/subfolders/answer", json={"question_id": question_id, "answer": choice}
    )

    return response
