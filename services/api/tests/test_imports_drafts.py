"""Reading a file and adding it are two steps, with a draft in between (D1, D2 and D16 of S2)."""

from typing import Any
from uuid import uuid4

import pytest

from filamentry.imports.parsing.types import ParseRefused
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_support import channel, described, plate, project

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres

RAIL: dict[str, tuple[str, str | None]] = {"rail": ("rail", "shape-rail")}


def _two_plates() -> Any:
    return project(
        plate("1", "Small", grams="12.5", seconds=1800),
        plate("2", "Large", channels=[channel("15"), channel("5", colour="#FFFFFF", number=2)]),
        metadata={"title": "Pyramid pair", "designer": "Sam", "licence": "CC-BY"},
    )


def test_reading_adds_nothing_to_the_library(incoming: Incoming) -> None:
    before = incoming.library_rows()
    page = incoming.one("pair.3mf", _two_plates())

    assert incoming.library_rows() == before
    assert page["status"] == "ready"
    assert page["filled_in"]["name"] == "Pyramid pair"
    assert page["filled_in"]["creator"] == "Sam"
    assert page["review"]["can_save"]
    # Looking at the outcome files it and takes it back.
    assert incoming.library_rows() == before


def test_a_failed_read_adds_nothing_either_and_can_be_added_without_a_shape(
    incoming: Incoming,
) -> None:
    before = incoming.library_rows()
    page = incoming.one("hinge.stl", ParseRefused("damaged_mesh", "The model is damaged."))

    assert incoming.library_rows() == before
    assert (page["status"], page["reason_code"]) == ("not_read", "damaged_mesh")

    model_id = incoming.added(page)["model_id"]
    [only] = incoming.plates(model_id).values()
    assert (only["total_grams"], only["duration_s"]) == (None, None)


def test_adding_files_everything_once_with_what_was_typed(incoming: Incoming) -> None:
    page = incoming.one("pair.3mf", _two_plates())
    page = incoming.say(page, name="Two pyramids", tags=["gift"], collection="Desk")
    headers = incoming.key()
    first = incoming.add(page, headers=headers)
    again = incoming.add(page, headers=headers)

    assert first.status_code == 200, first.text
    assert again.json() == first.json()
    assert incoming.library_rows()["library_models"] == 1

    model = incoming.client.get(f"/api/v1/library/models/{first.json()['model_id']}").json()
    assert model["name"] == "Two pyramids"
    assert model["creator"] == "Sam"
    assert [tag["tag"] for tag in model["tags"]] == ["gift"]
    plates = incoming.plates(model["id"])
    assert [one["total_grams"] for one in plates.values()] == ["12.5", "20"]

    # Another key: it was added already.
    second = incoming.add(page)
    assert (second.status_code, second.json()["code"]) == (409, "already_added")
    assert second.json()["context"]["model_id"] == model["id"]


def test_a_draft_is_the_same_everywhere_and_one_device_wins(incoming: Incoming) -> None:
    page = incoming.one("comb.stl", described(RAIL))
    saved = incoming.say(page, name="Half typed na")
    late = incoming.client.patch(
        f"{API}/files/{page['id']}/draft",
        json={"version": page["version"], "changes": {"name": "Other"}},
        headers=incoming.key(),
    )

    assert saved["version"] > page["version"]
    assert (late.status_code, late.json()["code"]) == (409, "changed_elsewhere")
    assert incoming.get(page["id"])["draft"]["name"] == "Half typed na"


def test_unknown_fields_are_refused(incoming: Incoming) -> None:
    page = incoming.one("comb.stl", described(RAIL))
    answer = incoming.client.patch(
        f"{API}/files/{page['id']}/draft",
        json={"version": page["version"], "changes": {"nmae": "Comb"}},
        headers=incoming.key(),
    )

    assert answer.status_code == 422


def test_an_emptied_field_stays_empty_and_an_untouched_one_follows_the_file(
    incoming: Incoming,
) -> None:
    page = incoming.one("pair.3mf", _two_plates())
    page = incoming.say(page, creator="")
    model_id = incoming.added(page)["model_id"]
    model = incoming.client.get(f"/api/v1/library/models/{model_id}").json()

    assert model["creator"] is None
    assert model["licence"] == "CC-BY"


