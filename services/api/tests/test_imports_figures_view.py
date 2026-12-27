"""The plates of a revision with every set of figures, and what they need together (D2)."""

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from tests.test_imports_figures_story import Story, gcode, on, story, three_mf
from tests.test_imports_support import fake_reader, importer, library_notes

__all__ = ["fake_reader", "importer", "library_notes", "story"]

pytestmark = pytest.mark.postgres

API = "/api/v1/imports"


def plates_of(client: TestClient, revision_id: UUID) -> dict[str, Any]:
    response = client.get(f"{API}/revisions/{revision_id}/plates")
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()

    return found


def test_figures_that_dont_count_stand_beside(client: TestClient, story: Story) -> None:
    """C41: 13.10 g stays, and the .gcode waits for its tick."""
    story.file("sleeve-b.3mf", three_mf(saved=on(10), grams="13.1"))
    story.file("sleeve-b.gcode", gcode("12.6", sliced=on(11)))
    found = plates_of(client, story.revision)
    [plate] = found["plates"]

    assert found["is_in_use"]
    assert (plate["figures"]["total_grams"], plate["figures"]["summary"]["state"]) == (
        "13.1",
        "current",
    )
    assert [(one["total_grams"], one["summary"]["state"]) for one in plate["beside"]] == [
        ("12.6", "not_confirmed")
    ]
    assert (found["total"]["kind"], found["total"]["grams"]) == ("known", "13.1")


def test_old_figures_are_no_total(client: TestClient, story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="13.1", infill="15"))
    story.file("b.3mf", three_mf(saved=on(14), infill="25"))
    found = plates_of(client, story.revision)

    assert found["plates"][0]["figures"]["summary"]["state"] == "old"
    assert found["plates"][0]["figures"]["verdict"]["differences"][0]["row"] == "infill"
    assert (found["total"]["kind"], found["total"]["grams"]) == ("unknown", None)
    assert found["total"]["plates_without_grams"] == 1


def test_another_revision_compares_the_same_plate(client: TestClient, story: Story) -> None:
    """Figures never simply count for a revision that has another shape."""
    story.file("a.3mf", three_mf("round", saved=on(10), grams="13.1"))
    first = story.revision
    story.file("b.3mf", three_mf("square", saved=on(14)))
    second = story.as_new_revision("b.3mf")
    assert first != second

    older = plates_of(client, first)
    assert not older["is_in_use"]
    assert older["plates"][0]["contents"][0]["revision_id"] == str(first)
    assert client.get(f"{API}/revisions/{uuid4()}/plates").status_code == 404


def _model(session: Session) -> tuple[UUID, UUID]:
    made = library.create_model(session, OWNER, NewModel("Two-piece sample"))

    return made.model_id, library.add_revision(session, OWNER, NewRevision(made.part_id, "3"))


def _plate(
    session: Session, model_id: UUID, revision_id: UUID, *grams: str | None, seconds: int = 3600
) -> None:
    colours = ("Black", "White")
    imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=model_id,
            name="Plate",
            contents=(PlateContent(revision_id, 1),),
            channels=tuple(
                ChannelRequirement(
                    number, "PETG", colours[number - 1], None, None if one is None else Decimal(one)
                )
                for number, one in enumerate(grams, start=1)
            ),
            duration_s=seconds,
        ),
    )


def test_a_total_with_an_unknown_part_is_at_least(client: TestClient, session: Session) -> None:
    """C22 and C24."""
    model_id, revision_id = _model(session)
    _plate(session, model_id, revision_id, "12.50")
    session.commit()
    assert plates_of(client, revision_id)["total"]["kind"] == "known"

    _plate(session, model_id, revision_id, "15", None)
    session.commit()
    total = plates_of(client, revision_id)["total"]

    assert (total["kind"], total["grams"], total["plates_without_grams"]) == (
        "at_least",
        "27.5",
        1,
    )


def test_colours_without_the_waste_are_never_added_up(client: TestClient, story: Story) -> None:
    """C39."""
    parsed = gcode("9.8")
    [plate] = parsed.plates
    white = plate.channels[0].model_copy(
        update={"channel": 2, "colour_hex": "#ffffff", "grams": Decimal("2.6")}
    )
    two = plate.model_copy(
        update={
            "channels": (*plate.channels, white),
            "total_grams": None,
            "colour_change_waste": "probably_missing",
            "sliced_filaments": (),
        }
    )
    story.file("door-sign.gcode", parsed.model_copy(update={"plates": (two,)}))
    story.tick("door-sign.gcode")
    [part] = story.do(library.parts_of, story.model_id)
    response = client.get(f"{API}/revisions/{part.best_revision.revision_id}/plates")
    total = response.json()["total"]

    assert (total["kind"], total["grams"]) == ("per_colour", None)
    assert [one["grams"] for one in total["per_colour"]] == ["9.8", "2.6"]
    assert "12.4" not in response.text
