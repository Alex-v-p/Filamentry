"""The regular checks of the folders that the owner chose (F21 to F23; C15, C16, C28, C49)."""

import errno
import os
import shutil
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import select, update

from filamentry.activity.models import ActivityRecord
from filamentry.core.clock import utc_now
from filamentry.core.jobs import JobRegistry
from filamentry.imports import folder_reading, jobs, watched
from filamentry.imports import service as imports
from filamentry.imports.folder_reading import Listing
from filamentry.imports.folders import checking, service, tree
from filamentry.imports.folders.models import Folder
from filamentry.imports.models import ImportRecord, WatchedFile, WatchedFolder
from filamentry.library.models import ModelFile
from tests.test_imports_folders_support import (
    Watcher,
    fake_reader,
    incoming,
    one_shape,
    watcher,
)

__all__ = ["fake_reader", "incoming", "watcher"]

pytestmark = pytest.mark.postgres


def discard(watcher: Watcher, import_id: str) -> None:
    """And the ten seconds for "Undo" have passed."""
    answer = watcher.incoming.client.post(
        "/api/v1/imports/files/discard", json={"ids": [import_id]}, headers=watcher.incoming.key()
    )
    assert answer.status_code == 200, answer.text

    with watcher.factory() as session, session.begin():
        session.execute(
            update(ImportRecord)
            .where(ImportRecord.id == UUID(import_id))
            .values(gone_at=utc_now() - timedelta(minutes=1))
        )


def new_imports(watcher: Watcher, folder_id: str) -> list[str]:
    return [item["import_id"] for item in watcher.get(f"/{folder_id}/new-files")["items"]]


# --- New, moved and left out ----------------------------------------------------------------------


def test_a_new_file_waits_for_the_owner_after_it_stayed_the_same(watcher: Watcher) -> None:
    watcher.write("share/keep.stl")
    folder_id = watcher.added("share")
    watcher.write("share/new.stl")
    watcher.check(folder_id)
    # Still being copied: it changed since the last look.
    watcher.write("share/new.stl", unique="new and whole")
    watcher.check(folder_id)
    assert watcher.paths(folder_id, "new-files") == []

    watcher.check(folder_id)

    [import_id] = new_imports(watcher, folder_id)
    page = watcher.incoming.get(import_id)
    assert (page["status"], page["draft"]["collection"]) == ("ready", "Incoming")
    assert page["folder_id"] == folder_id
    assert watcher.models() == ["Keep"]


def test_the_loop_reads_a_new_file_in_one_round_without_counting_an_absence(
    watcher: Watcher,
) -> None:
    gone = watcher.write("share/gone.stl")
    watcher.write("share/keep.stl")
    folder_id = watcher.added("share")
    gone.unlink()
    watcher.write("share/new.stl")
    watcher.send("POST", f"/{folder_id}/check", {}, 204)

    def ten_seconds_later() -> None:
        with watcher.factory() as session, session.begin():
            a_while_ago = utc_now() - timedelta(minutes=1)
            session.execute(update(WatchedFile).values(unchanged_since=a_while_ago))

    checking.check_due_folders(watcher.factory, wait=ten_seconds_later)
    watcher.work()

    assert watcher.paths(folder_id, "new-files") == ["share/new.stl"]
    assert watcher.get(f"/{folder_id}")["missing_files"] == 0

    # Not due any more.
    checking.check_due_folders(watcher.factory, wait=ten_seconds_later)
    assert watcher.get(f"/{folder_id}")["missing_files"] == 0


def test_moving_known_files_asks_nothing(watcher: Watcher) -> None:
    for number in range(8):
        watcher.write(f"share/model {number}x.stl")

    folder_id = watcher.added("share")
    imports = watcher.imports()
    (watcher.location / "share/old").mkdir()

    for number in range(8):
        name = f"model {number}x.stl"
        (watcher.location / "share" / name).rename(watcher.location / "share/old" / name)

    watcher.check(folder_id, times=4)

    assert watcher.imports() == imports
    folder = watcher.get(f"/{folder_id}")
    assert (folder["missing_files"], folder["new_files"], folder["models"]) == (0, 0, 8)
    assert all(path.startswith("share/old/") for path in watcher.paths(folder_id, "known-files"))


