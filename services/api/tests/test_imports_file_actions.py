"""Moving, renaming and removing a file on the page of a model, and taking that back (D2)."""

from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from filamentry.activity.contracts import OWNER
from filamentry.imports.contracts import EstimateState
from filamentry.imports.models import WatchedFile
from filamentry.library import service as library
from filamentry.library.contracts import NewRevision
from filamentry.library.models import ModelFile
from filamentry.library.schemas_page import LibraryFileRow
from tests.test_imports_figures_story import Story, gcode, on, story, three_mf
from tests.test_imports_support import fake_reader, importer, library_notes

__all__ = ["fake_reader", "importer", "library_notes", "story"]

pytestmark = pytest.mark.postgres

API = "/api/v1/imports"


def url(story: Story, name: str) -> str:
    return f"{API}/models/{story.model_id}/files/{story.files[name].model_file_id}"


def file_row(story: Story, name: str) -> LibraryFileRow | None:
    rows: list[LibraryFileRow] = story.do(library.files_of_page, story.model_id)

    return next((one for one in rows if one.id == story.files[name].model_file_id), None)


def undo(client: TestClient, event_id: str) -> str:
    response = client.post(f"{API}/figure-events/{event_id}/undo")
    assert response.status_code == 200, response.text
    undone: str = response.json()["event_id"]

    return undone


def state_now(story: Story) -> tuple[EstimateState | None, str | None]:
    return story.state, story.in_use


def older_revision(story: Story) -> UUID:
    [part] = story.do(library.parts_of, story.model_id)
    revision_id: UUID = story.do(
        library.add_revision, OWNER, NewRevision(part.part_id, "older", use_now=False)
    )

    return revision_id


def test_a_moved_gcode_loses_its_tick_and_undo_brings_it_back(
    client: TestClient, story: Story
) -> None:
    """C49."""
    story.file("sleeve-b.3mf", three_mf(saved=on(10)))
    story.file("sleeve-b.gcode", gcode("12.6", sliced=on(11)))
    story.tick("sleeve-b.gcode")
    here, other = story.revision, older_revision(story)
    row = file_row(story, "sleeve-b.gcode")
    assert row is not None
    assert row.revision_id == here
    assert state_now(story) == (EstimateState.CURRENT, "sleeve-b.gcode")

    key = {"Idempotency-Key": str(uuid4())}
    target = {"revision_id": str(other)}
    moved = [
        client.put(f"{url(story, 'sleeve-b.gcode')}/revision", json=target, headers=key)
        for _ in range(2)
    ]
    assert [one.status_code for one in moved] == [200, 200], moved[0].text
    assert moved[0].json() == moved[1].json()
    row = file_row(story, "sleeve-b.gcode")
    assert row is not None
    assert row.revision_id == other
    assert state_now(story)[0] is not EstimateState.CURRENT

    undone = undo(client, moved[0].json()["event_id"])
    row = file_row(story, "sleeve-b.gcode")
    assert row is not None
    assert row.revision_id == here
    assert state_now(story) == (EstimateState.CURRENT, "sleeve-b.gcode")

    # And the undo of the undo.
    undo(client, undone)
    row = file_row(story, "sleeve-b.gcode")
    assert row is not None
    assert row.revision_id == other
    assert state_now(story)[0] is not EstimateState.CURRENT


def test_removing_the_project_keeps_the_figures(client: TestClient, story: Story) -> None:
    """C50: the note to slice says which project was deleted."""
    story.file("sleeve-b.3mf", three_mf(saved=on(13), grams="13.1"))
    removed = client.delete(url(story, "sleeve-b.3mf"))

    assert removed.status_code == 200, removed.text
    assert removed.json()["event_id"] is None
    assert [one["state"] for one in removed.json()["plates"]] == ["current"]
    assert file_row(story, "sleeve-b.3mf") is None
    assert story.state is EstimateState.CURRENT
    assert story.plate.slice_first is not None
    assert story.plate.slice_first.gone_file_id == story.files["sleeve-b.3mf"].model_file_id
    assert client.delete(url(story, "sleeve-b.3mf")).status_code == 404


