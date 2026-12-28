"""What the owner decides about a suggested tag, and that a refused one stays away."""

from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import pytest

from filamentry.activity.contracts import OWNER, ActivityOutcome
from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from filamentry.library.contracts import Filament
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_ai_history_support import entries_of, rename
from tests.test_ai_tags_support import TagNode, node

pytestmark = pytest.mark.postgres
__all__ = ["node"]


@pytest.fixture
def rail(node: TagNode) -> UUID:
    """ "bracket" from AI, and "PETG" and "two colours" from rules."""
    node.tags = {"NAS drive rail": ["bracket"]}
    model_id = node.add("NAS drive rail", colours=("Black", "White"), tags=("fit test",))
    node.ask(model_id, rules=True)

    return model_id


def test_the_page_shows_ai_before_rules_with_their_reasons(node: TagNode, rail: UUID) -> None:
    page = node.page()
    (model,) = page["items"]

    assert [one["maker"] for one in model["suggestions"]] == ["ai", "rule", "rule"]
    assert model["own_tags"] == ["fit test"]
    assert page["counts"] == {"review": 3, "ai": 1, "rules": 2, "rejected": 0, "added": 0}

    def reason(tag: str) -> str:
        parts = node.listed()[tag]["reason"]
        return "".join(part.get("text") or part.get("value") for part in parts)

    assert reason("two colours") == "The file uses Black and White"
    assert reason("bracket") == "From its name"
    assert node.listed("ai").keys() == {"bracket"}
    assert node.listed("rules").keys() == {"PETG", "two colours"}


@pytest.mark.parametrize("tag", ["bracket", "PETG"])
def test_accepting_twice_adds_once_and_undo_opens_it_again(
    node: TagNode, rail: UUID, tag: str
) -> None:
    waiting = node.listed()[tag]

    for _ in range(2):
        result = node.decide(waiting, "accept")
        assert (result["error_code"], result["suggestion"]["state"]) == (None, "accepted")

    assert sorted(node.own_tags(rail)) == sorted(["fit test", tag])
    assert tag not in node.listed()

    for _ in range(2):
        assert node.decide(waiting, "undo")["suggestion"]["state"] == "open"

    assert node.own_tags(rail) == ["fit test"]
    assert tag in node.listed()
    # And once more, so that nothing of the first round is in the way.
    assert node.decide(waiting, "accept")["error_code"] is None
    assert tag in node.own_tags(rail)


def test_undo_leaves_an_accepted_tag_that_he_renamed(node: TagNode, rail: UUID) -> None:
    waiting = node.listed()["bracket"]
    node.decide(waiting, "accept")

    with unit_of_work(node.factory) as session:
        tag = next(one for one in library.list_tags(session).tags if one.name == "bracket")
        library.rename_tag(session, OWNER, tag.id, "drive bracket", version=tag.version)

    assert node.decide(waiting, "undo")["error_code"] == "not_undoable"
    assert node.own_tags(rail) == ["drive bracket", "fit test"]


def test_undo_rolls_back_the_batch_when_the_owner_has_put_a_tag_back(
    node: TagNode, rail: UUID
) -> None:
    waiting = node.listed()
    for tag in ("bracket", "PETG"):
        assert node.decide(waiting[tag], "accept")["error_code"] is None

    node.remove_tag(rail, "PETG")
    node.add_tag(rail, "PETG")
    decisions = [
        {"suggestion_id": waiting[tag]["id"], "decision": "undo"} for tag in ("bracket", "PETG")
    ]
    reply = node.post("/tag-suggestions/decide", {"decisions": decisions})

    assert all(result["error_code"] for result in reply["results"])
    assert set(node.own_tags(rail)) == {"bracket", "PETG", "fit test"}


def test_one_undo_can_take_back_two_hundred_tag_decisions(node: TagNode) -> None:
    models = [node.add(f"Clip {number}", colours=("Black", "White")) for number in range(100)]
    node.ask(*models, rules=True, ai=False)
    page = node.client.get("/api/v1/ai/tag-suggestions", params={"limit": 100}).json()
    ids = [row["id"] for model in page["items"] for row in model["suggestions"]]
    assert len(ids) == 200

    def change(decision: str, selected: list[str]) -> list[dict[str, Any]]:
        reply = node.post(
            "/tag-suggestions/decide",
            {"decisions": [{"suggestion_id": tag_id, "decision": decision} for tag_id in selected]},
        )
        results: list[dict[str, Any]] = reply["results"]

        return results

    accepted = change("accept", ids)
    assert all(result["error_code"] is None for result in accepted)
    refused = change("undo", [*ids[:-1], str(uuid4())])
    assert len(refused) == 200 and all(result["error_code"] for result in refused)
    assert all(set(node.own_tags(model)) == {"PETG", "two colours"} for model in models)

    undone = change("undo", ids)
    assert len(undone) == 200 and all(result["error_code"] is None for result in undone)
    assert all(node.own_tags(model) == [] for model in models)