def test_a_discarded_file_stays_away_until_its_content_changes(watcher: Watcher) -> None:
    watcher.write("share/keep.stl")
    folder_id = watcher.added("share")
    place = watcher.write("share/new.stl")
    watcher.check(folder_id, times=2)
    [import_id] = new_imports(watcher, folder_id)
    discard(watcher, import_id)
    watcher.check(folder_id)

    [left_out] = watcher.get(f"/{folder_id}/left-out")["items"]
    assert (left_out["path"], left_out["reason"]) == ("share/new.stl", "discarded")

    # Also after renaming it.
    place.rename(place.with_name("renamed.stl"))
    watcher.check(folder_id, times=3)
    assert new_imports(watcher, folder_id) == []
    [left_out] = watcher.get(f"/{folder_id}/left-out")["items"]
    assert (left_out["path"], left_out["is_gone"]) == ("share/renamed.stl", False)

    watcher.send("POST", f"/{folder_id}/left-out/{left_out['id']}/bring-back", {}, 204)
    watcher.check(folder_id)
    assert watcher.paths(folder_id, "new-files") == ["share/renamed.stl"]
    assert watcher.get(f"/{folder_id}/left-out")["total"] == 0

    [import_id] = new_imports(watcher, folder_id)
    discard(watcher, import_id)
    watcher.check(folder_id)
    watcher.write("share/renamed.stl", unique="other content")
    watcher.check(folder_id, times=2)
    assert watcher.paths(folder_id, "new-files") == ["share/renamed.stl"]


def test_a_discarded_file_that_is_gone_can_not_come_back(watcher: Watcher) -> None:
    watcher.write("share/keep.stl")
    folder_id = watcher.added("share")
    place = watcher.write("share/new.stl")
    watcher.check(folder_id, times=2)
    [import_id] = new_imports(watcher, folder_id)
    discard(watcher, import_id)
    place.unlink()
    watcher.check(folder_id, times=3)

    [left_out] = watcher.get(f"/{folder_id}/left-out")["items"]
    back = watcher.send("POST", f"/{folder_id}/left-out/{left_out['id']}/bring-back", {})
    assert left_out["is_gone"]
    assert back.status_code == 409


def test_an_ignored_change_leaves_the_library_as_it_is(watcher: Watcher) -> None:
    watcher.write("share/knob.stl")
    folder_id = watcher.added("share")
    watcher.write("share/knob.stl", unique="changed")
    watcher.check(folder_id, times=2)
    [import_id] = new_imports(watcher, folder_id)
    discard(watcher, import_id)
    watcher.check(folder_id, times=2)

    [left_out] = watcher.get(f"/{folder_id}/left-out")["items"]
    assert left_out["reason"] == "ignored"
    folder = watcher.get(f"/{folder_id}")
    assert (folder["new_files"], folder["missing_files"], folder["models"]) == (0, 0, 1)


def test_a_copy_of_a_discarded_upload_is_a_new_file(watcher: Watcher) -> None:
    """``import_of`` leaves out what the owner discarded."""
    watcher.write("share/keep.stl")
    folder_id = watcher.added("share")
    page = watcher.incoming.one("rail.stl", one_shape("rail"))
    place = watcher.write("share/rail.stl")
    place.write_bytes(watcher.incoming.contents["rail.stl"])
    watcher.check(folder_id, times=2)
    assert watcher.paths(folder_id, "known-files") == ["share/keep.stl", "share/rail.stl"]

    discard(watcher, page["id"])
    watcher.check(folder_id, times=2)

    assert watcher.paths(folder_id, "new-files") == ["share/rail.stl"]


def test_a_newer_save_takes_the_place_of_the_one_that_waits(watcher: Watcher) -> None:
    watcher.write("share/keep.stl")
    folder_id = watcher.added("share")
    watcher.write("share/new.stl")
    watcher.check(folder_id, times=2)
    first = new_imports(watcher, folder_id)
    stored = watcher.stored()
    watcher.write("share/new.stl", unique="newer")
    watcher.check(folder_id, times=2)

    assert new_imports(watcher, folder_id) == first
    assert watcher.stored() == stored


