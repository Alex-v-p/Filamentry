"""The first look at a watched folder, from choosing it to the models it adds (F20, C27)."""

import pytest
from sqlalchemy import delete, select

from filamentry.core.jobs import Job
from filamentry.core.settings import get_settings
from filamentry.imports.folders import checking
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.library import service as library
from filamentry.library.models import FileHold, ModelFile, Revision
from tests.test_imports_folders_support import (
    Watcher,
    fake_reader,
    incoming,
    one_shape,
    sliced,
    watcher,
)

__all__ = ["fake_reader", "incoming", "watcher"]

pytestmark = pytest.mark.postgres


def test_clear_models_are_added_and_the_others_wait(watcher: Watcher) -> None:
    watcher.write("share/grommet.stl")
    watcher.write("share/vase.stl")
    watcher.write("share/vase.txt")
    watcher.write("share/hook-left.stl")
    watcher.write("share/hook-right.stl")
    watcher.write("share/setup.exe")
    before = watcher.snapshot()

    folder_id = watcher.watch("share")
    assert watcher.get(f"/{folder_id}")["first_look"] == "reading"
    watcher.work()

    look = watcher.get(f"/{folder_id}/first-look")
    assert (look["state"], look["files_read"], look["files_total"]) == ("waiting", 5, 5)
    assert (look["ready_to_add"], look["other_files"]) == (2, 1)
    assert watcher.groups(folder_id)["Hook"]["standing"] == "needs_you"
    # Nothing joins the library, and nothing stands in "All imports", before the owner says so.
    assert (watcher.models(), watcher.imports()) == ([], 0)

    watcher.add(folder_id)

    look = watcher.get(f"/{folder_id}/first-look")
    folder = watcher.get(f"/{folder_id}")
    assert watcher.models() == ["Grommet", "Vase"]
    assert (look["state"], look["models_to_add"], look["models_added"]) == ("done", 2, 2)
    assert (folder["state"], folder["models"], folder["new_files"]) == ("available", 2, 2)
    assert watcher.paths(folder_id, "new-files") == ["share/hook-left.stl", "share/hook-right.stl"]
    assert folder["next_check_at"] is not None
    assert watcher.snapshot() == before

    imports = watcher.imports()
    watcher.check(folder_id, times=3)
    assert (watcher.imports(), watcher.models()) == (imports, ["Grommet", "Vase"])


def test_versions_become_revisions_with_the_chosen_one_in_use(watcher: Watcher) -> None:
    watcher.write("share/knob.stl")
    watcher.write("share/knob-v2.stl")
    watcher.write("share/knob-v2.gcode", sliced())
    folder_id = watcher.added("share")

    with watcher.factory() as session:
        [model_id] = {
            one for one in session.scalars(select(ImportRecord.model_id)) if one is not None
        }
        [part] = library.parts_of(session, model_id)
        in_use = session.scalars(
            select(ModelFile.display_name).where(
                ModelFile.revision_id == (part.best_revision and part.best_revision.revision_id)
            )
        ).all()
        assert len(session.scalars(select(Revision)).all()) == 2

    assert "knob-v2.stl" in in_use
    assert watcher.get(f"/{folder_id}")["new_files"] == 0


def test_the_answers_of_the_owner_decide(watcher: Watcher) -> None:
    watcher.write("share/clip.stl")
    watcher.write("share/clip-2.stl")
    watcher.write("share/lid.stl")
    folder_id = watcher.watch("share")
    watcher.work()
    clip = watcher.groups(folder_id)["Clip"]
    files = [{"path": file["path"], "role": "separate"} for file in clip["files"]]

    watcher.choose(folder_id, {"key": clip["key"], "files": files}, collection="Workshop")
    watcher.choose(folder_id, {"key": watcher.groups(folder_id)["Lid"]["key"], "is_ticked": False})
    look = watcher.get(f"/{folder_id}/first-look")

    assert (look["ready_to_add"], look["collection"]) == (2, "Workshop")

    watcher.add(folder_id)

    assert watcher.models() == ["Clip", "Clip 2"]
    [lid] = watcher.get(f"/{folder_id}/left-out")["items"]
    assert (lid["path"], lid["reason"]) == ("share/lid.stl", "unticked")
    assert watcher.get(f"/{folder_id}")["collection"] == "Workshop"


def test_not_now_keeps_everything_waiting(watcher: Watcher) -> None:
    watcher.write("share/grommet.stl")
    folder_id = watcher.watch("share")
    watcher.work()
    watcher.not_now(folder_id)

    assert watcher.models() == []
    assert watcher.paths(folder_id, "new-files") == ["share/grommet.stl"]
    assert watcher.get(f"/{folder_id}")["state"] == "available"


def test_an_old_page_changes_nothing(watcher: Watcher) -> None:
    watcher.write("share/grommet.stl")
    folder_id = watcher.watch("share")
    watcher.work()
    version = watcher.get(f"/{folder_id}/first-look")["version"]
    watcher.choose(folder_id, collection="Workshop")
    late = {"version": version, "collection": "Other"}

    assert watcher.send("PATCH", f"/{folder_id}/first-look", late).status_code == 409