def _reject(node: TagNode, model_id: UUID, tag: str) -> None:
    node.decide(node.listed()[tag], "reject")


def _accept_and_remove(node: TagNode, model_id: UUID, tag: str) -> None:
    node.decide(node.listed()[tag], "accept")
    node.remove_tag(model_id, tag)


def _change(node: TagNode, model_id: UUID, tag: str) -> None:
    node.decide(node.listed()[tag], "change", "drive bracket")


def _remove_in_the_library(node: TagNode, model_id: UUID, tag: str) -> None:
    node.remove_tag(model_id, tag)


@pytest.mark.parametrize("tag", ["bracket", "two colours"])
@pytest.mark.parametrize("adds_by_itself", [False, True])
@pytest.mark.parametrize("refuse", [_reject, _accept_and_remove, _change, _remove_in_the_library])
def test_a_refused_tag_does_not_come_back_until_it_is_allowed_again(
    node: TagNode,
    rail: UUID,
    refuse: Callable[[TagNode, UUID, str], None],
    adds_by_itself: bool,
    tag: str,
) -> None:
    refuse(node, rail, tag)
    refused = node.listed("rejected")[tag]
    own_tags = node.own_tags(rail)
    node.set_controls(auto_accept_tags=adds_by_itself)
    # Also in another spelling, from whichever maker.
    node.tags = {"NAS drive rail": [tag, tag.upper(), tag.replace(" ", "")]}
    node.ask(rail, rules=True)

    assert tag not in node.listed()
    assert node.own_tags(rail) == own_tags

    node.set_controls(auto_accept_tags=False)
    node.post("/tag-suggestions/allow-again", {"suggestion_ids": [refused["id"]]})
    assert tag not in node.listed("rejected")
    node.ask(rail, rules=True)
    again = node.listed()[tag]
    assert node.decide(again, "accept")["error_code"] is None
    assert tag in node.own_tags(rail)


def test_allowing_again_can_be_undone(node: TagNode, rail: UUID) -> None:
    node.decide(node.listed()["bracket"], "reject")
    refused = node.listed("rejected")["bracket"]
    body = {"suggestion_ids": [refused["id"]]}

    assert node.post("/tag-suggestions/allow-again", body) == {"allowed": 1}
    assert node.post("/tag-suggestions/allow-again", body) == {"allowed": 0}
    assert node.decide(refused, "undo")["suggestion"]["state"] == "rejected"
    node.ask(rail)
    assert "bracket" not in node.listed()


@pytest.mark.parametrize("tag", ["bracket", "PETG"])
def test_an_undone_rejection_waits_again(node: TagNode, rail: UUID, tag: str) -> None:
    waiting = node.listed()[tag]
    node.decide(waiting, "reject")
    node.decide(waiting, "undo")

    assert tag in node.listed()
    assert node.decide(waiting, "accept")["error_code"] is None
    assert tag in node.own_tags(rail)


@pytest.mark.parametrize("tag", ["bracket", "PETG"])
def test_a_changed_word_is_the_owners_own_and_can_be_undone(
    node: TagNode, rail: UUID, tag: str
) -> None:
    waiting = node.listed()[tag]
    changed = node.decide(waiting, "change", "drive  bracket")["suggestion"]

    assert (changed["state"], changed["changed_to"]) == ("changed", "drive bracket")
    assert node.own_tags(rail) == ["drive bracket", "fit test"]
    assert node.listed("rejected")[tag]["changed_to"] == "drive bracket"

    node.decide(waiting, "undo")
    assert node.own_tags(rail) == ["fit test"]
    assert tag in node.listed()


def test_changing_only_the_capitals_is_accepting(node: TagNode, rail: UUID) -> None:
    result = node.decide(node.listed()["bracket"], "change", "Bracket")

    assert result["suggestion"]["state"] == "accepted"
    assert "Bracket" in node.own_tags(rail)
    assert node.listed("rejected") == {}


