"""The routes about figures: confirm, use, answer, and what they refuse."""

from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from filamentry.imports.parsing.types import (
    ConflictingValue,
    ConflictKind,
    ConflictOrigin,
    ParsedConflict,
    ParsedFile,
)
from tests.test_imports_figures_story import Story, gcode, on, story, three_mf
from tests.test_imports_support import channel, fake_reader, importer, library_notes

__all__ = ["fake_reader", "importer", "library_notes", "story"]

pytestmark = pytest.mark.postgres

API = "/api/v1/imports"


def figures(client: TestClient, story: Story) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = client.get(f"{API}/plates/{story.plate.plate_id}/figures").json()

    return found


@pytest.mark.parametrize("grams_state", ["current", "not_confirmed"])
def test_missing_time_keeps_the_grams_verdict(
    client: TestClient, story: Story, grams_state: str
) -> None:
    if grams_state == "current":
        name, parsed = "a.3mf", three_mf(saved=on(10), grams="20")
    else:
        story.file("a.3mf", three_mf(saved=on(10), infill="15"))
        name, parsed = "p.gcode", gcode("20", sliced=on(11))

    [plate] = parsed.plates
    without_time = plate.model_copy(update={"duration_s": None})
    story.file(name, parsed.model_copy(update={"plates": (without_time,)}))

    [shown] = figures(client, story)
    assert shown["summary"]["state"] == "incomplete"
    assert shown["state_of_grams"] == grams_state


def test_the_tick_counts_once_and_needs_what_the_page_showed(
    client: TestClient, story: Story
) -> None:
    story.file("a.3mf", three_mf(saved=on(10), infill="15"))
    story.file("p.gcode", gcode("20", sliced=on(11)))
    [shown] = figures(client, story)
    url = f"{API}/figures/{shown['summary']['estimate_id']}/confirm"

    assert shown["summary"]["state"] == "not_confirmed"
    assert shown["shape_not_checked"]
    assert "infill" in shown["verdict"]["not_checked"]
    assert shown["verdict"]["by_date"]["code"] == "after_last_save"

    outdated = client.post(url, json={"outcome_key": "0"})
    assert (outdated.status_code, outdated.json()["code"]) == (409, "outcome_changed")

    headers = {"Idempotency-Key": str(uuid4())}

    for _ in range(2):
        done = client.post(url, headers=headers, json={"outcome_key": shown["outcome_key"]})
        assert done.status_code == 200, done.text

    plate = done.json()
    assert (plate["state"]["state"], plate["estimate_stale"]) == ("current", False)
    assert plate["shape_not_checked"]
    assert (plate["total_grams"], plate["estimate_origin"]) == ("20", "gcode")


def test_the_project_question_is_answered_over_http(client: TestClient, story: Story) -> None:
    story.file("a.3mf", three_mf(grams="20", infill="25"))
    story.file("b.3mf", three_mf(grams="13", infill="15"))
    plate_id = story.plate.plate_id
    [question] = client.get(f"{API}/plates/{plate_id}").json()["project_questions"]

    answered = client.post(
        f"{API}/plates/{plate_id}/project-answer",
        json={"new_file_id": question["new_file_id"], "is_new_file": False},
    )

    assert answered.status_code == 200, answered.text
    plate = answered.json()
    assert plate["project_questions"] == []
    assert plate["project"]["model_file_id"] == question["here_file_id"]
    assert [one["state"] for one in plate["beside"]] == ["old"]

    old = plate["beside"][0]["estimate_id"]
    refused = client.post(f"{API}/figures/{old}/use")
    assert (refused.status_code, refused.json()["code"]) == (409, "not_current")


def test_figures_that_are_not_there_are_not_found(client: TestClient) -> None:
    url = f"{API}/figures/{uuid4()}"

    assert client.post(f"{url}/use").status_code == 404
    assert client.post(f"{url}/confirm", json={"outcome_key": "x"}).status_code == 404
    assert client.post(f"{url}/shape-answer", json={"answer": "yes"}).status_code == 404


