"""A suggested description: the app fills in the numbers, and the owner's text stays his."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from filamentry.ai.descriptions import LONGEST, written
from filamentry.ai.models import Proposal, Run
from filamentry.ai.named_places import check_text
from filamentry.ai.providers.sample import DESCRIPTIONS
from filamentry.ai.schemas_ask import AnswerValue, ValueKind
from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from filamentry.library.contracts import PrintOutcome
from tests.test_activity_sentences_support import the_entry, written_out
from tests.test_ai_tags_support import TagNode, node
from tests.test_imports_support import (
    Importer,
    fake_reader,
    importer,
    into_model,
    library_notes,
    plate,
    project,
)
from tests.test_library_page_support import Sleeve

pytestmark = pytest.mark.postgres
__all__ = ["fake_reader", "importer", "library_notes", "node"]

PLACES = "A holder of {longest_side} for a cable. It was printed {good_prints} times in {material}."
FILLED = "A holder of 27 mm for a cable. It was printed 2 times in PETG."


@pytest.fixture
def sleeve(node: TagNode) -> UUID:
    with unit_of_work(node.factory) as session:
        model = Sleeve(session, "a", name="Wall sleeve")
        model.attach("a", "a.stl", (25, 27, 12))
        model.printed("a")
        model.printed("a")

        return model.id


def _of_model(node: TagNode, model_id: UUID) -> Any:
    return node.client.get(f"/api/v1/ai/models/{model_id}/suggestions").json()


def _ask(node: TagNode, model_id: UUID, *texts: str | None) -> Any:
    node.descriptions = list(texts)
    node.post(f"/models/{model_id}/description")
    node.run_jobs()

    return _of_model(node, model_id)


def _decide(node: TagNode, waiting: Any, decision: str) -> Any:
    return node.client.post(
        f"/api/v1/ai/descriptions/{waiting['id']}/decide",
        json={"decision": decision},
        headers={"Idempotency-Key": str(uuid4())},
    )


def _text_of(node: TagNode, model_id: UUID) -> Any:
    with node.factory() as session:
        return library.model_page(session, model_id).model.model_dump(mode="json")


def _written(suggestion: Any) -> str:
    return "".join(part.get("text") or part["value"] for part in suggestion["parts"])


def test_the_app_fills_in_the_numbers_and_nothing_is_saved_yet(node: TagNode, sleeve: UUID) -> None:
    found = _ask(node, sleeve, PLACES)

    assert found["description_run"] is None
    assert [part["type"] for part in found["description"]["parts"]] == ["text", "value"] * 3 + [
        "text"
    ]
    assert _text_of(node, sleeve)["description"] is None
    # The AI got the places and their meaning, not what stands there.
    assert "{good_prints}" in node.requests[-1].data["places"]

    assert _decide(node, found["description"], "accept").status_code == 200
    head = _text_of(node, sleeve)
    assert head["description"] == FILLED
    assert head["description_origin"]["proposal_id"] == found["description"]["id"]


@pytest.mark.parametrize("text", ["It takes 14 g.", "It came out well in three prints."])
def test_a_text_with_a_number_of_its_own_is_never_stored(
    node: TagNode, sleeve: UUID, text: str
) -> None:
    """D8, criteria 19 and 28."""
    found = _ask(node, sleeve, text, text)

    assert found["description"] is None
    assert found["description_run"]["stop_reason"] == "ai_text_refused"
    assert len(node.requests) == 2

    with node.factory() as session:
        assert session.scalars(select(Proposal)).all() == []
        (run,) = session.scalars(select(Run))
        assert text not in f"{run.inputs} {run.result} {run.error}"


def test_a_second_try_can_be_right(node: TagNode, sleeve: UUID) -> None:
    assert _written(_ask(node, sleeve, "It takes 14 g.", PLACES)["description"]) == (
        FILLED.replace(" mm", "")
    )


@pytest.mark.parametrize("text", [None, "This holds a cable in the wall. " * (LONGEST // 30 + 1)])
def test_nothing_usable_says_so(node: TagNode, sleeve: UUID, text: str | None) -> None:
    found = _ask(node, sleeve, text, text)

    assert found["description"] is None
    assert found["description_run"]["stop_reason"] == "ai_invalid_reply"


def test_what_is_not_known_has_no_place(node: TagNode) -> None:
    model_id = node.add("Hook")
    text = "It holds a coat on the wall, and takes {grams}."
    found = _ask(node, model_id, text, text)

    assert found["description"] is None
    assert node.requests[-1].data["places"].keys() == {"{name}"}


def test_undo_gives_the_owners_text_back_and_the_suggestion_waits_again(node: TagNode) -> None:
    model_id = node.add("Hook", description="My own words.")
    waiting = _ask(node, model_id, "It holds a coat on the wall.")["description"]

    for _ in range(2):
        assert _decide(node, waiting, "accept").status_code == 200

    assert _text_of(node, model_id)["description"] == "It holds a coat on the wall."

    for _ in range(2):
        assert _decide(node, waiting, "undo").status_code == 200

    head = _text_of(node, model_id)
    assert (head["description"], head["description_origin"]) == ("My own words.", None)
    assert _of_model(node, model_id)["description"]["id"] == waiting["id"]
    assert _decide(node, waiting, "accept").status_code == 200
    assert _text_of(node, model_id)["description_origin"] is not None


def test_a_rejected_text_goes_and_undo_brings_it_back(node: TagNode) -> None:
    model_id = node.add("Hook")
    text = "It holds a coat on the wall."
    waiting = _ask(node, model_id, text)["description"]
    _decide(node, waiting, "reject")
    assert _of_model(node, model_id)["description"] is None

    with node.factory() as session:
        entry = the_entry(session, "ai.proposal_rejected")
        assert written_out(entry.sentence) == "Rejected the description"

    # The same text again is nothing new, and the page can say so.
    again = _ask(node, model_id, text)
    assert again["description"] is None
    assert again["description_run"]["status"] == "succeeded"

    _decide(node, waiting, "undo")
    assert _of_model(node, model_id)["description"]["id"] == waiting["id"]


def test_a_print_makes_it_out_of_date(node: TagNode) -> None:
    with unit_of_work(node.factory) as session:
        model = Sleeve(session, "a", name="Wall sleeve")

    waiting = _ask(node, model.id, "It holds a cable in the wall.")["description"]
    assert waiting["changed_since"] is None

    with unit_of_work(node.factory) as session:
        model.session = session
        model.printed("a", PrintOutcome.FAILED, material=None)

    assert _of_model(node, model.id)["description"]["changed_since"] == "prints"
    refused = _decide(node, waiting, "accept")
    assert (refused.status_code, refused.json()["code"]) == (409, "changed_since_suggested")
    assert _decide(node, waiting, "drop").status_code == 200
    assert _of_model(node, model.id)["description"] is None
    assert _written(_ask(node, model.id, "It holds a cable in the wall.")["description"])


def _refused_as_older_data(node: TagNode, model_id: UUID, waiting: Any, changed: str) -> None:
    assert _of_model(node, model_id)["description"]["changed_since"] == changed
    refused = _decide(node, waiting, "accept")
    assert (refused.status_code, refused.json()["code"]) == (409, "changed_since_suggested")
    assert _text_of(node, model_id)["description"] is None


def test_a_slice_with_other_grams_makes_it_out_of_date(node: TagNode, importer: Importer) -> None:
    """The same shape, material, colours and plates: only the grams are others."""

    def sliced(grams: str) -> Any:
        return project(plate("1", grams=grams, objects=["a"], has_slice=True))

    model_id = importer.one("a.3mf", b"one", sliced("12.7")).model_id
    waiting = _ask(node, model_id, "It holds a cable and takes {grams}.")["description"]
    assert (waiting["changed_since"], _written(waiting)) == (
        None,
        "It holds a cable and takes 12.7.",
    )

    importer.one("a.3mf", b"two", sliced("14.2"), into_model(model_id))

    _refused_as_older_data(node, model_id, waiting, "filament_or_plan")
    again = _ask(node, model_id, "It holds a cable and takes {grams}.")["description"]
    assert (again["changed_since"], _written(again)) == (None, "It holds a cable and takes 14.2.")


def test_a_corrected_print_result_makes_it_out_of_date(node: TagNode) -> None:
    """The number of prints stays 2, but only one of them came out well."""
    with unit_of_work(node.factory) as session:
        model = Sleeve(session, "a", name="Wall sleeve")
        model.printed("a")
        attempt_id = model.printed("a")

    waiting = _ask(node, model.id, "It was printed {good_prints} times.")["description"]
    assert (waiting["changed_since"], _written(waiting)) == (None, "It was printed 2 times.")

    with unit_of_work(node.factory) as session:
        model.session = session
        model.printed("a", PrintOutcome.FAILED, attempt_id=attempt_id)

    _refused_as_older_data(node, model.id, waiting, "prints")


def test_a_text_that_the_owner_changed_meanwhile_stays(node: TagNode) -> None:
    model_id = node.add("Hook")
    node.meanwhile = lambda name: _edit(node, model_id, "Typed while the AI was thinking.")
    waiting = _ask(node, model_id, "It holds a coat on the wall.")["description"]

    assert _decide(node, waiting, "accept").json()["code"] == "changed_since_suggested"
    assert _text_of(node, model_id)["description"] == "Typed while the AI was thinking."


def _edit(node: TagNode, model_id: UUID, text: str) -> None:
    now = node.client.get(f"/api/v1/library/models/{model_id}").json()
    names = [
        "version",
        "name",
        "creator",
        "origin",
        "licence",
        "attribution",
        "notes",
        "aliases",
        "collections",
    ]
    body = {**{name: now[name] for name in names}, "description": text}
    saved = node.client.patch(f"/api/v1/library/models/{model_id}", json=body)
    assert saved.status_code == 200, saved.text


def test_one_request_per_model_at_a_time(node: TagNode) -> None:
    model_id = node.add("Hook")
    first = node.post(f"/models/{model_id}/description")
    second = node.post(f"/models/{model_id}/description")

    assert first["id"] == second["id"]
    assert _of_model(node, model_id)["description_run"]["status"] == "queued"


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(
            name,
            marks=pytest.mark.xfail(
                strict=True, reason='S5-1: "two halves" is a number (providers/sample.py)'
            )
            if name == "Split Ethernet sleeve"
            else (),
        )
        for name in DESCRIPTIONS
    ],
)
def test_the_prepared_descriptions_pass_the_same_rule(name: str) -> None:
    assert check_text(DESCRIPTIONS[name], places=(), known_names=[name]).is_usable


def test_amounts_are_written_as_the_library_writes_them() -> None:
    grams = AnswerValue(kind=ValueKind.GRAMS, value="12.70")
    day = AnswerValue(kind=ValueKind.DAY, value="2026-01-12")

    assert (written(grams), written(day)) == ("12.7 g", "12 January 2026")
