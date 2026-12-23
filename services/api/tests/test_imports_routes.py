"""The routes: several files in one upload, repeats, retry and the estimate list."""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.models import ActivityRecord
from filamentry.core.jobs import JobCancelled, JobContext
from filamentry.core.settings import get_settings
from filamentry.imports import pipeline
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.parsing.types import ParseRefused
from tests.test_imports_support import (
    Importer,
    described,
    fake_reader,
    importer,
    into_model,
    library_notes,
    plate,
    project,
)

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

UPLOADS = "/api/v1/imports/uploads"


def upload(client: TestClient, key: str, *files: tuple[str, bytes], **form: str) -> Any:
    response = client.post(
        UPLOADS,
        headers={"Idempotency-Key": key},
        files=[("files", file) for file in files],
        data=form,
    )
    assert response.status_code == 201, response.text

    return response.json()


def test_a_repeated_upload_changes_nothing_and_a_new_one_offers_the_duplicate(
    client: TestClient, importer: Importer
) -> None:
    importer.reader.results[b"model"] = project(plate("1", grams="5", seconds=60))
    files = (("a.3mf", b"model"), ("../notes.txt", b"synthetic notes"))

    first = upload(client, "upload-key-1", *files)
    repeat = upload(client, "upload-key-1", *files)
    importer.run()
    again = upload(client, "upload-key-2", ("a.3mf", b"model"))

    assert [r["id"] for r in repeat["records"]] == [r["id"] for r in first["records"]]
    assert [r["file_name"] for r in first["records"]] == ["a.3mf", "notes.txt"]
    assert again["records"][0]["status"] == "duplicate"
    assert again["records"][0]["duplicate_of_id"] == first["records"][0]["id"]
    assert client.get("/api/v1/imports/records").json()["total"] == 3


def test_parts_are_confirmed_and_corrected_over_http(
    client: TestClient, importer: Importer
) -> None:
    kit = described({"frame": ("frame", "a")}, {"rail*2": ("rail", "b")})
    record = importer.one("kit.3mf", b"kit", kit)
    url = f"/api/v1/imports/records/{record.id}"
    proposal = client.get(url).json()["question"]["parts"]
    frame = {"name": "frame", "object_keys": ["frame"]}

    assert [p["object_keys"] for p in proposal] == [["frame"], ["rail"]]

    answered = client.post(f"{url}/parts", json={"version": record.version, "parts": [frame]})
    linked = client.put(
        f"/api/v1/imports/projects/{record.project_id}/parts",
        json={"parts": [{"name": "rail", "quantity": 2, "object_keys": ["rail"]}]},
    )
    plates = client.get(f"/api/v1/imports/models/{record.model_id}/plates").json()["plates"]

    assert answered.json()["question"] is None
    assert linked.status_code == 204, linked.text
    assert [p["unassigned_objects"] for p in plates] == [[], []]
    assert [p["contents"][0]["copies"] for p in plates] == [1, 2]


def test_too_large_a_file_is_refused_and_the_others_are_taken(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, importer: Importer
) -> None:
    monkeypatch.setenv("FILAMENTRY_MAX_UPLOAD_BYTES", "10")
    get_settings.cache_clear()

    result = upload(client, "upload-key-3", ("big.txt", b"x" * 100), ("small.txt", b"ok"))

    assert [r["file_name"] for r in result["rejected"]] == ["big.txt"]
    assert [r["file_name"] for r in result["records"]] == ["small.txt"]


def test_an_upload_without_a_key_is_refused(client: TestClient) -> None:
    response = client.post(UPLOADS, files=[("files", ("a.txt", b"a"))])

    assert response.status_code == 422


