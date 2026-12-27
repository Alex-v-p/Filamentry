"""Tags that AI adds by itself: only new ones, marked, logged and undone as one step."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

import pytest

from filamentry.activity.contracts import OWNER, ActorType, UndoAvailability
from filamentry.ai import proposals
from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_ai_history_support import entries_of
from tests.test_ai_tags_support import TagNode, node

pytestmark = pytest.mark.postgres
__all__ = ["node"]

ALLOWED = "Added by AI without asking, as you allowed. Based on its name."


@pytest.fixture
def comb(node: TagNode) -> UUID:
    """ "cable" and "desk" were added by AI."""
    node.set_controls(auto_accept_tags=True)
    node.tags = {"Comb": ["cable", "desk"]}
    model_id = node.add("Comb", colours=("Black",), tags=("mine",))
    node.ask(model_id, rules=True)

    return model_id


def _change(node: TagNode, verb: str, *suggestions: Any) -> Any:
    return node.post(
        f"/automatic-tags/{verb}", {"suggestion_ids": [one["id"] for one in suggestions]}
    )


def test_only_new_ai_tags_are_added_and_marked(node: TagNode, comb: UUID) -> None:
    """D8, criterion 7."""
    added = node.listed("added")

    assert added.keys() == {"cable", "desk"}
    assert all(one["is_automatic"] for one in added.values())
    # A rule always asks.
    assert node.listed().keys() == {"PETG"}
    assert node.own_tags(comb) == ["cable", "desk", "mine"]

    with node.factory() as session:
        entries = [one for one in entries_of(session, comb) if one.actor_type is ActorType.AI]
        assert [one.action for one in entries] == ["ai.proposal_accepted"] * 2
        assert {written_out(one.sentence) for one in entries} == {
            'Added the tag "cable" to [Comb]',
            'Added the tag "desk" to [Comb]',
        }
        assert {written_out(one.detail) for one in entries} == {ALLOWED}


def test_it_is_off_at_the_start_and_leaves_what_waits_alone(node: TagNode) -> None:
    node.tags = {"Comb": ["cable"]}
    model_id = node.add("Comb")
    node.ask(model_id)
    assert (node.own_tags(model_id), node.listed("added")) == ([], {})

    node.set_controls(auto_accept_tags=True)
    node.tags = {"Comb": ["cable", "desk"]}
    node.ask(model_id)
    assert node.listed().keys() == {"cable"}
    assert node.own_tags(model_id) == ["desk"]


@pytest.mark.parametrize("is_on_at_start", [False, True])
def test_the_switch_counts_at_the_start_of_the_run_and_when_it_saves(
    node: TagNode, is_on_at_start: bool
) -> None:
    node.set_controls(auto_accept_tags=is_on_at_start)
    node.tags = {"Comb": ["cable"]}
    model_id = node.add("Comb")
    node.meanwhile = lambda name: node.set_controls(auto_accept_tags=not is_on_at_start)
    node.ask(model_id)

    assert node.own_tags(model_id) == []
    assert node.listed().keys() == {"cable"}


def test_a_model_with_only_own_tags_gets_none(node: TagNode) -> None:
    node.set_controls(auto_accept_tags=True)
    node.tags = {"Comb": ["cable"]}
    model_id = node.add("Comb")
    # Turned on while the AI was thinking.
    node.meanwhile = lambda name: node.keep_own_tags(model_id)
    node.ask(model_id)

    assert node.own_tags(model_id) == []


def test_undo_put_back_and_undo_again(node: TagNode, comb: UUID) -> None:
    cable = node.listed("added")["cable"]
    sentences = []

    for verb, is_there in (("undo", False), ("put-back", True), ("undo", False)):
        done = _change(node, verb, cable)
        assert done["changed"] == 1
        # The same request twice changes nothing.
        assert _change(node, verb, cable)["changed"] == 0
        assert ("cable" in node.own_tags(comb)) is is_there
        assert ("cable" in node.listed("added")) is is_there
        assert ("cable" in node.listed("rejected")) is not is_there

        with node.factory() as session:
            entry = next(
                one for one in entries_of(session, comb) if one.id == UUID(done["event_id"])
            )
            sentences.append(written_out(entry.sentence))

    assert sentences == [
        'Undid the tag "cable" on [Comb]',
        'Put back the tag "cable" on [Comb]',
        'Undid the tag "cable" on [Comb]',
    ]

    node.ask(comb)
    assert "cable" not in node.own_tags(comb)


def test_several_are_one_step(node: TagNode, comb: UUID) -> None:
    added = node.listed("added")
    done = _change(node, "undo", *added.values())

    assert done["changed"] == 2
    assert node.own_tags(comb) == ["mine"]

    with node.factory() as session:
        entry = the_entry(session, "ai.tags_removed")
        assert entry.id == UUID(done["event_id"])
        assert written_out(entry.sentence) == "Removed 2 tags added by AI"
        assert '"cable" of Comb' in written_out(entry.detail)
        assert comb in {item.id for item in entry.items}

    assert _change(node, "put-back", *added.values())["changed"] == 2
    assert node.own_tags(comb) == ["cable", "desk", "mine"]
    assert node.listed("added").keys() == {"cable", "desk"}


def test_one_of_several_can_be_put_back(node: TagNode, comb: UUID) -> None:
    added = node.listed("added")
    _change(node, "undo", *added.values())
    _change(node, "put-back", added["desk"])

    assert node.own_tags(comb) == ["desk", "mine"]

    with node.factory() as session:
        check_entry(
            the_entry(session, "ai.proposal_put_back"),
            reads='Put back the tag "desk" on [Comb]',
            under="Tags: mine to desk, mine.",
            own={comb: ('You put back the tag "desk"', "Tags: mine to desk, mine.")},
        )


def test_keep_as_mine_takes_the_mark_away_and_can_be_undone(node: TagNode, comb: UUID) -> None:
    added = node.listed("added")
    kept = _change(node, "keep", *added.values())

    assert (kept["changed"], len(kept["event_ids"])) == (2, 2)
    assert node.listed("added") == {}
    assert _change(node, "undo", *added.values())["changed"] == 0
    assert node.own_tags(comb) == ["cable", "desk", "mine"]

    with unit_of_work(node.factory) as session:
        library.undo(session, OWNER, UUID(kept["event_ids"][0]))

    assert len(node.listed("added")) == 1


def _type_over_it(node: TagNode, model_id: UUID) -> None:
    node.remove_tag(model_id, "cable")
    node.add_tag(model_id, "cable")


@pytest.mark.parametrize(
    ("change", "is_rejected"),
    [(lambda node, model_id: node.remove_tag(model_id, "cable"), True), (_type_over_it, False)],
)
def test_what_the_owner_does_to_the_tag_himself_ends_the_mark(
    node: TagNode, comb: UUID, change: Callable[[TagNode, UUID], None], is_rejected: bool
) -> None:
    change(node, comb)

    assert "cable" not in node.listed("added")
    assert ("cable" in node.listed("rejected")) is is_rejected


def _tag_named(node: TagNode, name: str) -> Any:
    with node.factory() as session:
        return next(one for one in library.list_tags(session).tags if one.name == name)


def _rename(node: TagNode, model_id: UUID) -> UUID | None:
    tag = _tag_named(node, "cable")

    with unit_of_work(node.factory) as session:
        return library.rename_tag(
            session, OWNER, tag.id, "cable management", version=tag.version
        ).event_id


def _merge(node: TagNode, model_id: UUID) -> UUID | None:
    """Into a tag that this model doesn't have yet."""
    node.add("Tray", tags=("cable management",))
    tag, into = _tag_named(node, "cable"), _tag_named(node, "cable management")

    with unit_of_work(node.factory) as session:
        return library.merge_tags(session, OWNER, tag.id, into.id).event_id


