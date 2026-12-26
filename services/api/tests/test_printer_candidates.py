"""Which model is this? The four facts, the limits and the order (D6; criterion 13)."""

from io import BytesIO
from typing import Any
from uuid import UUID

import pytest

from filamentry.activity.contracts import OWNER
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, NewModelFile
from filamentry.printer.models import Attempt, Job
from tests.test_printer_results_support import (
    ATTEMPTS,
    Workshop,
    demo_workshop,
    key,
    workshop,
)

pytestmark = pytest.mark.postgres
__all__ = ["demo_workshop", "workshop"]

HOUR = 3600


def _model(
    workshop: Workshop,
    name: str,
    *plates: tuple[int | None, tuple[str, ...]],
    is_sample: bool | None = None,
) -> UUID:
    """A model with a plate per duration and colours."""
    model_id = workshop.model(name, is_sample=is_sample)

    for number, (duration_s, colours) in enumerate(plates, start=1):
        response = workshop.client.post(
            "/api/v1/imports/plates",
            json={
                "model_id": str(model_id),
                "name": f"Plate {number:02}",
                "slicer_plate_id": f"{number:02}",
                "contents": [{"revision_id": str(workshop.revisions[name]), "copies": 1}],
                "duration_s": duration_s,
                "channels": [
                    {"channel": place, "material": "PETG", "colour_name": colour, "grams": "4"}
                    for place, colour in enumerate(colours, start=1)
                ],
            },
            headers=key(),
        )
        assert response.status_code == 201, response.text

    return model_id


def _printed(
    workshop: Workshop, label: str, *slots: int, total_s: int | None = HOUR, started: str = "18:01"
) -> UUID:
    attempt_id = workshop.observed(label, *slots, started=started)

    with workshop.factory.begin() as session:
        attempt = session.get_one(Attempt, attempt_id)
        session.get_one(Job, attempt.observed_job_id).nominal_duration_s = total_s

    return attempt_id


def _found(workshop: Workshop, attempt_id: UUID, **query: Any) -> dict[str, Any]:
    response = workshop.client.get(f"{ATTEMPTS}/{attempt_id}/candidates", params=query)
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()

    return found


def _facts(row: dict[str, Any]) -> tuple[str, str, str, str]:
    return row["name"], row["colours"], row["time"], row["file"]


BLACK = ("Black",)
TWO = ("Black", "White")


def test_two_tone_label_has_two_candidates_and_is_never_linked(workshop: Workshop) -> None:
    _model(workshop, "Filament shelf label", (5000, TWO))
    _model(workshop, "Two-piece sample", (3500, TWO))
    # One fact is not enough: only the time, only the name.
    _model(workshop, "Vase", (HOUR, BLACK))
    _model(workshop, "Cable label", (5000, BLACK))
    printed = _printed(workshop, "Two-tone label", 1, 2)
    found = _found(workshop, printed)

    assert {row["model_name"]: _facts(row) for row in found["items"]} == {
        "Filament shelf label": ("matches", "matches", "differs", "differs"),
        "Two-piece sample": ("differs", "matches", "matches", "differs"),
    }
    assert workshop.get(printed)["plate_id"] is None


@pytest.mark.parametrize(
    ("plate_s", "is_there"), [(1800, True), (1799, False), (7200, True), (7201, False)]
)
def test_more_than_double_or_less_than_half_the_time_is_out(
    workshop: Workshop, plate_s: int, is_there: bool
) -> None:
    _model(workshop, "Shelf label", (plate_s, BLACK))

    assert bool(_found(workshop, _printed(workshop, "Label"))["items"]) is is_there


@pytest.mark.parametrize(("plate_s", "fact"), [(3430, "matches"), (3425, "differs")])
def test_the_time_matches_within_five_percent(workshop: Workshop, plate_s: int, fact: str) -> None:
    _model(workshop, "Shelf label", (plate_s, BLACK))
    [row] = _found(workshop, _printed(workshop, "Label"))["items"]

    assert row["time"] == fact


def test_what_nobody_knows_is_unknown_and_no_difference(workshop: Workshop) -> None:
    model_id = _model(workshop, "Shelf label", (None, ()))
    # Slot 3 is empty, so nobody knows what it printed with.
    printed = _printed(workshop, "Label", 3, total_s=None)

    assert _found(workshop, printed)["items"] == []
    [row] = _found(workshop, printed, model_id=str(model_id))["items"]
    assert _facts(row) == ("matches", "unknown", "unknown", "differs")


def test_a_short_word_in_common_is_no_similar_name(workshop: Workshop) -> None:
    model_id = _model(workshop, "The big one", (HOUR, BLACK))
    [row] = _found(workshop, _printed(workshop, "the one"), model_id=str(model_id))["items"]

    assert row["name"] == "differs"


def test_a_file_has_the_same_name_without_its_folder_and_extension(workshop: Workshop) -> None:
    model_id = _model(workshop, "Bracket", (HOUR, ("White",)))
    _model(workshop, "Other", (HOUR, ("White",)))

    with workshop.factory.begin() as session:
        stored = library.store_file(session, BytesIO(b"synthetic"), 100)
        file = NewModelFile(model_id, None, stored.id, "Lid v2.3mf", FileRole.MODEL)
        library.attach_file(session, OWNER, file)

    [row] = _found(workshop, _printed(workshop, "usb/LID V2.gcode"))["items"]

    assert (row["model_name"], *_facts(row)) == (
        "Bracket",
        "differs",
        "differs",
        "matches",
        "matches",
    )


def test_a_model_stands_there_once_with_its_best_plate_at_most_three(workshop: Workshop) -> None:
    _model(workshop, "Label holder", (5000, BLACK), (HOUR, BLACK))

    for name in ("Label A", "Label B", "Label C"):
        _model(workshop, name, (5000, BLACK))

    found = _found(workshop, _printed(workshop, "Label"))
    first = found["items"][0]

    assert (first["model_name"], first["plate_name"], first["plate_count"]) == (
        "Label holder",
        "Plate 02",
        2,
    )
    assert len(found["items"]) == 3
    assert found["models_with_same_colours"] == 4


def test_a_plate_that_was_printed_already_says_so(workshop: Workshop) -> None:
    model_id = _model(workshop, "Label holder", (HOUR, BLACK))
    first = _printed(workshop, "Label", started="16:00")
    [row] = _found(workshop, first)["items"]
    assert not row["already_printed"]

    workshop.link(first, UUID(row["plate_id"]))
    workshop.end(first, "17:00")
    again = _printed(workshop, "Label again")

    assert _found(workshop, again)["items"][0]["already_printed"]
    assert _found(workshop, again)["items"][0]["model_id"] == str(model_id)


def test_a_demo_print_is_only_of_a_sample_model(demo_workshop: Workshop) -> None:
    _model(demo_workshop, "Shelf label", (HOUR, BLACK), is_sample=True)
    _model(demo_workshop, "Own label", (HOUR, BLACK), is_sample=False)
    found = _found(demo_workshop, _printed(demo_workshop, "Label"))

    assert [row["model_name"] for row in found["items"]] == ["Shelf label"]