def test_a_failed_import_can_be_tried_again(
    client: TestClient, importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    importer.reader.results[b"later"] = ParseRefused("unreadable", "Couldn't read this file.")
    record_id = upload(client, "upload-key-4", ("a.3mf", b"later"))["records"][0]["id"]
    importer.run()
    assert client.get(f"/api/v1/imports/records/{record_id}").json()["status"] == "failed"

    importer.reader.results[b"later"] = project(plate("1", grams="5"))
    retried = client.post(f"/api/v1/imports/records/{record_id}/retry").json()
    client.post(f"/api/v1/imports/records/{record_id}/retry")
    importer.run()

    assert retried["status"] == "queued"
    record = client.get(f"/api/v1/imports/records/{record_id}").json()
    assert record["status"] == "done"
    assert record["reason"] is None

    with session_factory() as session:
        actions = list(session.scalars(select(ActivityRecord.action)))

    assert actions.count("import.retried") == 1


def test_a_cancelled_job_is_not_recorded_as_a_broken_file(
    client: TestClient, importer: Importer, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stop(_: JobContext) -> None:
        raise JobCancelled

    importer.reader.results[b"model"] = project(plate("1"))
    monkeypatch.setattr(JobContext, "checkpoint", stop)
    record_id = upload(client, "upload-key-5", ("a.3mf", b"model"))["records"][0]["id"]

    importer.run()
    pipeline.fail_abandoned(importer.session_factory)

    record = importer.record(record_id)
    assert record.status == ImportStatus.FAILED
    assert record.model_id is not None


def test_a_manual_estimate_is_added_once_and_listed_beside_the_slicers(
    client: TestClient, importer: Importer
) -> None:
    record = importer.one("a.3mf", b"a", project(plate("1", grams="10", seconds=100)))
    plates_url = f"/api/v1/imports/models/{record.model_id}/plates"
    plate_id = client.get(plates_url).json()["plates"][0]["plate_id"]
    url = f"/api/v1/imports/plates/{plate_id}/estimates"
    headers = {"Idempotency-Key": f"estimate-{uuid4()}"}

    for _ in range(2):
        response = client.post(url, headers=headers, json={"total_grams": "12.5"})
        assert response.status_code == 201

    listed = client.get(url).json()

    assert listed["total"] == 2
    assert [(e["source"], e["current"]) for e in listed["items"]] == [
        ("manual", True),
        ("slicer", False),
    ]
    assert listed["items"][0]["duration_s"] is None


def test_a_duplicate_is_kept_or_cancelled_over_http(client: TestClient, importer: Importer) -> None:
    importer.reader.results[b"model"] = project(plate("1"))
    upload(client, "upload-key-6", ("a.3mf", b"model"))
    importer.run()
    kept = upload(client, "upload-key-7", ("a.3mf", b"model"))["records"][0]["id"]
    dropped = upload(client, "upload-key-8", ("a.3mf", b"model"))["records"][0]["id"]

    for _ in range(2):
        keep = client.post(f"/api/v1/imports/records/{kept}/keep")
        cancel = client.post(f"/api/v1/imports/records/{dropped}/cancel")

        assert (keep.status_code, cancel.json()["status"]) == (200, "cancelled")

    assert keep.json()["status"] == "queued"


def test_a_picture_waits_for_the_choice_about_its_duplicate_model_file(
    client: TestClient, importer: Importer
) -> None:
    importer.reader.results[b"model"] = project(plate("1"))
    first = upload(client, "upload-key-9", ("vase.3mf", b"model"))["records"][0]["id"]
    importer.run()
    batch = upload(
        client, "upload-key-10", ("vase.3mf", b"model"), ("photo.jpg", b"\xff\xd8\xff-synthetic")
    )["records"]
    copy, picture = (record["id"] for record in batch)

    assert batch[1]["model_id"] is None

    client.post(f"/api/v1/imports/records/{copy}/cancel")

    known = importer.record(first).model_id
    assert str(known) == client.get(f"/api/v1/imports/records/{picture}").json()["model_id"]


def test_belongs_to_and_revision_answers_are_applied_once_and_need_the_version(
    client: TestClient, importer: Importer
) -> None:
    first = importer.one("a.3mf", b"a", project(plate("1", objects=["a"])))
    second = importer.one("b.3mf", b"b", project(plate("1", objects=["a"])))
    url = f"/api/v1/imports/records/{second.id}"
    question = client.get(url).json()["question"]

    assert question["candidates"][0]["project_id"] == question["project_id"]

    stale = client.post(f"{url}/belongs-to", json={"version": second.version - 1})
    answer = {"version": second.version, "model_id": str(first.model_id)}
    answered = client.post(f"{url}/belongs-to", json=answer)
    repeated = client.post(f"{url}/belongs-to", json=answer)

    assert stale.status_code == 409
    assert (answered.status_code, repeated.status_code) == (200, 200)
    assert answered.json()["model_id"] == str(first.model_id)

    changed = importer.one(
        "a.3mf",
        b"c",
        project(plate("1", objects=["a"]), shape="shape-2"),
        into_model(first.model_id),
    )
    url = f"/api/v1/imports/records/{changed.id}"
    answer = {
        "version": changed.version,
        "action": "new_revision",
        "part_ids": client.get(url).json()["question"]["part_ids"],
    }

    for _ in range(2):
        response = client.post(f"{url}/revision", json=answer)

        assert response.status_code == 200, response.text
        assert response.json()["question"] is None


def test_a_hand_made_plate_is_created_once_and_its_contents_replaced(
    client: TestClient, importer: Importer
) -> None:
    record = importer.one("a.3mf", b"a", project())
    body = {"model_id": str(record.model_id), "name": "Tray", "total_grams": "4"}
    headers = {"Idempotency-Key": "plate-key-1"}
    created = client.post("/api/v1/imports/plates", headers=headers, json=body)
    repeated = client.post("/api/v1/imports/plates", headers=headers, json=body)
    plate_id = created.json()["plate_id"]
    url = f"/api/v1/imports/plates/{plate_id}/contents"
    contents = [{"revision_id": str(record.revision_id), "copies": 2}]
    change = {"version": created.json()["version"], "contents": contents}

    assert repeated.json()["plate_id"] == plate_id
    assert client.put(url, json=change).json()["contents"][0]["copies"] == 2
    assert client.put(url, json=change).status_code == 200
    assert client.put(url, json={**change, "contents": []}).status_code == 409

    too_long = {**body, "duration_s": 2**31}
    refused = client.post(
        "/api/v1/imports/plates", headers={"Idempotency-Key": "plate-key-2"}, json=too_long
    )

    assert refused.status_code == 422


def test_the_owner_goes_back_to_the_slicers_estimate_over_http(
    client: TestClient, importer: Importer
) -> None:
    record = importer.one("a.3mf", b"a", project(plate("1", grams="10", seconds=100)))
    plates_url = f"/api/v1/imports/models/{record.model_id}/plates"
    (before,) = client.get(plates_url).json()["plates"]
    client.post(
        f"/api/v1/imports/plates/{before['plate_id']}/estimates",
        headers={"Idempotency-Key": "estimate-key-1"},
        json={"total_grams": "12"},
    )

    for _ in range(2):
        response = client.post(f"/api/v1/imports/estimates/{before['estimate_id']}/accept")

        assert response.json()["estimate_id"] == before["estimate_id"]