def test_deleting_the_current_project_blocks_undo_of_its_takeover(
    client: TestClient, story: Story
) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="20", infill="15"))
    story.file("b.3mf", three_mf(saved=on(15), grams="30", infill="25"))
    takeover = story.last_entry("plate.project_replaced")

    removed = client.delete(url(story, "b.3mf"))
    assert removed.status_code == 200, removed.text
    project = story.plate.project
    assert project is not None
    assert project.gone == "deleted"
    assert story.state_of("a.3mf") is EstimateState.OLD

    undo_url = f"/api/v1/activity/{takeover}/undo"
    refusals = [
        client.get(undo_url),
        client.post(undo_url, headers={"Idempotency-Key": str(uuid4())}),
    ]

    for refused in refusals:
        assert refused.status_code == 409, refused.text
        assert refused.json()["context"]["reason"] == "changed_since"
        assert refused.json()["context"]["by_event_id"] == str(story.last_entry("file.deleted"))

    assert story.plate.project == project


def _watch(story: Story, name: str) -> None:
    """As if it came from the watched folder."""
    file_id = story.files[name].model_file_id

    with story.factory() as session, session.begin():
        session.execute(
            update(ModelFile).where(ModelFile.id == file_id).values(watched_path=f"parts/{name}")
        )
        now = story.files[name].created_at
        session.add(
            WatchedFile(
                path=f"parts/{name}",
                size_bytes=1,
                mtime_ns=1,
                unchanged_since=now,
                state="imported",
                model_id=story.model_id,
                model_file_id=file_id,
            )
        )


def _watched_state(story: Story) -> Any:
    with story.factory() as session:
        return session.query(WatchedFile.state).scalar()


def test_a_file_of_a_folder_is_only_forgotten(
    client: TestClient, story: Story, tmp_path: Path
) -> None:
    story.file("sleeve-b.3mf", three_mf(saved=on(13), grams="13.1"))
    _watch(story, "sleeve-b.3mf")
    renamed = client.put(f"{url(story, 'sleeve-b.3mf')}/name", json={"name": "x.3mf"})
    assert (renamed.status_code, renamed.json()["code"]) == (409, "in_watched_folder")

    forgotten = client.delete(url(story, "sleeve-b.3mf"))
    assert forgotten.status_code == 200, forgotten.text
    assert file_row(story, "sleeve-b.3mf") is None
    assert (story.state, _watched_state(story)) == (EstimateState.CURRENT, "forgotten")

    undo(client, forgotten.json()["event_id"])
    row = file_row(story, "sleeve-b.3mf")
    assert row is not None
    assert row.watched_path == "parts/sleeve-b.3mf"
    assert _watched_state(story) == "imported"
    assert story.plate.project is not None
    assert story.plate.project.gone is None


def test_a_new_name_changes_no_figures(client: TestClient, story: Story) -> None:
    story.file("sleeve-b.3mf", three_mf(saved=on(13), grams="13.1"))
    before = story.sets
    renamed = client.put(f"{url(story, 'sleeve-b.3mf')}/name", json={"name": "sleeve.3mf"})

    assert renamed.status_code == 200, renamed.text
    row = file_row(story, "sleeve-b.3mf")
    assert row is not None
    assert (row.name, story.sets) == ("sleeve.3mf", before)
    undone = client.post(f"/api/v1/library/undo/{renamed.json()['event_id']}")
    assert undone.status_code == 200, undone.text
    wrong = client.put(f"{url(story, 'sleeve-b.3mf')}/name", json={"name": "a/b.3mf"})
    assert wrong.status_code == 422


def test_a_file_only_moves_within_its_model(client: TestClient, story: Story) -> None:
    story.file("sleeve-b.3mf", three_mf(saved=on(13)))
    target = {"revision_id": str(uuid4())}

    assert client.put(f"{url(story, 'sleeve-b.3mf')}/revision", json=target).status_code == 404