# --- Out of reach and missing ---------------------------------------------------------------------


@pytest.mark.parametrize("how", ["gone", "empty"])
def test_a_folder_that_is_lost_marks_nothing_missing(watcher: Watcher, how: str) -> None:
    place = watcher.write("share/keep.stl")
    watcher.write("other/lamp.stl")
    folder_id = watcher.added("share")
    other_id = watcher.added("other")

    if how == "gone":
        shutil.move(watcher.location / "share", watcher.location / ".away")
    else:
        place.unlink()

    watcher.check(folder_id, times=4)
    watcher.check(other_id, times=2)

    folders = {folder["id"]: folder for folder in watcher.get()}
    assert folders[folder_id]["state"] == ("offline" if how == "gone" else "empty")
    assert folders[folder_id]["missing_files"] == 0
    assert folders[other_id]["state"] == "available"
    # The one that is out of reach comes first.
    assert next(iter(folders)) == folder_id
    assert watcher.models() == ["Keep", "Lamp"]


def test_each_lost_folder_has_its_own_alert_after_a_day(watcher: Watcher) -> None:
    """Row W9: the same names in two folders are two alerts, and one that is back closes its own."""
    folder_ids = {}

    for name in ("one", "two"):
        watcher.write(f"{name}/{name}.stl")
        folder_ids[name] = watcher.added(name)
        shutil.move(watcher.location / name, watcher.location / f".{name}")
        watcher.check(folder_ids[name])

    def alerts() -> dict[str, str]:
        found = watcher.incoming.client.get("/api/v1/alerts").json()["items"]

        return {one["title"]: one["state"] for one in found}

    assert alerts() == {}
    watcher.now += timedelta(hours=24)

    for folder_id in folder_ids.values():
        watcher.check(folder_id, times=2)

    assert set(alerts()) == {"one can't be reached", "two can't be reached"}

    with watcher.factory() as session:
        assert [name for name, _ in service.offline_folders(session)] == ["one", "two"]
        model_ids = session.scalars(select(WatchedFile.model_id)).all()
        offline = [one for one in model_ids if one]
        assert len(service.offline_since(session, offline)) == 2
        # The model pages say so too.
        facts = imports.model_facts(session, offline)
        assert all(one.folder_offline_since is not None for one in facts.values())

    health = watcher.incoming.client.get("/api/v1/storage/health").json()
    assert [one["name"] for one in health["offline_folders"]] == ["one", "two"]

    shutil.move(watcher.location / ".one", watcher.location / "one")
    watcher.check(folder_ids["one"])

    assert alerts()["one can't be reached"] == "closed"
    assert alerts()["two can't be reached"] != "closed"


def test_it_really_is_empty(watcher: Watcher) -> None:
    place = watcher.write("share/keep.stl")
    folder_id = watcher.added("share")
    place.unlink()
    watcher.check(folder_id)
    [question] = watcher.get(f"/{folder_id}")["questions"]
    assert question["kind"] == "empty"

    wrong = {"question_id": question["id"], "answer": "use_this_disk"}
    assert watcher.send("POST", f"/{folder_id}/answer", wrong).status_code == 409
    yes = {"question_id": question["id"], "answer": "really_empty"}
    watcher.send("POST", f"/{folder_id}/answer", yes, 200)
    watcher.check(folder_id, times=2)

    folder = watcher.get(f"/{folder_id}")
    assert (folder["state"], folder["missing_files"]) == ("available", 1)
    assert watcher.models() == ["Keep"]


