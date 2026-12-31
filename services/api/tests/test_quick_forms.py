"""Compatibility and field refusals for the quick setup and library forms."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.auth.schemas import SetupRequest
from filamentry.auth.start_choice import StartWith
from filamentry.core.database import unit_of_work
from filamentry.library.models import ModelFile
from tests.test_library_page_support import Sleeve


def test_setup_defaults_to_empty_and_accepts_explicit_demo() -> None:
    credentials = {"setup_token": "synthetic-setup-code", "password": "synthetic-password"}

    assert SetupRequest.model_validate(credentials).start_with is StartWith.EMPTY
    selecting_demo = SetupRequest.model_validate({**credentials, "start_with": "demo"})
    assert selecting_demo.start_with is StartWith.DEMO


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("name", "code", "message"),
    [
        ("a/b.gcode.3mf", "file_name_path", "A name can't contain / or \\."),
        ("a.3mf", "file_extension", "Keep the .gcode.3mf ending."),
        ("a" * 121 + ".gcode.3mf", "file_name_length", "Use at most 120 characters."),
    ],
)
def test_rename_refusal_names_the_field_and_keeps_the_file(
    client: TestClient,
    session_factory: sessionmaker[Session],
    name: str,
    code: str,
    message: str,
) -> None:
    with unit_of_work(session_factory) as session:
        sleeve = Sleeve(session, "a")
        model_id = sleeve.id
        file_id = sleeve.attach("a", "sleeve.gcode.3mf")

    reply = client.put(
        f"/api/v1/imports/models/{model_id}/files/{file_id}/name", json={"name": name}
    )

    assert reply.status_code == 422, reply.text
    assert reply.json()["detail"] == message
    issue = reply.json()["context"]["issues"][0]
    assert (issue["code"], issue["field"], issue["kind"], issue["message"]) == (
        code,
        "name",
        "error",
        message,
    )
    with unit_of_work(session_factory) as session:
        assert session.get_one(ModelFile, file_id).display_name == "sleeve.gcode.3mf"
