"""Answers that are repeated, late or wrong, restarts, the history and the alert after a day."""

import shutil
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.clock import local_timezone
from filamentry.imports import watched
from tests.test_imports_folder_share_support import (
    FOLDER,
    Share,
    alerts,
    answer,
    one_question,
    share,
    waiting,
)
from tests.test_imports_history_files import entries
from tests.test_imports_support import LibraryNotes, fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes", "share"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]

ANSWERED_ACTIONS = ("folder.trusted", "folder.part_empty", "folder.part_gone")


def restart(session_factory: Factory) -> None:
    """Drops every connection, so that only what is stored is left."""
    with session_factory() as session:
        session.get_bind().engine.dispose()


def history(session_factory: Factory) -> list[str]:
    with session_factory() as session:
        return [entry.action for entry in entries(session, *ANSWERED_ACTIONS)]


def a_day_later(folder: Folder) -> None:
    folder.now += timedelta(hours=24)
    folder.scan()


@pytest.mark.parametrize(
    ("change", "right", "wrong"),
    [
        ("other_disk", "use_folder", ["empty", "gone"]),
        ("empty", "empty", ["use_folder", "gone"]),
        ("gone", "gone", ["use_folder", "empty"]),
    ],
)
def test_each_question_takes_its_own_answer_once(
    folder: Folder,
    share: Share,
    session_factory: Factory,
    client: TestClient,
    change: str,
    right: str,
    wrong: list[str],
) -> None:
    if change == "gone":
        shutil.rmtree(share.path)
    else:
        share.mount_another()

    if change == "other_disk":
        folder.write("shares/nas/foreign.3mf", b"foreign", shape="foreign")

    folder.scan()
    question_id = one_question(client)

    for choice in wrong:
        assert answer(client, question_id, choice).status_code == 409

    body = {"question_id": question_id, "answer": right}
    key = {"Idempotency-Key": str(uuid4())}
    url = f"{FOLDER}/subfolders/answer"

    assert client.post(url, json=body, headers=key).status_code == 200
    assert client.post(url, json=body, headers=key).status_code == 200
    assert answer(client, question_id, right).status_code == 409
    assert len(history(session_factory)) == 1


def test_an_answer_to_an_old_question_confirms_nothing(
    folder: Folder, share: Share, session_factory: Factory, client: TestClient
) -> None:
    share.mount_another()
    folder.write("shares/nas/foreign.3mf", b"foreign", shape="foreign")
    folder.scan()
    old = one_question(client)
    share.mount()
    folder.scan()

    assert answer(client, old, "use_folder").status_code == 409
    assert history(session_factory) == []


def test_the_question_stays_the_same_across_checks_and_a_restart(
    folder: Folder, share: Share, session_factory: Factory, client: TestClient
) -> None:
    share.unmount()
    folder.scan()
    question_id = one_question(client)

    restart(session_factory)
    folder.settle()

    assert one_question(client) == question_id
    assert client.get(FOLDER).json()["missing_files"] == []


def test_a_restart_between_the_answer_and_the_checks_loses_nothing(
    folder: Folder, share: Share, session_factory: Factory, client: TestClient
) -> None:
    shutil.rmtree(share.path)
    folder.scan()
    answer(client, one_question(client), "gone")

    restart(session_factory)
    folder.scan()
    restart(session_factory)
    folder.scan()

    assert len(client.get(FOLDER).json()["missing_files"]) == 2


def test_one_alert_per_share_after_a_day(
    folder: Folder,
    share: Share,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    share.unmount()
    folder.scan()
    folder.now += timedelta(hours=23)
    folder.scan()
    assert alerts(client) == []

    restart(session_factory)
    folder.now += timedelta(hours=1)
    folder.scan()
    folder.scan()

    [(detail, is_closed)] = alerts(client)
    assert detail.startswith(f"shares/nas in {watched.folder_name()} hasn't been reachable since ")
    assert not is_closed

    share.mount()
    folder.scan()

    assert alerts(client) == [(detail, True)]


def test_an_answer_closes_the_alert_and_says_another_disk(
    folder: Folder, share: Share, client: TestClient
) -> None:
    share.mount_another()
    folder.write("shares/nas/foreign.3mf", b"foreign", shape="foreign")
    folder.scan()
    a_day_later(folder)

    [(detail, _)] = alerts(client)
    assert " has been on another disk since " in detail

    answer(client, one_question(client), "use_folder")

    assert alerts(client) == [(detail, True)]


@pytest.mark.parametrize("starts_on_another_disk", [True, False])
def test_an_alert_only_says_something_else_when_that_is_true_for_a_day(
    folder: Folder, share: Share, client: TestClient, starts_on_another_disk: bool
) -> None:
    share.mount_another()
    folder.write("shares/nas/foreign.3mf", b"foreign", shape="foreign")
    foreign = folder.root.with_name("foreign")

    if not starts_on_another_disk:
        share.path.rename(foreign)

    folder.scan()
    a_day_later(folder)
    [(first, _)] = alerts(client)
    assert (" on another disk since " in first) is starts_on_another_disk

    if starts_on_another_disk:
        share.path.rename(foreign)
    else:
        foreign.rename(share.path)

    folder.scan()
    changed_at = folder.now
    folder.now += timedelta(hours=23)
    folder.scan()
    assert alerts(client) == [(first, False)]

    a_day_later(folder)
    [(second, is_closed)] = alerts(client)
    since = f"since {changed_at.astimezone(local_timezone()):%A %H:%M}. Nothing was removed."
    assert second.endswith(since)
    assert (" on another disk since " in second) is not starts_on_another_disk
    assert not is_closed


def test_the_whole_folder_has_one_alert_of_its_own(
    folder: Folder, share: Share, client: TestClient
) -> None:
    shutil.rmtree(folder.root)
    folder.scan()
    a_day_later(folder)
    folder.scan()

    [(detail, is_closed)] = alerts(client)
    assert detail.startswith(f"{watched.folder_name()} hasn't been reachable since ")
    assert detail.endswith(". Nothing was removed.")
    assert not is_closed


def test_a_folder_that_is_back_closes_its_alert(
    folder: Folder, share: Share, client: TestClient
) -> None:
    aside = folder.root.with_name("aside")
    folder.root.rename(aside)
    folder.scan()
    a_day_later(folder)
    aside.rename(folder.root)
    folder.scan()

    [(_, is_closed)] = alerts(client)
    assert is_closed
    assert waiting(client) == []
