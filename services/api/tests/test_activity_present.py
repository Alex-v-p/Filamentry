"""How an entry reads now: answered, about something that is gone, or partly corrected later."""

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity.contracts import (
    APP,
    OWNER,
    ActivityEntry,
    ActivityEvent,
    ActivityOutcome,
    ActivityResult,
    LinkedItem,
    UndoRule,
)
from filamentry.activity.sentences import amount
from filamentry.core.ids import new_id
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry, Waiting
from tests.test_activity_history_support import (
    ACTIVITY,
    Factory,
    ask,
    entry,
    record,
    registered,
)
from tests.test_activity_sentences_support import the_entry
from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

LABEL = LinkedItem("print", new_id(), "Two-tone label")
CLIP = LinkedItem("print", new_id(), "Test clip")
WHITE = LinkedItem("spool", new_id(), "White", code="W-02")


def _ended(outcome: ActivityOutcome, item: LinkedItem = LABEL) -> ActivityEvent:
    return ActivityEvent(
        APP,
        "print.ended",
        "print",
        item.id,
        sentence=t"{item} ended",
        outcome=outcome,
        sample=True,
    )


WEIGHED = ActivityEvent(
    OWNER,
    "spool.weighed",
    "spool",
    WHITE.id,
    sentence=t"Weighed {WHITE}",
    detail=t"For {LABEL}.",
    undo=UndoRule(possible=True),
)


class _World:
    """What the other modules know now."""

    def __init__(self) -> None:
        self.answers: dict[UUID, Waiting] = {}  # by print
        self.known: dict[UUID, bool | None] = {LABEL.id: True, CLIP.id: False, WHITE.id: True}

    def questions(self, _: Session, entries: Sequence[ActivityEntry]) -> Mapping[UUID, Waiting]:
        return {
            one.id: self.answers[one.target_id] for one in entries if one.target_id in self.answers
        }

    def find(self, _: Session, ids: Collection[UUID]) -> Mapping[UUID, bool | None]:
        return {one: self.known[one] for one in ids if one in self.known}


def _never(*_: object) -> UndoEffect:
    raise AssertionError("Nothing may reach the handler.")


@pytest.fixture
def world(client: TestClient) -> Iterator[_World]:
    found = _World()
    registry = UndoRegistry()
    registry.add(["spool.weighed"], UndoHandler(preview=_never, undo=_never))
    registry.add_still_waiting(["print.ended"], found.questions)
    registry.add_items("print", found.find)
    registry.add_items("spool", found.find)

    with registered(client, registry):
        yield found


# --- Waiting for you ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stored", "answer", "result", "is_waiting"),
    [
        (ActivityOutcome.SEEN, Waiting.OPEN, ActivityResult.PROPOSED, True),
        (ActivityOutcome.SEEN, Waiting.ACCEPTED, ActivityResult.SUCCEEDED, False),
        (ActivityOutcome.PROPOSED, Waiting.REJECTED, ActivityResult.REJECTED, False),
        (ActivityOutcome.PROPOSED, Waiting.OVER, ActivityResult.SEEN, False),
        # How the print ended stays true, whether or not the owner said how it went.
        (ActivityOutcome.FAILED, Waiting.OPEN, ActivityResult.FAILED, True),
        (ActivityOutcome.CANCELLED, Waiting.ACCEPTED, ActivityResult.CANCELLED, False),
        # Nobody can tell: as it was stored.
        (ActivityOutcome.PROPOSED, None, ActivityResult.PROPOSED, True),
        (ActivityOutcome.SEEN, None, ActivityResult.SEEN, False),
    ],
)
def test_an_entry_reads_as_its_question_was_answered(
    client: TestClient,
    session_factory: Factory,
    world: _World,
    stored: ActivityOutcome,
    answer: Waiting | None,
    result: ActivityResult,
    is_waiting: bool,
) -> None:
    [ended] = record(session_factory, _ended(stored))

    if answer is not None:
        world.answers[LABEL.id] = answer

    shown = entry(client, ended)

    assert (shown["result"], shown["is_waiting"]) == (result, is_waiting)
    assert shown["outcome"] == stored

    # The filter finds it under what it reads, and under nothing else.
    for one in ActivityResult:
        found = 1 if one is result else 0
        assert ask(client, result=one)["total"] == found
        assert ask(client, "/days", result=one)["totals"]["total"] == found


