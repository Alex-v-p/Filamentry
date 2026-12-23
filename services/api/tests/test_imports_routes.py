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
    fake_library,
    fake_reader,
    importer,
    plate,
    project,
)

__all__ = ["fake_library", "fake_reader", "importer"]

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
    assert linked.status_code == 200, linked.text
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