def _with_two_totals(parsed: ParsedFile) -> ParsedFile:
    values = (
        ConflictingValue(amount=Decimal("15"), origin=ConflictOrigin.SLICE_RESULTS),
        ConflictingValue(amount=Decimal("13.5"), origin=ConflictOrigin.FILAMENT_SUM),
    )
    [plate] = parsed.plates
    conflict = ParsedConflict(kind=ConflictKind.PLATE_TOTAL, values=values)

    return parsed.model_copy(
        update={"plates": (plate.model_copy(update={"conflicts": (conflict,)}),)}
    )


def test_one_of_two_totals_is_chosen_and_stays_the_slicers(
    client: TestClient, story: Story
) -> None:
    """B26.24 for one colour. F5: both stay visible until then."""
    story.file("a.3mf", _with_two_totals(three_mf(saved=on(10), grams="13.5")))
    [shown] = figures(client, story)
    assert (shown["summary"]["state"], shown["total_grams"]) == ("incomplete", None)
    assert [one["amount"] for one in shown["conflicts"][0]["values"]] == ["15", "13.5"]

    chosen = client.post(
        f"{API}/figures/{shown['summary']['estimate_id']}/choose-value",
        json={"kind": "plate_total", "origin": "slice_results"},
    ).json()

    assert (chosen["total_grams"], chosen["state"]["state"]) == ("15", "current")
    assert (chosen["estimate_provenance"], chosen["conflicts"]) == ("slicer", [])


def test_a_gcode_with_two_filaments_is_never_added_up(client: TestClient, story: Story) -> None:
    """Criteria 32 and 33."""
    parsed = gcode()
    [plate] = parsed.plates
    amounts = (channel("9.80"), channel("2.60", colour="#F7F7F4", number=2))
    two = plate.model_copy(
        update={
            "channels": amounts,
            "total_grams": None,
            "sliced_filaments": (),
            "colour_change_waste": "probably_missing",
        }
    )
    story.file("door-sign.gcode", parsed.model_copy(update={"plates": (two,)}))

    found = client.get(f"{API}/plates/{story.plate.plate_id}").json()
    record = client.get(f"{API}/records/{story.files['door-sign.gcode'].id}").json()

    assert [one["grams"] for one in found["channels"]] == ["9.8", "2.6"]
    assert found["total_grams"] is None
    assert found["colour_change_waste"] == "probably_missing"
    assert record["found"]["known_grams"] is None

    [shown] = figures(client, story)
    client.post(
        f"{API}/figures/{shown['summary']['estimate_id']}/confirm",
        json={"outcome_key": shown["outcome_key"]},
    )
    assert client.get(f"{API}/plates/{story.plate.plate_id}").json()["state"]["state"] == "current"

    # The mark stays with amounts entered without a "Yes" to flushed filament, and goes with it.
    entered = {
        "channels": [
            {"channel": 1, "material": "PETG", "colour_name": "Black", "grams": "10"},
            {"channel": 2, "material": "PETG", "colour_name": "White", "grams": "3"},
        ],
        "duration_s": 3600,
    }
    url = f"{API}/plates/{story.plate.plate_id}/estimates"
    assert client.post(url, json=entered).json()["colour_change_waste"] == "probably_missing"
    with_waste = client.post(url, json={**entered, "grams_include_waste": True}).json()
    assert (with_waste["colour_change_waste"], with_waste["total_grams"]) == (None, "13")


def test_a_colour_that_is_not_used_has_to_be_one_of_the_figures(
    client: TestClient, story: Story
) -> None:
    story.file("a.3mf", three_mf(saved=on(10)))
    url = f"{API}/plates/{story.plate.plate_id}/estimates"
    black = {"channel": 1, "material": "PETG", "colour_name": "Black", "grams": "10"}

    for not_used in ([2], [0], list(range(1, 18))):
        body = {"channels": [black], "duration_s": 60, "not_used": not_used}
        assert client.post(url, json=body).status_code == 422
