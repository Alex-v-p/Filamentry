"""Names that show nothing are refused everywhere, and an old one never blocks a print (I424)."""

import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.core.text import visible_text
from filamentry.imports import service as imports
from filamentry.imports.contracts import NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewPart, NewRevision
from tests.test_imports_support import (
    Importer,
    fake_reader,
    importer,
    library_notes,
    plate,
    project,
)
from tests.test_printer_fixes_support import confirm, log_print

__all__ = ["fake_reader", "importer", "library_notes"]

ZERO_WIDTH_SPACE = "\u200b"
NO_BREAK_SPACE = "\u00a0"
HANGUL_FILLER = "\u3164"
EMPTY_BRAILLE = "\u2800"
VARIATION_SELECTOR = "\ufe0f"

INVISIBLE_NAMES = ["", "   ", ZERO_WIDTH_SPACE, f" {NO_BREAK_SPACE}{ZERO_WIDTH_SPACE}\t"]


@pytest.mark.parametrize(
    "value",
    [
        None,
        *INVISIBLE_NAMES,
        HANGUL_FILLER,
        EMPTY_BRAILLE,
        VARIATION_SELECTOR,
        "\u2060\ufeff\u202e",
        "\x00",
    ],
)
def test_text_without_a_visible_character_is_no_text(value: str | None) -> None:
    assert visible_text(value) is None


# Two emoji newer than Python's Unicode tables, and a private-use character.
@pytest.mark.parametrize(
    "value",
    [
        "Hood",
        "7",
        "-",
        "零件",
        "👩\u200d🔧",
        "ab",
        "\U0001fae9",
        "\U0001faea",
        "\U0001f6d8",
        "\uf8ff",
    ],
)
def test_visible_text_stays_as_typed_without_the_spaces_around_it(value: str) -> None:
    assert visible_text(f"  {value}\n") == value


def _model_with_two_parts(factory: sessionmaker[Session]) -> tuple[UUID, UUID]:
    """(model, a revision of one of its parts)."""
    with unit_of_work(factory) as session:
        created = library.create_model(session, OWNER, NewModel("W1R enclosure"))
        library.rename_part(session, OWNER, created.part_id, "Rail")
        library.add_part(session, OWNER, NewPart(created.model_id, "Hood"))
        revision_id = library.add_revision(session, OWNER, NewRevision(created.part_id, "a"))

        return created.model_id, revision_id


@pytest.mark.postgres
@pytest.mark.parametrize("name", INVISIBLE_NAMES)
def test_a_plate_needs_a_name_that_shows(
    client: TestClient, session_factory: sessionmaker[Session], name: str
) -> None:
    model_id, _ = _model_with_two_parts(session_factory)

    refused = client.post("/api/v1/imports/plates", json={"model_id": str(model_id), "name": name})

    assert refused.status_code == 422
    assert client.get(f"/api/v1/imports/models/{model_id}/plates").json()["plates"] == []


