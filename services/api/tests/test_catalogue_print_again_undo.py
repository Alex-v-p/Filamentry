"""Print again after the Undo of adding a file, through the pages that the owner uses."""

from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from filamentry.library import service as library
from filamentry.library.contracts import ImportedPrint, PrintOutcome
from tests.test_imports_drafts_rules import one_part
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_figures_story import on

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres


def _open(incoming: Incoming, model_id: str) -> dict[str, Any]:
    response = incoming.client.post(f"/api/v1/catalogue/models/{model_id}/print-again", json={})
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()

    return found


def test_undo_of_a_project_fills_the_last_good_print_in_again(incoming: Incoming) -> None:
    """C46."""
    shape = one_part().model_copy(update={"plates": ()})
    model_id = incoming.new_model("sleeve-b.stl", shape)

    with incoming.factory() as session, session.begin():
        [part] = library.parts_of(session, UUID(model_id))
        assert part.best_revision is not None
        library.record_imported_print(
            session,
            ImportedPrint(
                part.best_revision.revision_id,
                PrintOutcome.SUCCESS,
                finished_at=on(12).at,
                material="PETG",
                colour_name="Black",
                grams=Decimal("12.7"),
                copies=1,
                copies_good=1,
            ),
        )

    before = _open(incoming, model_id)
    assert before["plates"][0]["lines"][0]["grams"] == "12.7"

    page = incoming.one("sleeve-b-25.3mf", one_part())
    page = incoming.say(page, belongs_to=page["next_question"]["suggested"])
    incoming.added(page)
    changed = _open(incoming, model_id)
    assert [one["lines"] for one in changed["plates"]] == [[]]
    assert not changed["last_print"]["is_filled_in"]

    undone = incoming.client.post(f"{API}/files/{page['id']}/take-back", headers=incoming.key())
    assert undone.status_code == 200, undone.text
    again = _open(incoming, model_id)
    assert again["plates"][0]["lines"][0]["grams"] == "12.7"
    assert again["last_print"]["is_filled_in"]