def test_cancel_drops_the_folder_and_its_copies(watcher: Watcher) -> None:
    watcher.write("share/grommet.stl")
    before = watcher.snapshot()
    folder_id = watcher.watch("share")
    # Read, and then as if another file was still to be read.
    watcher.work()
    assert watcher.send("DELETE", f"/{folder_id}/first-look").status_code == 409
    assert watcher.stored() == 1

    watcher.send("DELETE", f"/{folder_id}", status=204)

    assert watcher.get() == []
    assert (watcher.stored(), watcher.count(FileHold), watcher.count(WatchedFile)) == (0, 0, 0)
    assert watcher.snapshot() == before

    again = watcher.watch("share")
    watcher.send("DELETE", f"/{again}/first-look", status=204)
    watcher.work()
    assert (watcher.get(), watcher.stored()) == ([], 0)


def test_a_file_that_can_not_be_taken_in_is_told_once(
    watcher: Watcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    watcher.write("share/grommet.stl")
    (watcher.location / "share/empty.stl").write_bytes(b"")
    (watcher.location / "share/cut.stl").write_bytes(b"solid cut\nfacet normal 0 0 1\n")
    (watcher.location / "share/big.stl").write_bytes(b"x" * 5000)
    monkeypatch.setenv("FILAMENTRY_MAX_UPLOAD_BYTES", "4000")
    get_settings.cache_clear()

    folder_id = watcher.added("share")
    watcher.check(folder_id, times=3)
    turned_down = watcher.incoming.client.get(
        "/api/v1/imports/files", params={"status": "turned_down"}
    ).json()["items"]

    assert {one["file_name"]: one["reason_code"] for one in turned_down} == {
        "empty.stl": "empty_file",
        "cut.stl": "cut_off_stl",
        "big.stl": "file_too_large",
    }
    assert {one["folder_id"] for one in turned_down} == {folder_id}
    assert len(watcher.get(f"/{folder_id}/left-out")["items"]) == 3

    # The limit is raised: the file that fits now is a new file. Its content is no STL.
    watcher.write("share/big.stl", one_shape("big"), unique="b" * 2000)
    monkeypatch.setenv("FILAMENTRY_MAX_UPLOAD_BYTES", "9000")
    get_settings.cache_clear()
    watcher.check(folder_id, times=2)

    assert watcher.paths(folder_id, "new-files") == ["share/big.stl"]


def test_a_shape_that_the_library_has_is_asked_about(watcher: Watcher) -> None:
    watcher.incoming.new_model("rail.stl", one_shape("rail"))
    watcher.write("share/other.stl", one_shape("rail"))
    folder_id = watcher.watch("share")
    watcher.work()

    assert watcher.groups(folder_id)["Other"]["reasons"] == ["known_model"]


def test_known_bytes_are_only_listed(watcher: Watcher) -> None:
    watcher.incoming.new_model("rail.stl", one_shape("rail"))
    place = watcher.write("share/rail.stl")
    place.write_bytes(watcher.incoming.contents["rail.stl"])
    folder_id = watcher.watch("share")
    watcher.work()
    look = watcher.get(f"/{folder_id}/first-look")

    assert look["ready_to_add"] == 0
    assert [one["standing"] for one in look["groups"]["items"]] == ["already_here"]
    watcher.not_now(folder_id)
    [known] = watcher.get(f"/{folder_id}/known-files")["items"]
    assert known["model_id"] is not None
    assert watcher.paths(folder_id, "new-files") == []


def test_the_copy_that_was_read_is_added_and_the_change_is_an_import(watcher: Watcher) -> None:
    watcher.write("share/knob.stl")
    gone = watcher.write("share/lamp.stl")
    folder_id = watcher.watch("share")
    watcher.work()
    watcher.write("share/knob.stl", unique="changed since")
    gone.unlink()
    watcher.add(folder_id)

    assert watcher.models() == ["Knob", "Lamp"]

    watcher.check(folder_id, times=2)
    assert watcher.paths(folder_id, "new-files") == ["share/knob.stl"]
    assert watcher.paths(folder_id, "missing") == ["share/lamp.stl"]


def test_a_folder_that_goes_away_while_it_is_read_is_read_when_it_is_back(
    watcher: Watcher,
) -> None:
    watcher.write("share/knob.stl")
    folder_id = watcher.watch("share")
    (watcher.location / "share").rename(watcher.location / ".away")

    with pytest.raises(AssertionError, match="never got to the end"):
        watcher.work()

    assert watcher.get(f"/{folder_id}")["state"] == "offline"

    (watcher.location / ".away").rename(watcher.location / "share")
    watcher.work()
    assert watcher.get(f"/{folder_id}/first-look")["ready_to_add"] == 1


def test_a_lost_job_is_started_again(watcher: Watcher) -> None:
    watcher.write("share/knob.stl")
    folder_id = watcher.watch("share")

    with watcher.factory() as session, session.begin():
        session.execute(delete(Job))

    checking.check_due_folders(watcher.factory, wait=lambda: None)
    watcher.work()

    assert watcher.get(f"/{folder_id}/first-look")["ready_to_add"] == 1
