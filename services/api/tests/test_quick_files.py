"""Quick intake receipts, replay, and batch reversal over HTTP. Originals are synthetic."""

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from filamentry.core.settings import get_settings
from filamentry.imports import watched
from tests.test_imports_folders_support import (
    Watcher,
    fake_reader,
    incoming,
    watcher,
)
from tests.test_imports_folders_support import sliced as gcode_facts

__all__ = ["fake_reader", "incoming", "watcher"]

pytestmark = pytest.mark.postgres

IMPORTS = "/api/v1/imports"
LIBRARY = "/api/v1/library"


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


def hand_in(
    client: TestClient, drop: UUID, item: UUID, count: int, name: str, data: bytes, **extra: str
) -> Response:
    response: Response = client.post(
        f"{IMPORTS}/uploads/files",
        headers=key(),
        files={"file": (name, data)},
        data={"drop_id": str(drop), "item_id": str(item), "expected_count": count, **extra},
    )
    return response


def finish(client: TestClient, drop: UUID, items: list[UUID]) -> Response:
    response: Response = client.post(
        f"{IMPORTS}/drops/{drop}/finish",
        headers=key(),
        json={"item_ids": [str(item) for item in items]},
    )
    return response


def test_original_is_in_library_before_worker_reads_it(client: TestClient) -> None:
    drop, item = uuid4(), uuid4()
    response = hand_in(client, drop, item, 1, "synthetic.gcode", b"G1 X1")
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt["stored"] and receipt["file_id"] and receipt["entry_id"]
    assert client.get(f"{LIBRARY}/models/{receipt['entry_id']}").status_code == 200
    assert finish(client, drop, [item]).json()["saved"] == 1
    assert client.get(f"{IMPORTS}/drops/{drop}").json()["review"] == 0