def _merge_into_own(node: TagNode, model_id: UUID) -> UUID | None:
    tag, into = _tag_named(node, "cable"), _tag_named(node, "mine")

    with unit_of_work(node.factory) as session:
        return library.merge_tags(session, OWNER, tag.id, into.id).event_id


def _lock(node: TagNode, model_id: UUID) -> UUID | None:
    with unit_of_work(node.factory) as session:
        return library.set_tag_lock(session, OWNER, model_id, "cable", True)


@pytest.mark.parametrize(
    ("change", "own"),
    [
        (_rename, ["cable management", "mine"]),
        (_merge, ["cable management", "mine"]),
        (_merge_into_own, ["mine"]),
        (_lock, ["cable", "mine"]),
    ],
)
@pytest.mark.parametrize("is_listed_first", [True, False])
def test_a_tag_that_he_renamed_merged_or_locked_is_never_undone(
    node: TagNode,
    comb: UUID,
    change: Callable[[TagNode, UUID], UUID | None],
    own: list[str],
    is_listed_first: bool,
) -> None:
    added = node.listed("added")
    event_id = change(node, comb)

    if is_listed_first:
        assert node.listed("added").keys() == {"desk"}

    assert _change(node, "undo", added["cable"])["changed"] == 0
    # "Undo all" of a page that still showed both.
    assert _change(node, "undo", *added.values())["changed"] == 1
    assert node.own_tags(comb) == own
    assert _change(node, "put-back", *added.values())["changed"] == 1
    assert node.own_tags(comb) == sorted([*own, "desk"])
    assert node.listed("added").keys() == {"desk"}

    # Taking his change back makes it "Added by AI" again.
    assert event_id is not None

    with unit_of_work(node.factory) as session:
        library.undo(session, OWNER, event_id)

    assert node.listed("added").keys() == {"cable", "desk"}