def test_another_disk_asks_per_folder(watcher: Watcher) -> None:
    watcher.write("share/keep.stl")
    watcher.write("share/gone.stl")
    folder_id = watcher.added("share")
    (watcher.location / "share/gone.stl").unlink()

    with watcher.factory() as session, session.begin():
        session.get_one(Folder, UUID(folder_id)).root_identity = "0:0:0"

    watcher.check(folder_id, times=3)
    folder = watcher.get(f"/{folder_id}")
    assert (folder["state"], folder["missing_files"]) == ("other_disk", 0)

    [question] = folder["questions"]
    yes = {"question_id": question["id"], "answer": "use_this_disk"}
    watcher.send("POST", f"/{folder_id}/answer", yes, 200)
    watcher.check(folder_id, times=2)
    assert watcher.paths(folder_id, "missing") == ["share/gone.stl"]


def test_a_missing_file_gets_its_new_place_or_is_forgotten(watcher: Watcher) -> None:
    for name in ("keep", "knob", "lamp"):
        watcher.write(f"share/{name}.stl")

    folder_id = watcher.added("share")
    imports = watcher.imports()

    # Two copies, so Filamentry doesn't choose.
    for name in ("one", "two"):
        shutil.copy(watcher.location / "share/knob.stl", watcher.location / f"share/{name}.stl")

    (watcher.location / "share/knob.stl").unlink()
    (watcher.location / "share/lamp.stl").unlink()
    watcher.check(folder_id, times=3)
    missing = {one["file_name"]: one for one in watcher.get(f"/{folder_id}/missing")["items"]}
    knob, lamp = missing["knob.stl"], missing["lamp.stl"]
    assert knob["places"] == ["share/one.stl", "share/two.stl"]
    assert lamp["places"] == []

    url = f"/{folder_id}/files/{knob['id']}/place"
    assert watcher.send("POST", url, {"path": "share/nowhere.stl"}).status_code == 409
    watcher.send("POST", url, {"path": "share/two.stl"}, 204)
    watcher.send("POST", f"/{folder_id}/files/{lamp['id']}/forget", {}, 204)
    watcher.check(folder_id, times=2)

    folder = watcher.get(f"/{folder_id}")
    assert (folder["missing_files"], folder["new_files"], folder["left_out_files"]) == (0, 0, 1)
    assert watcher.imports() == imports
    assert watcher.models() == ["Keep", "Knob", "Lamp"]


# --- Several folders ------------------------------------------------------------------------------


@pytest.mark.parametrize("inner_folders", ["replace", "keep_both"])
def test_a_folder_around_a_watched_one_imports_nothing_twice(
    watcher: Watcher, inner_folders: str
) -> None:
    gone = watcher.write("share/orca/gone.stl")
    watcher.write("share/orca/knob.stl")
    dropped = watcher.write("share/orca/dropped.stl")
    inner_id = watcher.watch("share/orca")
    watcher.work()
    watcher.add(inner_id, "Knob", "Gone")
    gone.unlink()
    watcher.check(inner_id, times=2)
    imports = watcher.imports()
    watcher.write("share/lamp.stl")

    outer_id = watcher.watch("share", inner_folders=inner_folders)
    watcher.work()
    look = watcher.get(f"/{outer_id}/first-look")
    assert [group["name"] for group in look["groups"]["items"]] == ["Lamp"]
    watcher.add(outer_id)
    watcher.check(outer_id, times=3)

    assert watcher.imports() == imports + 1
    owner_id = outer_id if inner_folders == "replace" else inner_id
    folders = {folder["id"]: folder for folder in watcher.get()}
    assert set(folders) == {owner_id, outer_id}
    assert folders[owner_id]["missing_files"] == 1
    assert watcher.paths(owner_id, "left-out") == ["share/orca/dropped.stl"]
    assert dropped.exists()


def test_a_place_that_is_watched_already_is_refused(watcher: Watcher) -> None:
    watcher.write("share/in/knob.stl")
    watcher.watch("share")

    for path in ("share", "share/in"):
        assert watcher.send("POST", "", {"path": path}).status_code == 409


def use_the_whole_location(watcher: Watcher) -> None:
    """As from before there could be several folders: its first look was accepted."""
    with watcher.factory() as session, session.begin():
        watched.lock_folder(session).preview_accepted_at = utc_now()


