""" "Undo" right after a file was added, while the app suggests tags for the model by itself."""

from collections.abc import Callable
from typing import Any

import pytest

from tests.test_ai_tags_runs import _generate, _turn_on_for_new_models
from tests.test_ai_tags_support import TagNode, node
from tests.test_imports_drafts_rules import gcode
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_support import channel

pytestmark = pytest.mark.postgres
__all__ = ["fake_reader", "incoming", "node"]

NAME = "sleeve"


@pytest.fixture
def suggesting(node: TagNode) -> TagNode:
    _turn_on_for_new_models(node)
    node.tags = {NAME: ["cable"]}

    return node


def _petg(grams: str = "4.5") -> Any:
    return gcode(channel(grams, material="PETG"))


def _take_back(incoming: Incoming, page: dict[str, Any]) -> Any:
    return incoming.client.post(f"{API}/files/{page['id']}/take-back", headers=incoming.key())


def _add_new_model(incoming: Incoming) -> tuple[dict[str, Any], str]:
    page = incoming.one(f"{NAME}.gcode", _petg())
    page = incoming.say(page, belongs_to={"kind": "new_model"}, name=NAME)

    return page, incoming.added(page)["model_id"]


def _add_to(incoming: Incoming, model_id: str) -> dict[str, Any]:
    page = incoming.one(f"{NAME}-again.gcode", _petg("5"))
    page = incoming.say(page, belongs_to={"kind": "new_plate", "model_id": model_id})
    incoming.added(page)

    return page


@pytest.mark.parametrize("adds_by_itself", [False, True])
def test_a_new_model_with_suggested_tags_can_still_be_taken_back(
    suggesting: TagNode, incoming: Incoming, adds_by_itself: bool
) -> None:
    suggesting.set_controls(auto_accept_tags=adds_by_itself)
    page, _ = _add_new_model(incoming)
    _generate(suggesting)
    assert {"PETG"} <= suggesting.listed().keys()
    assert "cable" in suggesting.listed("added" if adds_by_itself else "review")

    undone = _take_back(incoming, page)

    assert undone.status_code == 200, undone.text
    assert incoming.library_rows()["library_models"] == 0
    assert suggesting.listed() == {} and suggesting.listed("added") == {}


@pytest.mark.parametrize("adds_by_itself", [False, True])
def test_a_file_that_joined_can_be_taken_back_and_only_its_suggestions_go(
    suggesting: TagNode, incoming: Incoming, adds_by_itself: bool
) -> None:
    suggesting.set_controls(auto_accept_tags=adds_by_itself)
    _, model_id = _add_new_model(incoming)
    page = _add_to(incoming, model_id)
    _generate(suggesting)
    before = suggesting.listed().keys()
    assert {"PETG", "2 plates"} <= before

    undone = _take_back(incoming, page)

    assert undone.status_code == 200, undone.text
    assert len(incoming.plates(model_id)) == 1
    assert suggesting.listed().keys() == before - {"2 plates"}


def _accept(node: TagNode) -> None:
    node.decide(node.listed()["PETG"], "accept")


def _reject(node: TagNode) -> None:
    node.decide(node.listed()["PETG"], "reject")


@pytest.mark.parametrize("joins", [False, True])
@pytest.mark.parametrize("decide", [_accept, _reject])
def test_what_the_owner_decided_about_a_suggestion_is_a_change(
    suggesting: TagNode, incoming: Incoming, decide: Callable[[TagNode], None], joins: bool
) -> None:
    page, model_id = _add_new_model(incoming)

    if joins:
        page = _add_to(incoming, model_id)

    _generate(suggesting)
    decide(suggesting)

    refused = _take_back(incoming, page)

    assert (refused.status_code, refused.json()["code"]) == (409, "changed_since_added")