@pytest.mark.parametrize("change", [_rename, _merge, _merge_into_own])
def test_renaming_a_tag_of_ai_makes_what_waits_older_data(
    node: TagNode, comb: UUID, change: Callable[[TagNode, UUID], UUID | None]
) -> None:
    """D8, "Older data": a tag that he renames by hand counts, one that AI added doesn't."""
    node.set_controls(auto_accept_tags=False)
    node.tags = {"Comb": ["holder"]}
    node.ask(comb)
    assert node.listed()["holder"]["changed_since"] is None

    change(node, comb)
    waiting = node.listed()["holder"]
    assert waiting["changed_since"] == "tags"
    assert node.decide(waiting, "accept")["error_code"] == "changed_since_suggested"

    # "Look again" is based on the tags of now.
    node.ask(comb)
    assert node.listed()["holder"]["changed_since"] is None


def test_the_history_can_undo_it_and_put_it_back(node: TagNode, comb: UUID) -> None:
    """What ``ai/undoing.py`` registers for these entries."""
    with node.factory() as session:
        entry = next(
            one
            for one in entries_of(session, comb)
            if written_out(one.sentence) == 'Added the tag "cable" to [Comb]'
        )
        assert entry.undo.availability is UndoAvailability.POSSIBLE

    with unit_of_work(node.factory) as session:
        shown = proposals.preview_undo(session, entry.id)

    assert shown.changes == {"tags": {"from": ["cable", "desk", "mine"], "to": ["desk", "mine"]}}
    assert "cable" in node.own_tags(comb)

    with unit_of_work(node.factory) as session:
        undone_id = proposals.undo_entry(session, OWNER, entry.id).event_id

    assert undone_id is not None
    assert "cable" not in node.own_tags(comb)

    with unit_of_work(node.factory) as session:
        proposals.undo_entry(session, OWNER, undone_id)

    assert "cable" in node.listed("added")
