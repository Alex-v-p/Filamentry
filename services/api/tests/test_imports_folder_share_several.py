"""Several shares in one watched folder, beside and inside each other."""

import shutil
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.test_imports_folder_share_support import (
    Share,
    alerts,
    answer,
    missing,
    one_question,
    question_about,
    waiting,
)
from tests.test_imports_support import fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes"]

pytestmark = pytest.mark.postgres


def two_shares(
    folder: Folder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *places: str
) -> list[Share]:
    """Each with one known file, beside one in the folder itself."""
    folder.write("keep.3mf", b"keep", shape="keep")

    for place in places:
        folder.write(f"{place}/part.3mf", place.encode(), shape=place)

    shares = [
        Share(folder, tmp_path / f"away-{number}", monkeypatch, place)
        for number, place in enumerate(places)
    ]
    folder.settle()
    folder.accept_all()

    return shares


@pytest.fixture
def siblings(folder: Folder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[Share]:
    """One name is the start of the other."""
    return two_shares(folder, tmp_path, monkeypatch, "a", "ab")


@pytest.fixture
def nested(folder: Folder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[Share]:
    return two_shares(folder, tmp_path, monkeypatch, "a", "a/in")


def test_an_answer_about_one_share_leaves_the_other_alone(
    folder: Folder, siblings: list[Share], client: TestClient
) -> None:
    for one in siblings:
        one.unmount()

    folder.scan()
    assert waiting(client) == [("a", "empty"), ("ab", "empty")]
    other_question = question_about(client, "ab")

    answer(client, question_about(client, "a"), "empty")
    folder.settle()
    folder.scan()

    assert missing(client) == ["a/part.3mf"]
    assert waiting(client) == [("ab", "empty")]
    assert question_about(client, "ab") == other_question


def test_each_share_has_an_alert_of_its_own(
    folder: Folder, siblings: list[Share], client: TestClient
) -> None:
    for one in siblings:
        one.unmount()

    folder.scan()
    folder.now += timedelta(hours=24)
    folder.scan()

    [(first, _), (second, _)] = alerts(client)
    assert (first.split(" in ")[0], second.split(" in ")[0]) == ("a", "ab")

    siblings[0].mount()
    folder.scan()

    assert alerts(client) == [(first, True), (second, False)]


def test_a_share_inside_one_that_waits_asks_nothing_itself(
    folder: Folder, nested: list[Share], client: TestClient
) -> None:
    outer, _ = nested
    outer.unmount()
    folder.settle()

    assert waiting(client) == [("a", "empty")]
    assert missing(client) == []

    outer.mount()
    folder.settle()

    assert waiting(client) == []
    assert missing(client) == []


def test_the_inner_share_asks_for_itself_after_the_outer_one_is_answered(
    folder: Folder, nested: list[Share], client: TestClient
) -> None:
    outer, _ = nested
    outer.mount_another()
    folder.write("a/foreign.3mf", b"foreign", shape="foreign")
    folder.scan()
    assert waiting(client) == [("a", "other_disk")]

    answer(client, one_question(client), "use_folder")
    folder.settle()

    assert waiting(client) == [("a/in", "gone")]
    assert missing(client) == ["a/part.3mf"]


def test_the_inner_share_goes_with_an_outer_one_that_is_gone(
    folder: Folder, nested: list[Share], client: TestClient
) -> None:
    shutil.rmtree(nested[0].path)
    folder.scan()
    assert waiting(client) == [("a", "gone")]

    answer(client, one_question(client), "gone")
    folder.settle()

    assert waiting(client) == []
    assert missing(client) == ["a/in/part.3mf", "a/part.3mf"]


def test_the_inner_share_asks_for_itself_when_only_the_outer_one_turns_up_again(
    folder: Folder, nested: list[Share], client: TestClient
) -> None:
    outer, inner = nested
    outer.path.rename(outer.away)
    folder.scan()
    answer(client, one_question(client), "gone")

    outer.away.rename(outer.path)
    inner.path.rename(inner.away)
    folder.settle()
    folder.scan()

    assert waiting(client) == [("a/in", "gone")]
    assert missing(client) == []


def test_an_outer_share_with_only_files_of_the_inner_one_is_not_empty_itself(
    folder: Folder, nested: list[Share], client: TestClient
) -> None:
    outer, inner = nested
    folder.write("a/readme.txt", b"about these models")
    (outer.path / "part.3mf").unlink()
    folder.settle()
    folder.scan()
    (outer.path / "readme.txt").unlink()
    inner.unmount()
    folder.scan()

    assert waiting(client) == [("a/in", "empty")]