def test_a_new_installation_reads_nothing_until_a_folder_is_chosen(
    watcher: Watcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    watcher.write("private/diary.stl")
    reads: list[Path] = []
    read_root = folder_reading.read_root

    def noted(location: Path) -> Listing | None:
        reads.append(location)

        return read_root(location)

    monkeypatch.setattr(watched, "read_root", noted)
    registry = JobRegistry()
    jobs.register(registry)
    [regular_check] = [task for task in registry.loops if task.name == "imports.watched_scan"]

    regular_check.run(watcher.factory)
    # "Check now" for every folder, while there is none.
    watcher.send("POST", "/check", {}, 204)
    watcher.work()

    assert reads == []
    assert watcher.count(WatchedFile) == 0

    with watcher.factory() as session:
        actions = session.scalars(select(ActivityRecord.action)).all()

    assert "scan.completed" not in actions


def test_the_location_as_one_folder_rests_once_a_folder_is_chosen(watcher: Watcher) -> None:
    watcher.write("share/knob.stl")
    use_the_whole_location(watcher)
    assert watched.scan(watcher.factory).did_run
    folder_id = watcher.added("share")

    assert not watched.scan(watcher.factory).did_run
    assert watcher.count(WatchedFolder) == 1
    assert watcher.get(f"/{folder_id}")["models"] == 1


def test_nothing_is_read_after_the_last_folder_is_stopped(watcher: Watcher) -> None:
    watcher.write("share/knob.stl")
    watcher.write("private/diary.stl")
    use_the_whole_location(watcher)
    assert watched.scan(watcher.factory).did_run
    folder_id = watcher.added("share")
    watcher.send("DELETE", f"/{folder_id}", status=204)

    assert not watched.scan(watcher.factory).did_run

    with watcher.factory() as session:
        paths = session.scalars(select(WatchedFile.path)).all()
        assert not any(path.startswith("share/") for path in paths)


def test_stop_watching_keeps_the_models_and_open_imports(watcher: Watcher) -> None:
    watcher.write("share/knob.stl")
    folder_id = watcher.added("share")
    watcher.write("share/new.stl")
    watcher.check(folder_id, times=2)
    before = watcher.snapshot()
    [import_id] = new_imports(watcher, folder_id)
    watcher.send("DELETE", f"/{folder_id}", status=204)

    assert (watcher.get(), watcher.models()) == ([], ["Knob"])
    assert watcher.incoming.get(import_id)["status"] == "ready"
    assert watcher.snapshot() == before

    # Watched again: what the app has is known.
    again = watcher.watch("share")
    watcher.work()
    assert watcher.get(f"/{again}/first-look")["ready_to_add"] == 0


# --- Changing and ending --------------------------------------------------------------------------


def test_a_check_does_not_refuse_what_the_owner_is_typing(watcher: Watcher) -> None:
    watcher.write("share/knob.stl")
    folder_id = watcher.added("share")
    version = watcher.get(f"/{folder_id}")["version"]
    watcher.check(folder_id)
    changes = {"version": version, "name": "Workshop", "is_paused": True}
    folder = watcher.send("PATCH", f"/{folder_id}", changes, 200).json()

    assert (folder["name"], folder["state"], folder["next_check_at"]) == (
        "Workshop",
        "paused",
        None,
    )
    assert watcher.send("PATCH", f"/{folder_id}", changes).status_code == 409
    # "Check now" still works, once.
    watcher.send("POST", f"/{folder_id}/check", {}, 204)
    assert watcher.get(f"/{folder_id}")["next_check_at"] is not None


def test_a_check_that_the_owner_ends_marks_nothing(
    watcher: Watcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = watcher.write("share/gone.stl")
    watcher.write("share/keep.stl")
    folder_id = watcher.added("share")
    watcher.check(folder_id)
    good = watcher.get(f"/{folder_id}")["last_good_check_at"]
    gone.unlink()
    watcher.write("share/new.stl")
    watcher.check(folder_id)
    before = watcher.get(f"/{folder_id}")["last_good_check_at"]
    assert before > good

    with watcher.factory() as session, session.begin():
        absent = session.scalars(select(WatchedFile.absent_scans)).all()

    progress = checking._progress

    def end_first(factory: object, checked_id: UUID) -> object:
        watcher.send("POST", f"/{folder_id}/end-check", {}, 204)
        assert watcher.get(f"/{folder_id}")["state"] == "checking"

        return progress(watcher.factory, checked_id)

    monkeypatch.setattr(checking, "_progress", end_first)
    watcher.check(folder_id)

    folder = watcher.get(f"/{folder_id}")
    assert (folder["state"], folder["last_good_check_at"]) == ("available", before)
    assert (folder["missing_files"], folder["new_files"]) == (0, 0)

    with watcher.factory() as session:
        assert session.scalars(select(WatchedFile.absent_scans)).all() == absent


# --- The location ---------------------------------------------------------------------------------


def test_the_picker_shows_names_below_the_location_only(watcher: Watcher) -> None:
    watcher.write("share/deep/knob.stl")
    watcher.write("share/notes.exe")
    outside = watcher.location.parent / "outside"
    outside.mkdir()
    (watcher.location / "link").symlink_to(outside)
    (watcher.location / "share/link").symlink_to(outside)

    tree = watcher.get("/tree")
    assert tree["entries"] == [
        {
            "path": "share",
            "name": "share",
            "readable_files": 1,
            "has_subfolders": True,
            "is_watched": False,
        }
    ]
    below = watcher.send("GET", "/tree?under=share", status=200).json()["entries"]
    assert [entry["path"] for entry in below] == ["share/deep"]
    assert str(watcher.location) not in str(tree)

    for path in ("link", "share/link", "../outside", str(outside), ".", "share/../../outside"):
        assert watcher.send("POST", "", {"path": path}).status_code == 404, path
        assert watcher.send("GET", f"/tree?under={path}").status_code in (200, 404), path

    folder_id = watcher.watch("share")
    watcher.work()
    assert watcher.get(f"/{folder_id}")["skipped_links"] == ["share/link"]


def _close(monkeypatch: pytest.MonkeyPatch, closed: Path) -> None:
    """As a folder without rights. Those don't stop root, which the checks run as."""
    original = os.scandir

    def refuse(folder: Path) -> Iterator[os.DirEntry[str]]:
        if folder == closed:
            raise PermissionError(errno.EACCES, "Permission denied", str(folder))

        return original(folder)

    monkeypatch.setattr(os, "scandir", refuse)


def test_the_picker_says_when_it_did_not_count(
    watcher: Watcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(6):
        watcher.write(f"backups/{number}.stl")

    closed = watcher.write("closed/inner/knob.stl").parent
    watcher.write("share/knob.stl")
    (watcher.location / "void").mkdir()
    monkeypatch.setattr(tree, "_MAX_ENTRIES", 5)
    monkeypatch.setattr(tree, "_MIN_ENTRIES_EACH", 5, raising=False)
    _close(monkeypatch, closed)

    entries = watcher.get("/tree")["entries"]

    # Not known is no zero, and a large folder takes nothing from the others.
    assert {one["name"]: one["readable_files"] for one in entries} == {
        "backups": None,
        "closed": None,
        "share": 1,
        "void": 0,
    }


def test_every_action_leaves_the_owners_files_as_they_are(watcher: Watcher) -> None:
    watcher.write("share/knob.stl")
    watcher.write("share/new/lamp.stl")
    (watcher.location / "share/empty.stl").write_bytes(b"")
    before = watcher.snapshot()
    folder_id = watcher.watch("share")
    watcher.work()
    watcher.choose(folder_id, {"key": "share/knob", "is_ticked": False})
    watcher.add(folder_id)
    watcher.check(folder_id, times=2)
    [knob, *_] = [
        one for one in watcher.get(f"/{folder_id}/left-out")["items"] if "knob" in one["path"]
    ]
    watcher.send("POST", f"/{folder_id}/left-out/{knob['id']}/bring-back", {}, 204)
    watcher.check(folder_id, times=2)
    watcher.send("DELETE", f"/{folder_id}", status=204)

    assert watcher.snapshot() == before

    with watcher.factory() as session:
        # Never the address of the server.
        for path in session.scalars(select(ModelFile.watched_path)):
            assert path is None or path.startswith("share/")