@pytest.mark.parametrize("count", [1, 101, 300])
def test_drop_counts_every_member_including_refusal_after_first_200(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    monkeypatch.setenv("FILAMENTRY_MAX_UPLOAD_BYTES", "16")
    get_settings.cache_clear()
    drop = uuid4()
    ids = [uuid4() for _ in range(count)]
    refusals = {0: b""}

    if count > 200:
        refusals[200] = b"x" * 17

    for index, item in enumerate(ids):
        response = hand_in(
            client, drop, item, count, f"Note {index}.txt", refusals.get(index, b"example")
        )
        assert response.status_code == 201, response.text
        assert response.json()["stored"] == (index not in refusals)
        if index in refusals:
            assert response.json()["reason"]

    observed = finish(client, drop, ids)
    assert observed.status_code == 200, observed.text
    result = observed.json()
    assert (result["saved"], result["refused"], result["pending"], result["review"]) == (
        count - len(refusals),
        len(refusals),
        0,
        0,
    )
    get_settings.cache_clear()


def test_replay_different_key_keeps_identity_and_seal_refuses_a_late_member(
    client: TestClient,
) -> None:
    drop, first, second = uuid4(), uuid4(), uuid4()
    received = hand_in(client, drop, first, 2, "first.txt", b"first").json()
    assert hand_in(client, drop, first, 2, "first.txt", b"first").json() == received
    assert hand_in(client, drop, first, 2, "first.txt", b"changed").status_code == 409
    assert finish(client, drop, [first]).status_code == 409
    assert finish(client, drop, [first, second]).status_code == 409
    assert hand_in(client, drop, second, 2, "second.txt", b"second").status_code == 201
    assert finish(client, drop, [first, second]).status_code == 200
    assert hand_in(client, drop, uuid4(), 2, "third.txt", b"third").status_code == 409


def test_unsafe_relative_path_is_refused_with_a_field(client: TestClient) -> None:
    response = hand_in(
        client, uuid4(), uuid4(), 1, "file.txt", b"test", relative_path="../file.txt"
    )
    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "relative_path"


def test_undo_preserves_another_drop_with_the_same_bytes(client: TestClient) -> None:
    first_drop, second_drop, first, second = uuid4(), uuid4(), uuid4(), uuid4()
    original = hand_in(client, first_drop, first, 1, "first.txt", b"shared").json()
    copy = hand_in(client, second_drop, second, 1, "second.txt", b"shared").json()
    batch = finish(client, second_drop, [second]).json()
    undo_url = f"{IMPORTS}/drops/{second_drop}/undo"

    assert client.post(undo_url, headers=key(), json={"basis": "old"}).status_code == 409
    assert client.post(undo_url, headers=key(), json={"basis": batch["basis"]}).status_code == 200
    assert client.get(f"{LIBRARY}/models/{original['entry_id']}").json()["archived"] is False
    assert client.get(f"{LIBRARY}/models/{copy['entry_id']}").json()["archived"] is True


@pytest.mark.parametrize(
    ("url", "title"),
    [
        ("https://example.invalid/models/headset-stand", "Headset stand"),
        ("https://example.invalid", "example.invalid"),
    ],
)
def test_a_link_needs_no_name_and_exact_duplicates_can_be_kept_apart(
    client: TestClient, url: str, title: str
) -> None:
    models = f"{LIBRARY}/models"
    first = client.post(models, headers=key(), json={"source_url": url})
    assert first.status_code == 201, first.text
    result = first.json()
    assert result["model_name"] == title

    repeat = client.post(models, headers=key(), json={"source_url": url}).json()
    assert repeat["already_saved"]
    assert repeat["model_id"] == result["model_id"]
    separate = client.post(
        models, headers=key(), json={"source_url": url, "keep_separate": True}
    ).json()
    assert separate["model_id"] != result["model_id"]


@pytest.mark.parametrize("url", ["http://", "ftp://example.invalid", "https://name@site.invalid"])
def test_bad_address_has_a_field_issue(client: TestClient, url: str) -> None:
    response = client.post(f"{LIBRARY}/models", headers=key(), json={"source_url": url})
    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "source_url"


def test_folder_root_is_explicit_and_keeps_inner_watches(watcher: Watcher) -> None:
    watcher.write("clip.stl")
    watcher.write("sub/inner.stl")
    inner = watcher.watch("sub", automatic=True)
    refused = watcher.send("POST", "", {"path": ".", "automatic": True}, 404).json()
    assert refused["code"] == "folder_not_found"
    assert refused["errors"] == [
        {"field": "path", "message": "Choose a folder, or choose Entire model folder."}
    ]

    outer = watcher.watch(".", automatic=True, include_root=True)
    assert watcher.get(f"/{outer}")["first_look"] == "done"
    before = watcher.snapshot()
    watcher.check(outer, times=2)
    assert watcher.models() == ["Clip"]
    assert watcher.get(f"/{inner}")["path"] == "sub"
    assert watcher.snapshot() == before


def test_a_changed_watched_file_does_not_replace_its_saved_original(watcher: Watcher) -> None:
    watcher.write("kit/clip.stl", unique="first")
    folder = watcher.watch("kit", automatic=True)
    watcher.check(folder, times=2)
    assert watcher.models() == ["Clip"]

    watcher.write("kit/clip.stl", unique="second")
    watcher.check(folder, times=2)

    assert watcher.models() == ["Clip", "Clip"]
    assert watcher.stored() == 2

    watcher.check(folder)
    assert watcher.models() == ["Clip", "Clip"]


def test_replaced_disk_waits_before_taking_in_more_files(watcher: Watcher) -> None:
    watcher.write("kit/old.stl")
    folder = watcher.watch("kit", automatic=True)
    watcher.check(folder, times=2)
    (watcher.location / "kit").rename(watcher.location / "moved")
    watcher.write("kit/new.stl")

    watcher.check(folder, times=2)

    assert watcher.get(f"/{folder}")["state"] == "other_disk"
    assert watcher.models() == ["Old"]


def test_late_gcode_is_associated_only_after_the_drop_is_complete(
    client: TestClient, watcher: Watcher
) -> None:
    drop, shape, sliced = uuid4(), uuid4(), uuid4()
    source = watcher.write("clip.stl")
    gcode = watcher.write("clip.gcode", parsed=gcode_facts())
    shape_receipt = hand_in(client, drop, shape, 2, "clip.stl", source.read_bytes()).json()
    watcher.work()

    model_url = f"{LIBRARY}/models/{shape_receipt['entry_id']}"
    assert model_files(client, model_url) == {"clip.stl"}

    sliced_receipt = hand_in(client, drop, sliced, 2, "clip.gcode", gcode.read_bytes()).json()
    assert finish(client, drop, [shape, sliced]).json()["saved"] == 2
    assert model_files(client, model_url) == {"clip.stl"}

    watcher.work()

    assert model_files(client, model_url) == {"clip.stl", "clip.gcode"}
    assert model_files(client, f"{LIBRARY}/models/{sliced_receipt['entry_id']}") == {"clip.gcode"}


def test_undo_refuses_the_whole_drop_if_an_owner_changed_one_model(client: TestClient) -> None:
    drop, first, second = uuid4(), uuid4(), uuid4()
    earlier = hand_in(client, drop, first, 2, "first.txt", b"first").json()
    edited = hand_in(client, drop, second, 2, "second.txt", b"second").json()
    summary = finish(client, drop, [first, second]).json()
    edit_url = f"{LIBRARY}/models/{edited['entry_id']}"
    detail = client.get(edit_url).json()
    edit = {
        field: detail[field]
        for field in (
            "version",
            "name",
            "description",
            "creator",
            "origin",
            "licence",
            "attribution",
            "notes",
            "aliases",
            "collections",
        )
    }
    assert client.patch(edit_url, headers=key(), json={**edit, "name": "Edited"}).status_code == 200

    undo = client.post(
        f"{IMPORTS}/drops/{drop}/undo", headers=key(), json={"basis": summary["basis"]}
    )
    assert undo.status_code == 409
    assert client.get(f"{LIBRARY}/models/{earlier['entry_id']}").json()["archived"] is False
    assert client.get(edit_url).json()["name"] == "Edited"


def model_files(client: TestClient, url: str) -> set[str]:
    detail = client.get(url).json()
    names = {file["display_name"] for file in detail["files"]}
    for part in detail["parts"]:
        for revision in part["revisions"]:
            names.update(file["display_name"] for file in revision["files"])
    return names


def test_watched_companions_are_linked_after_the_completed_scan(watcher: Watcher) -> None:
    watcher.write("kit/clip.stl")
    watcher.write("kit/clip.gcode", parsed=gcode_facts())
    folder = watcher.watch("kit", automatic=True)

    watcher.check(folder, times=2)

    files = watcher.get(f"/{folder}/known-files")["items"]
    shape = next(row for row in files if row["path"] == "kit/clip.stl")
    url = f"{LIBRARY}/models/{shape['model_id']}"
    assert model_files(watcher.incoming.client, url) == {"clip.stl", "clip.gcode"}


def test_interrupted_scan_keeps_the_files_already_copied(watcher: Watcher) -> None:
    watcher.write("kit/clip.stl")
    watcher.write("kit/holder.stl")
    folder = watcher.watch("kit", automatic=True)
    watcher.check(folder)
    watcher.now += timedelta(minutes=10)

    copied = False

    def stop_after_one() -> None:
        nonlocal copied

        if copied:
            raise watched.CheckEnded

        copied = True

    with pytest.raises(watched.CheckEnded):
        watched.check(watcher.factory, UUID(folder), watcher.now, between_files=stop_after_one)

    assert watcher.models() == ["Clip"]

    watcher.check(folder)

    assert watcher.models() == ["Clip", "Holder"]