def test_one_word_for_several_tags_is_added_once(node: TagNode, rail: UUID) -> None:
    decisions = [
        {"suggestion_id": one["id"], "decision": "change", "tag": "rail"}
        for one in node.listed().values()
    ]
    results = node.post("/tag-suggestions/decide", {"decisions": decisions})["results"]

    assert [one["error_code"] for one in results] == [None] * 3
    assert node.own_tags(rail) == ["fit test", "rail"]
    assert node.listed() == {}


def test_a_tag_that_is_there_in_another_spelling_adds_nothing(node: TagNode) -> None:
    """D8, criterion 37."""
    node.tags = {"Hook": ["wallmount"]}
    model_id = node.add("Hook")
    node.ask(model_id)
    node.add_tag(model_id, "wall mount")
    waiting = node.listed()["wallmount"]
    # The tag he typed makes it older data; "Look again" suggests nothing that is there already.
    assert waiting["changed_since"] == "tags"
    assert node.decide(waiting, "accept")["error_code"] == "changed_since_suggested"


@pytest.mark.parametrize("maker", ["ai", "rule"])
def test_accepting_what_the_model_got_meanwhile_closes_it_as_accepted(
    node: TagNode, maker: str
) -> None:
    """The tag came there by accepting another suggestion, which makes nothing older data."""
    node.tags = {"Clip": ["p e t g", "wall"]}
    model_id = node.add("Clip", colours=("Black",) if maker == "rule" else ())
    node.ask(model_id, rules=maker == "rule")
    tag = "PETG" if maker == "rule" else "p e t g"
    waiting = node.listed()
    # His own word for the other one is this very tag, written differently.
    node.decide(waiting["wall"], "change", "pet g")
    result = node.decide(waiting[tag], "accept")

    assert result["error_code"] is None
    assert result["message"] == "It already has “pet g”."
    assert result["suggestion"]["state"] == "accepted"
    assert node.own_tags(model_id) == ["pet g"]
    assert tag not in node.listed("rejected")
    assert node.decide(waiting[tag], "undo")["error_code"] == "not_undoable"


def test_the_first_decision_counts_on_two_devices(node: TagNode, rail: UUID) -> None:
    waiting = node.listed()
    node.decide(waiting["bracket"], "accept")
    node.decide(waiting["PETG"], "reject")

    refused = node.decide(waiting["bracket"], "reject")
    assert (refused["error_code"], refused["suggestion"]["state"]) == (
        "already_accepted",
        "accepted",
    )
    assert node.decide(waiting["PETG"], "accept")["error_code"] == "already_rejected"
    assert node.own_tags(rail) == ["bracket", "fit test"]


def test_a_decision_after_a_newer_run_counts_for_the_same_tag_only(node: TagNode) -> None:
    node.tags = {"Tray": ["storage", "box"]}
    model_id = node.add("Tray")
    node.ask(model_id)
    older = node.listed()
    node.tags = {"Tray": ["storage", "desk"]}
    node.ask(model_id)

    result = node.decide(older["storage"], "accept")
    assert result["error_code"] is None
    assert result["suggestion"]["id"] != older["storage"]["id"]

    assert node.decide(older["box"], "accept")["error_code"] == "suggestion_changed"
    assert node.own_tags(model_id) == ["storage"]


def test_each_decision_is_saved_by_itself(node: TagNode, rail: UUID) -> None:
    waiting = node.listed()
    unknown = {"suggestion_id": str(rail), "decision": "accept", "tag": None}
    good = {"suggestion_id": waiting["bracket"]["id"], "decision": "accept", "tag": None}
    body = {"decisions": [unknown, good]}
    first = node.post("/tag-suggestions/decide", body, key="decide-both")
    again = node.post("/tag-suggestions/decide", body, key="decide-both")

    assert first == again
    assert [one["error_code"] for one in first["results"]] == ["not_found", None]
    assert "bracket" in node.own_tags(rail)


# ── Older data ──────────────────────────────────────────────────────────────────────────────────
def test_accepting_one_leaves_the_others_acceptable_and_an_own_tag_does_not(
    node: TagNode, rail: UUID
) -> None:
    """D8, criterion 25."""
    node.decide(node.listed()["PETG"], "accept")
    assert node.listed()["bracket"]["changed_since"] is None

    node.add_tag(rail, "drawer")
    page = node.page()
    waiting = node.listed()
    assert waiting["bracket"]["changed_since"] == "tags"
    # Rules are worked out again at once; older data isn't counted.
    assert waiting["two colours"]["changed_since"] is None
    assert page["counts"]["review"] == 1
    refused = node.decide(waiting["bracket"], "accept")
    assert refused["error_code"] == "changed_since_suggested"

    node.ask(rail)
    assert node.decide(node.listed()["bracket"], "accept")["error_code"] is None