def test_another_outcome_than_was_shown_saves_nothing(incoming: Incoming) -> None:
    page = incoming.one("pair.3mf", _two_plates())
    before = incoming.library_rows()
    page["review"]["outcome_key"] = "0" * 32
    answer = incoming.add(page)

    assert (answer.status_code, answer.json()["code"]) == (409, "outcome_changed")
    assert incoming.library_rows() == before
    assert incoming.get(page["id"])["status"] == "ready"


def test_two_parts_need_the_parts_step(incoming: Incoming) -> None:
    kit = described({"rail": ("rail", "s-rail"), "hood": ("hood", "s-hood")})
    page = incoming.one("kit.3mf", kit)

    assert page["status"] == "ready"
    assert page["review"]["waiting_for"] == ["parts"]
    assert [part["name"] for part in page["review"]["parts"]] == ["rail", "hood"]
    refused = incoming.add(page)
    assert (refused.status_code, refused.json()["code"]) == (409, "answer_needed")

    page = incoming.say(
        page,
        parts=[
            {"name": "Rail", "quantity": 2, "object_keys": ["rail"]},
            {"name": "Hood", "object_keys": ["hood"]},
        ],
    )
    model_id = incoming.added(page)["model_id"]
    model = incoming.client.get(f"/api/v1/library/models/{model_id}").json()
    assert [(part["name"], part["quantity"]) for part in model["parts"]] == [
        ("Rail", 2),
        ("Hood", 1),
    ]


def test_a_plain_stl_gets_one_plate_and_typed_figures_count(incoming: Incoming) -> None:
    """Criteria 3 and 26 of D3."""
    page = incoming.one("knob.stl", described(RAIL).model_copy(update={"plates": ()}))
    assert [one["number"] for one in page["review"]["plates"]] == ["1"]

    page = incoming.say(
        page,
        estimates=[{"plate": "1", "channels": [{"channel": 1, "grams": "9"}], "duration_s": 2400}],
    )
    assert page["review"]["plates"][0]["after"]["state"] == "current"

    [only] = incoming.plates(incoming.added(page)["model_id"]).values()
    assert (only["total_grams"], only["duration_s"]) == ("9", 2400)
    assert only["estimate_provenance"] == "manual"


def test_undo_puts_the_import_back_with_its_draft(incoming: Incoming) -> None:
    before = incoming.library_rows()
    page = incoming.say(incoming.one("pair.3mf", _two_plates()), name="Two pyramids")
    added = incoming.added(page)
    assert added["undo_until"] is not None

    url = f"{API}/files/{page['id']}/take-back"
    undone = incoming.client.post(url, headers=incoming.key())

    assert undone.status_code == 200, undone.text
    assert undone.json()["status"] == "ready"
    assert undone.json()["draft"]["name"] == "Two pyramids"
    assert incoming.library_rows() == before
    # The bytes stayed, so it can be added again.
    assert incoming.added(undone.json())["model_id"] != added["model_id"]


def test_undo_is_refused_once_the_model_was_changed(incoming: Incoming) -> None:
    page = incoming.one("pair.3mf", _two_plates())
    model_id = incoming.added(page)["model_id"]
    incoming.client.post(
        f"/api/v1/library/models/{model_id}/sources",
        json={"url": "https://example.invalid/pair"},
        headers=incoming.key(),
    )
    answer = incoming.client.post(f"{API}/files/{page['id']}/take-back", headers=incoming.key())

    assert (answer.status_code, answer.json()["code"]) == (409, "changed_since_added")
    assert incoming.library_rows()["library_models"] == 1


def test_undo_is_refused_once_figures_were_typed(incoming: Incoming) -> None:
    page = incoming.one("pair.3mf", _two_plates())
    model_id = incoming.added(page)["model_id"]
    plate_id = incoming.plates(model_id)["1"]["plate_id"]
    typed = incoming.client.post(
        f"{API}/plates/{plate_id}/estimates",
        json={"channels": [{"channel": 1, "grams": "3"}], "duration_s": 60},
        headers=incoming.key(),
    )
    assert typed.status_code == 201, typed.text
    answer = incoming.client.post(f"{API}/files/{page['id']}/take-back", headers=incoming.key())

    assert (answer.status_code, answer.json()["code"]) == (409, "changed_since_added")


def test_an_import_that_does_not_exist(incoming: Incoming) -> None:
    assert incoming.client.get(f"{API}/files/{uuid4()}").status_code == 404