# --- Gone -----------------------------------------------------------------------------------------


def _kinds_of_parts(parts: Sequence[Mapping[str, Any]]) -> list[str]:
    return [part["type"] for part in parts]


def test_what_is_gone_has_no_link_no_question_and_no_undo(
    client: TestClient, session_factory: Factory, world: _World
) -> None:
    [ended] = record(session_factory, _ended(ActivityOutcome.PROPOSED))
    [weighed] = record(session_factory, WEIGHED)
    world.answers[LABEL.id] = Waiting.OPEN

    assert entry(client, weighed)["undo"]["availability"] == "possible"
    assert _kinds_of_parts(entry(client, weighed)["sentence"]) == ["text", "link"]

    # Removing the demo data takes both, without an entry for each.
    world.known = {CLIP.id: False}
    shown = entry(client, weighed)

    assert shown["sentence"][1] == {"type": "text", "text": "White W-02"}
    assert "link" not in _kinds_of_parts(shown["detail"])
    assert {item["is_gone"] for item in shown["items"]} == {True}
    assert (shown["undo"]["availability"], shown["undo"]["reason"]) == (
        "impossible",
        "demo_removed",
    )
    assert client.post(f"{ACTIVITY}/{weighed}/undo").json()["context"]["reason"] == "demo_removed"

    over = entry(client, ended)
    assert (over["result"], over["is_waiting"]) == ("seen", False)
    assert ask(client, result="proposed")["total"] == 0

    # Loading it again brings the same things back, so the entries lead there again.
    world.known = {LABEL.id: True, CLIP.id: False, WHITE.id: True}
    assert _kinds_of_parts(entry(client, weighed)["sentence"]) == ["text", "link"]


def test_an_entry_about_something_else_keeps_its_undo_and_other_links(
    client: TestClient, session_factory: Factory, world: _World
) -> None:
    [weighed] = record(session_factory, WEIGHED)
    del world.known[LABEL.id]

    shown = entry(client, weighed)

    assert shown["undo"]["availability"] == "possible"
    assert _kinds_of_parts(shown["sentence"]) == ["text", "link"]
    assert _kinds_of_parts(shown["detail"]) == ["text", "text", "text"]


def test_what_the_owner_deleted_did_not_go_with_the_demo(
    client: TestClient, session_factory: Factory, world: _World
) -> None:
    [weighed] = record(session_factory, WEIGHED)
    record(
        session_factory,
        ActivityEvent(OWNER, "spool.deleted", "spool", WHITE.id, sentence=t"Deleted {WHITE}"),
    )
    del world.known[WHITE.id]

    assert entry(client, weighed)["undo"]["reason"] == "not_offered"


def test_a_suggestion_says_whether_the_thing_is_there_and_a_sample(
    client: TestClient, session_factory: Factory, world: _World
) -> None:
    record(session_factory, WEIGHED)

    def white() -> tuple[bool, bool | None]:
        [found] = ask(client, "/suggestions", text="w-02")

        return found["is_gone"], found["is_demo"]

    assert white() == (False, True)

    del world.known[WHITE.id]
    assert white() == (True, None)


def test_that_the_demo_data_was_removed_comes_before_every_other_reason(
    client: TestClient, session_factory: Factory, world: _World
) -> None:
    late = replace(WEIGHED, undo=UndoRule(possible=False, reason="newer_weighing"))
    [weighed] = record(session_factory, late)
    assert entry(client, weighed)["undo"]["reason"] == "newer_weighing"

    del world.known[WHITE.id]

    assert entry(client, weighed)["undo"]["reason"] == "demo_removed"


# --- Samples --------------------------------------------------------------------------------------


def test_a_sample_entry_about_a_setting_never_has_an_undo(
    client: TestClient, session_factory: Factory
) -> None:
    switched = ActivityEvent(
        OWNER, "settings.changed", "settings", None, "Off to on.", undo=UndoRule(possible=True)
    )
    [own] = record(session_factory, switched)
    [sample] = record(session_factory, replace(switched, sample=True))

    assert entry(client, own)["undo"]["availability"] == "possible"
    assert entry(client, sample)["undo"]["reason"] == "sample_entry"
    assert client.post(f"{ACTIVITY}/{sample}/undo").json()["context"]["reason"] == "sample_entry"