def test_a_renamed_model_makes_it_older_data_and_dropping_is_not_remembered(
    node: TagNode, rail: UUID
) -> None:
    """D8, criterion 18."""
    with unit_of_work(node.factory) as session:
        rename(session, rail, "Disk sled")

    waiting = node.listed()["bracket"]
    assert waiting["changed_since"] == "name"
    assert node.decide(waiting, "accept")["error_code"] == "changed_since_suggested"
    assert node.decide(waiting, "drop")["suggestion"]["state"] == "dropped"
    assert "bracket" not in node.listed()
    assert "bracket" not in node.listed("rejected")

    node.tags = {"Disk sled": ["bracket"]}
    node.ask(rail)
    assert node.listed()["bracket"]["changed_since"] is None


def test_a_rule_that_no_longer_holds_goes_and_a_new_one_comes(node: TagNode) -> None:
    model_id = node.add("Label", colours=("Black", "White"))
    node.ask(model_id, rules=True, ai=False)
    assert node.listed().keys() == {"PETG", "two colours"}

    with unit_of_work(node.factory) as session:
        (part,) = library.parts_of(session, model_id)
        library.set_part_filaments(session, OWNER, part.part_id, [Filament("PLA", "Black")])

    assert node.listed().keys() == {"PLA"}


# ── Keep my own tags, archived, deleted ─────────────────────────────────────────────────────────
def test_keep_my_own_tags_hides_and_stops_suggestions_until_it_is_off(
    node: TagNode, rail: UUID
) -> None:
    node.keep_own_tags(rail)
    waiting = node.page()

    assert (waiting["items"], waiting["counts"]["review"]) == ([], 0)
    started = node.ask(rail, rules=True)
    assert (started["from_rules"], started["run"]) == (0, None)

    node.keep_own_tags(rail, False)
    assert node.listed().keys() == {"bracket", "PETG", "two colours"}


def test_an_archived_model_leaves_the_list_and_comes_back(node: TagNode, rail: UUID) -> None:

    for archived, number in ((True, 0), (False, 3)):
        with unit_of_work(node.factory) as session:
            library.set_archived(session, OWNER, rail, archived)

        assert len(node.listed()) == number


def test_the_model_page_shows_the_same(node: TagNode, rail: UUID) -> None:
    answer: Any = node.client.get(f"/api/v1/ai/models/{rail}/suggestions").json()

    assert {one["tag"] for one in answer["tags"]} == {"bracket", "PETG", "two colours"}
    assert (answer["description"], answer["description_run"]) == (None, None)


# ── The history ─────────────────────────────────────────────────────────────────────────────────
def test_accepting_and_rejecting_read_as_steps_of_the_request(node: TagNode) -> None:
    node.tags = {"Comb": ["cable", "desk"]}
    comb = node.add("Comb")
    tray = node.add("Tray")
    node.ask(comb, tray)
    waiting = node.listed()
    node.decide(waiting["cable"], "accept")
    node.decide(waiting["desk"], "reject")

    with node.factory() as session:
        entries = {entry.action: entry for entry in entries_of(session, comb)}
        check_entry(
            entries["ai.proposal_proposed"],
            reads="Suggested the tags ?cable? ?desk? for [Comb]",
            under="Based on its name.",
            own={comb: ("AI suggested the tags ?cable? ?desk?", "Based on its name.")},
        )
        assert (
            written_out(entries["ai.proposal_accepted"].sentence) == "Accepted #cable# for [Comb]"
        )
        rejected = entries["ai.proposal_rejected"]
        assert written_out(rejected.sentence) == "Rejected ?desk? for [Comb]"
        assert rejected.outcome is ActivityOutcome.REJECTED
        assert len({entries[name].correlation_id for name in entries if name[:3] == "ai."}) == 1


def test_a_rejection_taken_back_has_its_own_entry(node: TagNode, rail: UUID) -> None:
    node.decide(node.listed()["PETG"], "reject")
    refused = node.listed("rejected")["PETG"]
    node.post("/tag-suggestions/allow-again", {"suggestion_ids": [refused["id"]]})

    with node.factory() as session:
        check_entry(
            the_entry(session, "ai.tag_allowed_again"),
            reads='Allowed the tag "PETG" for [NAS drive rail] again',
            linked={rail},
            own={rail: ('You allowed the tag "PETG" again', "")},
        )
