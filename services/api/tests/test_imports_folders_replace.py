""" "Replace": a watched folder around another one takes over what is known of it (B51.26, C15)."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from filamentry.library.models import FileHold
from tests.test_imports_folder_share_support import Share
from tests.test_imports_folders_support import Watcher, fake_reader, incoming, watcher
from tests.test_imports_watched import Folder as WholeLocation

__all__ = ["fake_reader", "incoming", "watcher"]

pytestmark = pytest.mark.postgres


def share_at(
    watcher: Watcher, place: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Share:
    location = cast(WholeLocation, SimpleNamespace(root=watcher.location))

    return Share(location, tmp_path / "away", monkeypatch, place)


def replace_by_share(watcher: Watcher) -> str:
    watcher.write("share/lamp.stl")

    return watcher.added("share")


@pytest.mark.parametrize("was_noticed", [True, False])
def test_an_inner_folder_that_is_out_of_reach_loses_no_file(
    watcher: Watcher, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, was_noticed: bool
) -> None:
    share = share_at(watcher, "share/orca", tmp_path, monkeypatch)
    watcher.write("share/orca/hook.stl")
    watcher.write("share/orca/knob.stl")
    inner_id = watcher.added("share/orca")
    share.unmount()

    if was_noticed:
        watcher.check(inner_id)
        assert watcher.get(f"/{inner_id}")["state"] == "empty"

    outer_id = replace_by_share(watcher)
    watcher.check(outer_id, times=3)

    [folder] = watcher.get()
    assert (folder["id"], folder["state"], folder["models"]) == (outer_id, "part_offline", 3)
    assert folder["missing_files"] == 0
    [question] = folder["questions"]
    assert (question["subfolder"], question["kind"]) == ("orca", "empty")

    share.mount()
    watcher.check(outer_id, times=3)
    [folder] = watcher.get()
    assert (folder["state"], folder["questions"], folder["missing_files"]) == ("available", [], 0)


def test_an_inner_share_that_is_connected_is_known_when_it_goes(
    watcher: Watcher, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    share = share_at(watcher, "share/orca", tmp_path, monkeypatch)
    watcher.write("share/orca/knob.stl")
    watcher.added("share/orca")
    outer_id = replace_by_share(watcher)
    share.unmount()
    watcher.check(outer_id, times=3)

    folder = watcher.get(f"/{outer_id}")
    assert (folder["state"], folder["missing_files"]) == ("part_offline", 0)


def test_a_share_that_waits_inside_the_inner_folder_keeps_waiting(
    watcher: Watcher, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    share = share_at(watcher, "share/orca/nas", tmp_path, monkeypatch)
    watcher.write("share/orca/keep.stl")
    watcher.write("share/orca/nas/knob.stl")
    inner_id = watcher.added("share/orca")
    share.unmount()
    watcher.check(inner_id)
    [before] = watcher.get(f"/{inner_id}")["questions"]

    outer_id = replace_by_share(watcher)
    watcher.check(outer_id, times=3)

    folder = watcher.get(f"/{outer_id}")
    [question] = folder["questions"]
    assert (question["id"], question["subfolder"]) == (before["id"], "orca/nas")
    assert folder["missing_files"] == 0

    yes = {"question_id": question["id"], "answer": "really_empty"}
    watcher.send("POST", f"/{outer_id}/answer", yes, 200)
    watcher.check(outer_id, times=2)
    assert watcher.paths(outer_id, "missing") == ["share/orca/nas/knob.stl"]


def everything_of(watcher: Watcher, folder_id: str) -> dict[str, Any]:
    sections = ("known-files", "left-out", "missing", "new-files")

    return {
        "folder": watcher.get(f"/{folder_id}"),
        **{section: watcher.get(f"/{folder_id}/{section}") for section in sections},
    }


def test_cancel_after_replace_takes_nothing_from_the_inner_folder(watcher: Watcher) -> None:
    gone = watcher.write("share/orca/gone.stl")
    watcher.write("share/orca/knob.stl")
    watcher.write("share/orca/dropped.stl")
    inner_id = watcher.watch("share/orca")
    watcher.work()
    watcher.add(inner_id, "Knob", "Gone")
    gone.unlink()
    watcher.check(inner_id, times=2)
    before = everything_of(watcher, inner_id)
    assert before["folder"]["missing_files"] == before["folder"]["left_out_files"] == 1
    watcher.write("share/lamp.stl")
    watcher.write("share/vase.stl")

    outer_id = watcher.watch("share")
    # The list, and one of the two files.
    watcher.work(rounds=2)
    watcher.send("DELETE", f"/{outer_id}/first-look", status=204)
    watcher.work()

    assert [folder["id"] for folder in watcher.get()] == [inner_id]
    assert everything_of(watcher, inner_id) == before
    watcher.write("share/orca/new.stl")
    watcher.check(inner_id, times=2)
    assert watcher.paths(inner_id, "new-files") == ["share/orca/new.stl"]


def test_a_first_look_that_waits_goes_along_with_its_choices(watcher: Watcher) -> None:
    for name in ("hook-left", "hook-right", "knob", "lid"):
        watcher.write(f"share/orca/{name}.stl")

    inner_id = watcher.watch("share/orca")
    watcher.work()
    groups = watcher.groups(inner_id)
    files = [
        {"path": f"share/orca/hook-{side}.stl", "role": "part", "part_name": side.title()}
        for side in ("left", "right")
    ]
    watcher.choose(
        inner_id,
        {"key": groups["Hook"]["key"], "files": files},
        {"key": groups["Lid"]["key"], "is_ticked": False},
    )

    outer_id = replace_by_share(watcher)
    watcher.check(outer_id, times=2)

    assert [folder["id"] for folder in watcher.get()] == [outer_id]
    assert watcher.models() == ["Lamp"]
    assert watcher.paths(outer_id, "left-out") == ["share/orca/lid.stl"]
    new = {
        one["file_name"]: one["first_look"]
        for one in watcher.get(f"/{outer_id}/new-files")["items"]
    }
    assert set(new) == {"hook-left.stl", "hook-right.stl", "knob.stl"}
    assert (new["hook-left.stl"]["group"], new["hook-left.stl"]["part_name"]) == ("Hook", "Left")
    # Every copy belongs to an import now.
    with watcher.factory() as session:
        holders = {hold.holder_type for hold in session.query(FileHold)}

    assert "first_look" not in holders


def test_a_file_that_was_left_out_of_the_inner_folder_is_not_offered(watcher: Watcher) -> None:
    dropped = watcher.write("share/orca/dropped.stl")
    inner_id = watcher.watch("share/orca")
    watcher.work()
    watcher.choose(
        inner_id, {"key": watcher.groups(inner_id)["Dropped"]["key"], "is_ticked": False}
    )
    watcher.not_now(inner_id)
    (watcher.location / "share/copy.stl").write_bytes(dropped.read_bytes())

    outer_id = watcher.watch("share")
    watcher.work()

    assert watcher.groups(outer_id) == {}