@pytest.mark.postgres
def test_a_plate_keeps_its_name_without_the_spaces_around_it(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    model_id, _ = _model_with_two_parts(session_factory)
    body = {"model_id": str(model_id), "name": "  Rails ", "slicer_plate_id": " "}

    created = client.post("/api/v1/imports/plates", json=body)

    assert created.status_code == 201
    assert (created.json()["name"], created.json()["slicer_plate_id"]) == ("Rails", "1")


@pytest.mark.postgres
@pytest.mark.parametrize("name", ["  ", ZERO_WIDTH_SPACE])
def test_a_print_of_a_plate_that_was_saved_without_a_visible_name_can_be_confirmed(
    client: TestClient, session_factory: sessionmaker[Session], name: str
) -> None:
    model_id, revision_id = _model_with_two_parts(session_factory)

    with unit_of_work(session_factory) as session:
        new = NewPlate(model_id, name, (PlateContent(revision_id, 1),), slicer_plate_id="3")
        plate_id = imports.create_plate(session, OWNER, new)

    attempt = log_print(client, plate_id=str(plate_id))
    confirmed = confirm(client, attempt, outcome="failed")

    assert confirmed.status_code == 200, confirmed.text
    newest = client.get("/api/v1/activity").json()["items"][0]
    assert "plate 3" in newest["summary"]


@pytest.mark.postgres
def test_a_spool_needs_a_label_and_a_material_that_show(client: TestClient) -> None:
    spool = {"label": "Black", "material": "PLA"}

    for field in spool:
        body = {**spool, field: ZERO_WIDTH_SPACE}
        assert client.post("/api/v1/spools", json=body).status_code == 422, field

    saved = client.post("/api/v1/spools", json={**spool, "brand": ZERO_WIDTH_SPACE})
    assert saved.status_code == 201
    assert saved.json()["brand"] is None


@pytest.mark.postgres
def test_a_print_without_a_plate_needs_a_name_that_shows(client: TestClient) -> None:
    refused = client.post(
        "/api/v1/printer/attempts",
        json={"status": "finished", "name": ZERO_WIDTH_SPACE},
        headers={"Idempotency-Key": str(uuid4())},
    )

    assert refused.status_code == 422


@pytest.mark.postgres
def test_a_new_model_from_an_upload_needs_a_name_that_shows(
    client: TestClient, importer: Importer
) -> None:
    def upload(**form: str) -> Any:
        return client.post(
            "/api/v1/imports/uploads",
            files=[("files", ("comb.3mf", b"comb"))],
            data={"target": "new_model", **form},
        )

    assert upload(new_model_name=ZERO_WIDTH_SPACE).status_code == 422
    # Left empty, the file gives the name.
    assert upload(new_model_name="").status_code == 201


@pytest.mark.postgres
def test_a_file_that_names_nothing_visible_gets_usable_names(
    client: TestClient, importer: Importer
) -> None:
    parsed = project(plate("4", ZERO_WIDTH_SPACE, grams="5"), metadata={"title": ZERO_WIDTH_SPACE})
    record = importer.one("comb.3mf", b"comb", parsed)

    model = client.get(f"/api/v1/library/models/{record.model_id}").json()
    plates = client.get(f"/api/v1/imports/models/{record.model_id}/plates").json()["plates"]

    assert model["name"] == "comb"
    assert [item["name"] for item in plates] == ["Plate 4"]


UNSTORABLE_NAMES = ["A\x00B", "A\ud800"]


def _post_escaped(client: TestClient, path: str, body: dict[str, Any]) -> Any:
    """Sent as JSON escapes: half of a character pair has no bytes of its own."""
    headers = {"Content-Type": "application/json", "Idempotency-Key": str(uuid4())}

    return client.post(path, content=json.dumps(body), headers=headers)


@pytest.mark.postgres
@pytest.mark.parametrize("name", UNSTORABLE_NAMES)
def test_a_typed_text_that_cannot_be_stored_is_refused(
    client: TestClient, session_factory: sessionmaker[Session], name: str
) -> None:
    model_id, _ = _model_with_two_parts(session_factory)
    spool = {"label": "Black", "material": "PLA"}
    plate_body = {"model_id": str(model_id), "name": "Rails"}
    requests = [
        ("/api/v1/imports/plates", {**plate_body, "name": name}),
        ("/api/v1/imports/plates", {**plate_body, "slicer_plate_id": name}),
        ("/api/v1/spools", {**spool, "label": name}),
        ("/api/v1/spools", {**spool, "brand": name}),
        ("/api/v1/printer/attempts", {"status": "finished", "name": name}),
        ("/api/v1/printer/attempts", {"status": "finished", "name": "Rail", "notes": name}),
    ]

    for path, body in requests:
        refused = _post_escaped(client, path, body)
        assert refused.status_code == 422, (path, body, refused.text)