# --- Several prints in one entry ------------------------------------------------------------------


def _accepted_together() -> ActivityEvent:
    named = [t"{LABEL} {amount(Decimal('1209'))}", t"{CLIP} {amount(Decimal('12.7'))}"]

    return ActivityEvent(
        OWNER,
        "ledger.consumed_together",
        "attempt",
        None,
        sentence="Accepted the estimates of 2 prints",
        detail=t"{named}.",
        items=(LABEL, CLIP, WHITE),
    )


def _plain(parts: Sequence[Mapping[str, Any]]) -> str:
    return "".join(part.get("text") or part["name"] for part in parts)


def test_a_shared_entry_says_which_of_its_prints_were_corrected_later(
    client: TestClient, session_factory: Factory
) -> None:
    [together] = record(session_factory, _accepted_together())
    correction = ActivityEvent(
        OWNER,
        "ledger.corrected",
        "attempt",
        CLIP.id,
        "Corrected the print.",
        corrects_event_id=together,
        undo=UndoRule(possible=True),
    )
    before = entry(client, together)

    assert (before["result"], before["corrected_count"]) == ("succeeded", None)
    line = _plain(before["detail"])

    [corrected] = record(session_factory, correction)
    shown = entry(client, together)

    assert shown["corrected_count"] == {"corrected": 1, "total": 2}
    assert _plain(shown["detail"]) == line.replace("12.7 g", "12.7 g, corrected later")
    assert {item["name"]: item["corrected_by_event_id"] for item in shown["items"]} == {
        "Two-tone label": None,
        "Test clip": str(corrected),
        "White": None,
    }

    [other] = record(session_factory, replace(correction, target_id=LABEL.id))
    assert entry(client, together)["corrected_count"] == {"corrected": 2, "total": 2}
    # The filter finds an entry with some of them, and with all of them.
    assert [one["id"] for one in ask(client, result="corrected")["items"]] == [str(together)]

    undone = ActivityEvent(OWNER, "ledger.undone", "attempt", LABEL.id, "Undid it.")
    record(session_factory, replace(undone, undoes_event_id=other))
    assert entry(client, together)["corrected_count"] == {"corrected": 1, "total": 2}
    assert [one["id"] for one in ask(client, result="corrected")["items"]] == [str(together)]


def test_a_line_that_does_not_name_every_print_stays_as_it_is(
    client: TestClient, session_factory: Factory
) -> None:
    cut_off = replace(_accepted_together(), detail=t"{LABEL} 12.7 g, and more.")
    [together] = record(session_factory, cut_off)
    line = _plain(entry(client, together)["detail"])
    record(
        session_factory,
        ActivityEvent(
            OWNER,
            "ledger.corrected",
            "attempt",
            CLIP.id,
            "Corrected the print.",
            corrects_event_id=together,
        ),
    )

    shown = entry(client, together)

    assert _plain(shown["detail"]) == line
    assert shown["corrected_count"] == {"corrected": 1, "total": 2}


def test_accepted_estimates_name_the_real_print_that_was_corrected(workshop: Workshop) -> None:
    for name in ("Cable comb", "Test clip"):
        workshop.model(name)

    comb, clip = (
        workshop.observed(name, started=started, ended=ended, plate_id=plate)
        for name, started, ended, plate in (
            ("Comb", "18:00", "18:30", workshop.plate("Cable comb", "Plate 2", "10")),
            ("Clip", "19:00", "19:30", workshop.plate("Test clip", "Plate 2", "12.7")),
        )
    )
    workshop.accept()
    number = workshop.get(clip)["settlement_number"]
    workshop.confirm(clip, lines=[workshop.line("Black A", "14")], corrects=number)

    with workshop.factory() as session:
        together = the_entry(session, "ledger.consumed_together")

    shown = entry(workshop.client, together.id)
    corrected = {item["id"] for item in shown["items"] if item["corrected_by_event_id"]}

    assert _plain(shown["detail"]) == "Cable comb 10 g and Test clip 12.7 g, corrected later."
    assert (corrected, str(comb) in corrected) == ({str(clip)}, False)
    assert shown["corrected_count"] == {"corrected": 1, "total": 2}
