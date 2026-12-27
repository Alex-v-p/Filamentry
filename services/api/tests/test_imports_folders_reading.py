"""Reading a folder for the first look when files or the folder itself can't be read (F20, C15)."""

import errno
import os
import shutil
from pathlib import Path
from uuid import UUID

import pytest

from filamentry.core.errors import FilesUnreachableError
from filamentry.imports.folders.models import Folder
from filamentry.library import service as library
from tests.test_imports_folders_support import Watcher, fake_reader, incoming, sliced, watcher

__all__ = ["fake_reader", "incoming", "watcher"]

pytestmark = pytest.mark.postgres


def _close(monkeypatch: pytest.MonkeyPatch, closed: Path) -> None:
    """As a file without rights. Those don't stop root, which the checks run as.

    Filamentry opens it by its name, from its opened folder.
    """
    original = os.open

    def refuse(
        path: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None
    ) -> int:
        is_in_its_folder = dir_fd is not None and os.path.samestat(
            os.fstat(dir_fd), closed.parent.stat()
        )

        if is_in_its_folder and path == closed.name:
            raise PermissionError(errno.EACCES, "Permission denied", path)

        return original(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", refuse)


def test_a_file_without_access_is_told_until_it_can_be_read(
    watcher: Watcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed = watcher.write("share/closed.stl")
    watcher.write("share/knob.stl")

    with monkeypatch.context() as patch:
        _close(patch, closed)
        folder_id = watcher.watch("share")
        watcher.work()
        look = watcher.get(f"/{folder_id}/first-look")
        assert (look["state"], look["files_read"], look["files_total"]) == ("waiting", 1, 2)
        assert (look["unreadable"], look["unreadable_count"]) == (["share/closed.stl"], 1)

        watcher.add(folder_id)
        assert watcher.get(f"/{folder_id}")["unreadable"] == ["share/closed.stl"]
        watcher.check(folder_id, times=2)
        folder = watcher.get(f"/{folder_id}")
        assert (folder["unreadable"], folder["unreadable_count"]) == (["share/closed.stl"], 1)
        assert folder["new_files"] == 0

    watcher.check(folder_id)
    folder = watcher.get(f"/{folder_id}")
    assert (folder["unreadable"], folder["unreadable_count"], folder["new_files"]) == ([], 0, 1)


def test_the_first_look_waits_for_the_store_of_filamentry(
    watcher: Watcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    watcher.write("share/knob.stl")
    folder_id = watcher.watch("share")

    def out_of_reach(*_: object) -> None:
        raise FilesUnreachableError

    with monkeypatch.context() as patch:
        patch.setattr(library, "store_file", out_of_reach)
        watcher.work(rounds=5)

    look = watcher.get(f"/{folder_id}/first-look")
    assert (look["state"], look["files_total"], look["unreadable"]) == ("reading", 1, [])

    watcher.work()
    assert watcher.get(f"/{folder_id}/first-look")["ready_to_add"] == 1


def connect_again(watcher: Watcher, folder_id: str) -> None:
    """As if the share was mounted with another device number."""
    with watcher.factory() as session, session.begin():
        session.get_one(Folder, UUID(folder_id)).root_identity = "0:0:0"


def test_a_share_with_another_number_is_read_on(watcher: Watcher) -> None:
    for name in ("a", "b", "c", "d"):
        watcher.write(f"share/{name}x.stl")

    shutil.copy(watcher.location / "share/bx.stl", watcher.location / "share/bx copy.stl")
    folder_id = watcher.watch("share")
    # The list, and the first four of five files.
    watcher.work(rounds=5)
    assert watcher.get(f"/{folder_id}/first-look")["files_read"] == 4
    stored = watcher.stored()
    connect_again(watcher, folder_id)
    (watcher.location / "share/ax.stl").unlink()
    watcher.write("share/cx.stl", sliced(), unique="saved meanwhile")

    watcher.work()

    look = watcher.get(f"/{folder_id}/first-look")
    assert (look["state"], look["files_read"], look["files_total"]) == ("waiting", 4, 4)
    paths = {file["path"] for group in look["groups"]["items"] for file in group["files"]}
    assert paths == {f"share/{name}.stl" for name in ("bx", "bx copy", "cx", "dx")}
    # The copies of what is gone or changed are gone too.
    assert watcher.stored() == stored
    assert watcher.get(f"/{folder_id}")["state"] == "first_look"


def test_what_was_read_stays_while_the_share_is_an_empty_folder(watcher: Watcher) -> None:
    watcher.write("share/ax.stl")
    watcher.write("share/bx.stl")
    folder_id = watcher.watch("share")
    watcher.work(rounds=2)
    (watcher.location / "share").rename(watcher.location / ".away")
    (watcher.location / "share").mkdir()
    watcher.work(rounds=3)

    assert watcher.get(f"/{folder_id}")["state"] == "offline"
    assert watcher.get(f"/{folder_id}/first-look")["files_read"] == 1

    (watcher.location / "share").rmdir()
    (watcher.location / ".away").rename(watcher.location / "share")
    watcher.work()
    assert watcher.get(f"/{folder_id}/first-look")["ready_to_add"] == 2


# --- The answers of "What are these files?" -------------------------------------------------------


def test_the_answers_stay_with_files_that_still_need_the_owner(watcher: Watcher) -> None:
    watcher.write("share/hook-left.stl")
    watcher.write("share/hook-right.stl")
    watcher.write("share/vase.stl")
    folder_id = watcher.watch("share")
    watcher.work()
    files = [
        {"path": "share/hook-left.stl", "role": "part", "part_name": "Left"},
        {"path": "share/hook-right.stl", "role": "part", "part_name": "Right"},
    ]
    watcher.choose(folder_id, {"key": watcher.groups(folder_id)["Hook"]["key"], "files": files})
    watcher.add(folder_id)

    new = {one["file_name"]: one for one in watcher.get(f"/{folder_id}/new-files")["items"]}
    answers = {name: one["first_look"] for name, one in new.items()}
    assert answers == {
        f"hook-{side.lower()}.stl": {
            "group": "Hook",
            "role": "part",
            "part_name": side,
            "revision_number": None,
        }
        for side in ("Left", "Right")
    }


def test_a_group_with_one_shape_is_one_import_with_its_answers(watcher: Watcher) -> None:
    watcher.write("share/clip.stl")
    watcher.write("share/clip.gcode", sliced())
    watcher.write("share/clip (1).gcode", sliced("7.10"))
    folder_id = watcher.watch("share")
    watcher.work()
    files = [
        {"path": "share/clip.stl", "role": "part"},
        {"path": "share/clip.gcode", "role": "figures"},
        {"path": "share/clip (1).gcode", "role": "goes_along"},
    ]
    watcher.choose(folder_id, {"key": watcher.groups(folder_id)["Clip"]["key"], "files": files})
    watcher.not_now(folder_id)

    [clip] = watcher.get(f"/{folder_id}/new-files")["items"]
    page = watcher.incoming.get(clip["import_id"])
    names = {one["id"]: one["file_name"] for one in page["goes_with"]}
    assert clip["file_name"] == "clip.stl"
    assert set(names.values()) == {"clip.gcode", "clip (1).gcode"}
    [aside] = page["draft"]["files"]
    assert (names[aside["import_id"]], aside["role"]) == ("clip (1).gcode", "leave_out")


def test_the_revision_in_use_stays_chosen(watcher: Watcher) -> None:
    watcher.write("share/clip.stl")
    watcher.write("share/clip-2.stl")
    folder_id = watcher.watch("share")
    watcher.work()
    files = [
        {"path": "share/clip.stl", "role": "revision_in_use", "revision_number": 1},
        {"path": "share/clip-2.stl", "role": "revision", "revision_number": 2},
    ]
    watcher.choose(folder_id, {"key": watcher.groups(folder_id)["Clip"]["key"], "files": files})
    watcher.not_now(folder_id)

    use_now = {}

    for one in watcher.get(f"/{folder_id}/new-files")["items"]:
        assert one["first_look"]["group"] == "Clip"
        page = watcher.incoming.get(one["import_id"])
        use_now[one["file_name"]] = page["draft"]["revision"]["use_now"]

    assert use_now == {"clip.stl": True, "clip-2.stl": False}
