"""A slot's "Since when" corrected more than once, with undo in between (D4, criterion 54).

The scene is that of ``test_filament_slots_later``: Black C was in slot 1 until Black A, since
09:00, and Test clip printed from slot 1 from 10:00 to 11:00. Whatever the order of the steps, the
same slots with the same charged spool end with the same lines and the same free grams.
"""

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import SlotChanged
from filamentry.printer import merging, undoing
from filamentry.printer import service as printer
from filamentry.printer.models import Attempt
from filamentry.printer.print_acts import Done
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.contracts import SlotContent
from filamentry.spools.models import LedgerEntry, SettlementLine
from tests.filament_scene import Scene, at, empty_scene, follow
from tests.test_filament_slots_later import (
    booked,
    clip,
    confirm,
    correct,
    fill_slot,
    in_print,
    move_grams,
    new_scene,
    preview,
    request,
    undo,
)

pytestmark = pytest.mark.postgres

ONLY_A = {"Black A": 9}
ONLY_C = {"Black C": 9}
A_AND_OPEN_C = {"Black A": 9, "Black C": None}
C_AND_OPEN_A = {"Black A": None, "Black C": 9}


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)

    return new_scene(session)


class Steps:
    """Does "12:00", "unknown", "move", "undo move" or "undo slot", as the owner would.

    "undo slot" and "put back slot" are about the last correction of the slot.
    """

    def __init__(self, scene: Scene) -> None:
        self._scene = scene
        self._asked: SlotChanged | None = None
        self._last_of_slot: Sequence[UUID] = ()
        self._last_of_move: Sequence[UUID] = ()

    def do(self, step: str) -> None:
        if step == "move":
            assert self._asked is not None
            self._last_of_move = move_grams(self._scene, self._asked)
        elif step in ("undo move", "put back move"):
            self._last_of_move = undo(self._scene, *self._last_of_move)
        elif step in ("undo slot", "put back slot"):
            self._last_of_slot = undo(self._scene, *self._last_of_slot)
        else:
            changed = correct(self._scene, None if step == "unknown" else step)
            assert changed.event_id is not None
            self._last_of_slot = [changed.event_id]

            if changed.confirmed_prints:
                self._asked = changed


@pytest.mark.parametrize(
    ("steps", "in_slot", "lines"),
    [
        # The new start lies inside the print.
        ("10:30", ["Black C", "Black A"], A_AND_OPEN_C),
        ("12:00, 10:30", ["Black C", "Black A"], A_AND_OPEN_C),
        ("12:00, move, 10:30, undo move", ["Black C", "Black A"], A_AND_OPEN_C),
        ("12:00, move, 10:30, 10:40, undo move", ["Black C", "Black A"], A_AND_OPEN_C),
        ("12:00, move, undo move, 10:30", ["Black C", "Black A"], A_AND_OPEN_C),
        ("12:00, move, undo slot, 10:30, undo move", ["Black C", "Black A"], A_AND_OPEN_C),
        ("10:30, 12:00, undo slot", ["Black C", "Black A"], A_AND_OPEN_C),
        ("10:30, 12:00, move, undo move, undo slot", ["Black C", "Black A"], A_AND_OPEN_C),
        (
            "12:00, move, 10:30, undo slot, undo move, put back slot",
            ["Black C", "Black A"],
            A_AND_OPEN_C,
        ),
        (
            "12:00, move, 10:30, 12:30, undo slot, undo move",
            ["Black C", "Black A"],
            A_AND_OPEN_C,
        ),
        ("12:00, 10:30, unknown, 10:40", ["Black C", "Black A"], A_AND_OPEN_C),
        # The grams stay moved.
        ("12:00, move, 10:30", ["Black C", "Black A"], ONLY_C),
        ("12:00, move, 10:30, undo move, put back move", ["Black C", "Black A"], ONLY_C),
        # Black A may still have been in it, also when the grams move back and forth.
        ("12:00, move, 10:30, unknown", ["Black C", "Black A"], C_AND_OPEN_A),
        (
            "12:00, move, 10:30, unknown, undo move, put back move",
            ["Black C", "Black A"],
            C_AND_OPEN_A,
        ),
        # Black A went in after the print.
        ("12:00", ["Black C"], ONLY_A),
        ("12:00, move, undo move", ["Black C"], ONLY_A),
        # An undo gave Black C the whole print, for longer than the slot said before it (D4).
        ("12:00, move, 10:30, undo move, undo slot", ["Black C"], A_AND_OPEN_C),
        ("12:00, move, 10:30, undo slot, undo move", ["Black C"], A_AND_OPEN_C),
        ("10:30, 12:00, undo slot, put back slot", ["Black C"], ONLY_A),
        ("10:30, 12:00, move, undo move", ["Black C"], ONLY_A),
        ("12:00, move, 10:30, 12:30, undo move", ["Black C"], ONLY_A),
        ("12:00, move", ["Black C"], ONLY_C),
        # D4: "The hold ends as always (its grams are confirmed, or it is weighed after the
        # print), or when you enter a "Since when" after the print." Black C remains possible.
        ("unknown, 12:00, move", ["Black C"], {"Black C": None}),
        ("10:30, unknown, 12:00", ["Black C"], A_AND_OPEN_C),
        # Black A was there from the start after all.
        ("12:00, move, undo slot, undo move", ["Black A"], ONLY_A),
        ("10:30, unknown, 09:30", ["Black A"], ONLY_A),
        # D4: "A confirmed print too: its grams stay, and the other spool is held with an open
        # line, also when it had joined the print before you answered "I don't know"."
        ("10:30, unknown", ["Black C", "Black A"], A_AND_OPEN_C),
        ("10:30, unknown, undo slot, put back slot", ["Black C", "Black A"], A_AND_OPEN_C),
        ("12:00, move, 10:30, unknown, undo move", ["Black C", "Black A"], A_AND_OPEN_C),
        ("unknown", ["Black C", "Black A"], A_AND_OPEN_C),
    ],
)
def test_the_order_of_corrections_and_undos_changes_nothing(
    scene: Scene, steps: str, in_slot: list[str], lines: dict[str, int | None]
) -> None:
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    owner = Steps(scene)

    for step in steps.split(", "):
        owner.do(step)

    assert booked(scene, print_) == lines
    # Every spool that the slot had in the print has its grams, or there is only the charged one.
    has_more_in_slot = lines == ONLY_C and len(in_slot) > 1
    assert print_.settlement_complete is (None not in lines.values() and not has_more_in_slot)

    is_charged_to_c = lines in (ONLY_C, C_AND_OPEN_A, {"Black C": None})
    assert scene.free("Black A").net_g == (192 if is_charged_to_c else 183)
    assert scene.free("Black C").net_g == (167 if is_charged_to_c else 176)

    if lines in (A_AND_OPEN_C, {"Black C": None}):
        assert scene.free("Black C").new_plates_g == 0
    elif lines == ONLY_A:
        assert scene.free("Black C").new_plates_g == 176

    # The form of the print asks about what the slot says.
    spools_in_form = {name for name in in_print(scene, print_) if name is not None}
    assert spools_in_form == set(in_slot)


def test_i_dont_know_keeps_the_open_line_of_an_unknown_spool(scene: Scene) -> None:
    fill_slot(scene, "unknown")
    # On the shelf, so it may be the unknown one.
    scene.add("Black D", 100)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    correct(scene, "10:30")

    correct(scene, None)
    assert booked(scene, print_) == {"Black A": 9, None: None}
    assert not print_.settlement_complete
    assert scene.free("Black D").new_plates_g == 0

    # Black A was in it for the whole print.
    correct(scene, "09:30")
    assert booked(scene, print_) == ONLY_A
    assert scene.free("Black D").new_plates_g == 100


def test_a_known_time_after_i_dont_know_asks_about_the_confirmed_print(scene: Scene) -> None:
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    correct(scene, None)
    assert preview(scene, "12:00").confirmed_prints_that_stay == []

    changed = correct(scene, "12:00")

    assert [one.attempt_id for one in changed.confirmed_prints] == [print_.id]
    assert changed.grams_can_move_to is not None
    assert changed.grams_can_move_to.label == "Black C"


def test_a_spool_that_is_used_up_since_i_dont_know_is_not_asked_about(scene: Scene) -> None:
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    correct(scene, None)
    # D4: "Weigh the spool, or enter the grams first." The unknown start now holds Black C.
    spools.record_reading(
        scene.session,
        OWNER,
        scene.spools["Black C"],
        NewReading(gross_g=Decimal(376), measured_at=at("11:30")),
    )
    spools.retire_spool(scene.session, OWNER, scene.spools["Black C"])

    assert len(preview(scene, "12:00").confirmed_prints_that_stay) == 1
    changed = correct(scene, "12:00")
    assert (changed.confirmed_prints, changed.grams_can_move_to) == ([], None)


def test_an_answered_question_does_not_come_back_through_i_dont_know(scene: Scene) -> None:
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    correct(scene, "12:00")
    correct(scene, None)

    assert correct(scene, "12:30").confirmed_prints == []


def test_a_form_with_grams_for_both_spools_stays_answered_through_i_dont_know(
    scene: Scene,
) -> None:
    """Black A was in it since 10:30 when the print was confirmed, so the form showed Black C."""
    scene.load(1, "Black C")
    scene.load(1, "Black A", "10:30")
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"), ("Black C", "0"))
    correct(scene, None)

    assert correct(scene, "10:40").reopened_prints == []
    assert booked(scene, print_) == {"Black A": 9, "Black C": 0}


def test_a_print_confirmed_during_i_dont_know_asks_for_the_spool_from_before(scene: Scene) -> None:
    """Its form showed both spools (D4, "I don't know" at Since when). Leaving Black C out of it is
    no answer, so it is asked about from then on, and not only once the start is known again."""
    scene.load(1, "Black C")
    scene.load(1, "Black A", "10:30")
    print_ = clip(scene)
    correct(scene, None)
    assert in_print(scene, print_) == ["Black C", "Black A"]
    confirm(scene, print_, ("Black A", "9"))
    assert booked(scene, print_) == A_AND_OPEN_C
    assert scene.free("Black C").new_plates_g == 0

    changed = correct(scene, "10:40")

    assert changed.reopened_prints == []
    assert booked(scene, print_) == A_AND_OPEN_C
    assert not print_.settlement_complete
    assert scene.free("Black C").new_plates_g == 0

    # Without the correction Black C was in the slot for the whole print.
    put_back = undo(scene, changed.event_id)
    assert booked(scene, print_) == A_AND_OPEN_C
    assert scene.free("Black C").new_plates_g == 0

    undo(scene, *put_back)
    assert booked(scene, print_) == A_AND_OPEN_C


ONLY_A_AND_NO_C = {"Black A": 9, "Black C": 0}


class PrintSteps(Steps):
    """Also what happens to the print: "confirm", "correct" to 8 g, "answer" with grams for both
    spools, "leave open" with "Don't know yet" for Black C, "merge" and "undo merge". And "clear" or
    "empty": another content since 10:30."""

    def __init__(self, scene: Scene, print_: Attempt) -> None:
        super().__init__(scene)
        self._print = print_
        self._merged: Done | None = None
        self._other: Attempt | None = None

    def do(self, step: str) -> None:
        if step == "confirm":
            confirm(self._scene, self._print, ("Black A", "9"))
        elif step == "correct":
            confirm(self._scene, self._print, ("Black A", "8"))
        elif step == "answer":
            confirm(self._scene, self._print, ("Black A", "9"), ("Black C", "0"))
        elif step == "leave open":
            confirm(self._scene, self._print, ("Black A", "9"), ("Black C", None))
        elif step == "merge":
            self._merge()
        elif step == "undo merge":
            assert self._merged is not None and self._merged.undo_id is not None
            undoing.undo(self._scene.session, OWNER, self._merged.undo_id)
        elif step in ("clear", "empty"):
            self._change_content(is_known=step == "empty")
        else:
            super().do(step)

    def settle_other(self) -> None:
        """The print that was merged and is on its own again used nothing, so it holds nothing."""
        if self._other is not None:
            # "No, another print".
            self._other.possible_duplicate = False
            confirm(self._scene, self._other, ("Black A", "0"), ("Black C", "0"))

    def _merge(self) -> None:
        session = self._scene.session

        if self._other is None:
            self._other = clip(self._scene, started="11:05", ended="11:20")
            self._other.possible_duplicate = True
            session.flush()

        self._merged = merging.merge(
            session, OWNER, self._print.id, self._other.id, self._print.version
        )

    def _change_content(self, *, is_known: bool) -> None:
        wanted = request(self._scene, "10:30", spool=None)

        if not is_known:
            wanted = wanted.model_copy(update={"content": SlotContent.UNKNOWN})

        changed = filament.change_slot(self._scene.session, OWNER, wanted)
        assert changed.event_id is not None
        self._last_of_slot = [changed.event_id]


def with_black_a_since(scene: Scene, start: str) -> tuple[Attempt, PrintSteps]:
    scene.load(1, "Black C")
    scene.load(1, "Black A", start)
    print_ = clip(scene)

    return print_, PrintSteps(scene, print_)


@pytest.mark.parametrize(
    ("steps", "lines"),
    [
        # With "I don't know" the form has both spools (D4, "Slots"), and leaving Black C out of it
        # is no answer: it stays open through everything that follows, until it has its grams.
        ("unknown, confirm", A_AND_OPEN_C),
        ("unknown, confirm, 10:40", A_AND_OPEN_C),
        ("unknown, confirm, 10:40, 10:45", A_AND_OPEN_C),
        # Before the undo Black C was there until 10:40, and after it for the whole print.
        ("unknown, confirm, 10:40, undo slot", A_AND_OPEN_C),
        ("unknown, confirm, 10:40, undo slot, 10:45", A_AND_OPEN_C),
        ("unknown, confirm, 10:40, undo slot, put back slot, undo slot, 10:45", A_AND_OPEN_C),
        ("unknown, confirm, 10:40, unknown, 12:00", A_AND_OPEN_C),
        ("unknown, confirm, correct, 10:40", {"Black A": 8, "Black C": None}),
        ("unknown, undo slot, put back slot, confirm, 10:40", A_AND_OPEN_C),
        ("12:00, confirm, 10:40", A_AND_OPEN_C),
        # Right after an undo as well.
        ("unknown, confirm, undo slot", A_AND_OPEN_C),
        ("unknown, confirm, undo slot, put back slot", A_AND_OPEN_C),
        ("unknown, confirm, undo slot, put back slot, undo slot", A_AND_OPEN_C),
        ("unknown, confirm, undo slot, put back slot, 10:40", A_AND_OPEN_C),
        ("unknown, confirm, undo slot, 10:40", A_AND_OPEN_C),
        ("unknown, confirm, undo slot, unknown, 10:40", A_AND_OPEN_C),
        ("unknown, confirm, undo slot, 12:00", A_AND_OPEN_C),
        ("unknown, confirm, undo slot, 12:00, undo slot", A_AND_OPEN_C),
        # The 9 g join the open line of Black C, so how much it gave stays unknown.
        ("unknown, confirm, undo slot, 12:00, move", {"Black C": None}),
        ("unknown, confirm, undo slot, 12:00, move, 10:40, undo move", A_AND_OPEN_C),
        # D4: "The hold ends as always (its grams are confirmed, or it is weighed after the
        # print), or when you enter a "Since when" after the print." Here 09:30 rules out C.
        ("unknown, confirm, undo slot, 09:30", ONLY_A),
        ("clear, confirm, undo slot", A_AND_OPEN_C),
        # Of an unknown slot the form asked for Black C too, and leaving it out is no answer (D6).
        ("clear, confirm, undo slot, put back slot", A_AND_OPEN_C),
        ("clear, confirm, undo slot, 10:40", A_AND_OPEN_C),
        ("empty, confirm, undo slot", A_AND_OPEN_C),
        ("empty, confirm, undo slot, put back slot", ONLY_A),
        ("empty, confirm, undo slot, 10:40", A_AND_OPEN_C),
        # It had grams for both.
        ("answer, unknown, 10:40", ONLY_A_AND_NO_C),
        ("answer, unknown, 10:40, undo slot, put back slot", ONLY_A_AND_NO_C),
        ("answer, unknown, undo slot, put back slot, 10:40", ONLY_A_AND_NO_C),
        ("answer, 12:00, 10:40", ONLY_A_AND_NO_C),
        ("answer, clear, undo slot, 10:40", ONLY_A_AND_NO_C),
        ("unknown, undo slot, answer, put back slot, 10:40", ONLY_A_AND_NO_C),
        # Also when a later one leaves Black C out: that line stays.
        ("answer, unknown, correct, 10:40", {"Black A": 8, "Black C": 0}),
        ("unknown, confirm, 10:40, answer, unknown, 10:45", ONLY_A_AND_NO_C),
        # "Don't know yet" is no answer, and neither is leaving Black C out.
        ("leave open, 09:00", A_AND_OPEN_C),
        ("leave open, 09:00, 10:40", A_AND_OPEN_C),
        ("leave open, unknown, 10:40", A_AND_OPEN_C),
        ("unknown, confirm, 10:40, leave open, 09:00, 10:45", A_AND_OPEN_C),
        ("leave open, 09:00, 10:40, answer, 09:00, 10:45", ONLY_A_AND_NO_C),
        ("confirm, unknown, 10:40", A_AND_OPEN_C),
        ("confirm, unknown, 10:40, undo slot, put back slot", A_AND_OPEN_C),
        ("confirm, 12:00, 10:40", A_AND_OPEN_C),
        ("confirm, unknown, correct, 10:40", {"Black A": 8, "Black C": None}),
        # The form of before the merge counts, whatever the slot says when that is undone.
        ("unknown, confirm, merge, undo merge", A_AND_OPEN_C),
        ("unknown, confirm, merge, undo slot, undo merge", A_AND_OPEN_C),
        ("unknown, confirm, merge, 10:40, undo merge", A_AND_OPEN_C),
        ("unknown, confirm, merge, 10:40, undo merge, 10:45", A_AND_OPEN_C),
        ("unknown, confirm, merge, 10:40, undo merge, unknown", A_AND_OPEN_C),
        ("unknown, confirm, merge, 10:40, undo merge, 12:00", A_AND_OPEN_C),
        ("unknown, confirm, merge, 10:40, undo merge, 12:00, undo slot", A_AND_OPEN_C),
        ("unknown, confirm, merge, 10:40, undo merge, merge, undo merge, 12:00", A_AND_OPEN_C),
        ("unknown, confirm, merge, 10:40, undo merge, answer, merge, undo merge", ONLY_A_AND_NO_C),
        ("answer, merge, undo merge", ONLY_A_AND_NO_C),
        ("answer, merge, unknown, undo merge", ONLY_A_AND_NO_C),
        ("answer, merge, 10:40, undo merge", ONLY_A_AND_NO_C),
        ("unknown, confirm, merge, undo merge, 10:40", A_AND_OPEN_C),
        ("unknown, confirm, merge, undo slot, undo merge, 10:40", A_AND_OPEN_C),
        ("unknown, confirm, merge, undo slot, undo merge, unknown, 10:40", A_AND_OPEN_C),
        ("unknown, confirm, 10:40, merge, undo merge", A_AND_OPEN_C),
        ("leave open, 09:00, merge, undo merge, 10:40", A_AND_OPEN_C),
        ("answer, merge, undo merge, 10:40", ONLY_A_AND_NO_C),
        ("answer, merge, unknown, undo merge, 10:40", ONLY_A_AND_NO_C),
        ("answer, merge, undo merge, unknown, merge, undo merge, 10:40", ONLY_A_AND_NO_C),
    ],
)
def test_only_a_form_with_grams_for_both_spools_counts_as_the_answer(
    scene: Scene, steps: str, lines: dict[str, int | None]
) -> None:
    """Black A is in it since 10:30, during the print."""
    print_, owner = with_black_a_since(scene, "10:30")

    for step in steps.split(", "):
        owner.do(step)

    assert booked(scene, print_) == lines
    assert print_.settlement_complete is (None not in lines.values())

    owner.settle_other()

    if lines != ONLY_C:
        is_open = lines.get("Black C", 0) is None
        assert scene.free("Black C").new_plates_g == (0 if is_open else 176)


def test_grams_that_join_an_open_line_are_kept_and_come_back(scene: Scene) -> None:
    """Black C gave at least the 9 g that moved to it. Undo of the move gives them to Black A."""
    print_, owner = with_black_a_since(scene, "10:30")

    for step in ("unknown", "confirm", "undo slot", "12:00", "move"):
        owner.do(step)

    assert booked(scene, print_) == {"Black C": None}
    assert came_off(scene, print_, "Black C") == 9
    assert came_off(scene, print_, "Black A") == 0

    owner.do("undo move")

    assert booked(scene, print_) == A_AND_OPEN_C
    assert came_off(scene, print_, "Black C") == 0
    assert came_off(scene, print_, "Black A") == 9


def came_off(scene: Scene, print_: Attempt, spool: str) -> Decimal:
    """What the ledger took off this spool for this print, gives back included."""
    booked_g = scene.session.scalar(
        select(func.sum(LedgerEntry.grams))
        .join(SettlementLine, SettlementLine.id == LedgerEntry.settlement_line_id)
        .where(LedgerEntry.spool_id == scene.spools[spool], SettlementLine.attempt_id == print_.id)
    )

    return -(booked_g or Decimal(0))


def test_c58_a_confirmed_print_is_asked_about_a_spool_once(scene: Scene) -> None:
    """D4, criterion 58, with Black C in the slot until Black A."""
    fill_slot(scene)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    assert correct(scene, "10:30").reopened_prints == [print_.id]
    assert booked(scene, print_) == A_AND_OPEN_C

    confirm(scene, print_, ("Black A", "9"), ("Black C", "0"))
    again = correct(scene, "10:40")
    undo(scene, again.event_id)

    assert again.reopened_prints == []
    assert booked(scene, print_) == ONLY_A_AND_NO_C
    assert scene.free("Black C").new_plates_g == 176


@pytest.mark.parametrize(
    ("grams", "is_asked_again"), [("0", False), ("4", False), (None, True)], ids=str
)
def test_c58_an_unknown_spool_is_asked_about_once_per_slot(
    scene: Scene, grams: str | None, *, is_asked_again: bool
) -> None:
    """Nobody knew what was in the slot before Black A."""
    scene.add("Black D", 100)
    fill_slot(scene, "unknown")
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    assert correct(scene, "10:30").reopened_prints == [print_.id]
    confirm(scene, print_, ("Black A", "9"), (None, grams))
    correct(scene, "09:00")

    changed = correct(scene, "10:40")

    assert changed.reopened_prints == ([print_.id] if is_asked_again else [])
    assert (None in booked(scene, print_)) == (is_asked_again or grams is not None)
    assert scene.free("Black D").new_plates_g == (100 if grams == "0" else 0)


def test_c58_a_spool_that_is_named_in_the_unknown_slot_later_is_another_one(scene: Scene) -> None:
    """The owner said that there was no unknown spool, and then that Black C was in it."""
    fill_slot(scene, "unknown")
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    correct(scene, "10:30")
    confirm(scene, print_, ("Black A", "9"), (None, "0"))
    assert scene.free("Black C").new_plates_g == 176

    filament.change_slot(scene.session, OWNER, request(scene, "10:45", spool="Black C"))
    printer.read_open_usage(scene.session, [print_.id])

    assert not print_.settlement_complete
    assert scene.free("Black C").new_plates_g == 0


def test_a_start_corrected_between_a_merge_and_its_undo_opens_the_line(scene: Scene) -> None:
    """The form had only Black A, which was there for the whole print."""
    print_, owner = with_black_a_since(scene, "09:00")

    for step in ("confirm", "merge", "10:30", "undo merge"):
        owner.do(step)

    assert booked(scene, print_) == A_AND_OPEN_C
    assert not print_.settlement_complete
    owner.settle_other()
    assert scene.free("Black C").new_plates_g == 0

    owner.do("09:00")
    assert booked(scene, print_) == ONLY_A
    assert scene.free("Black C").new_plates_g == 176


def test_a_print_is_read_again_from_the_start_that_an_undo_brings_back(scene: Scene) -> None:
    """Black A joined the confirmed print, so it waits for its grams without a line of its own.

    "I don't know" proves nothing, so it keeps waiting, with a line (D4, "Slots").
    """
    scene.load(1, "Black C")
    print_ = clip(scene)
    confirm(scene, print_, ("Black C", "9"))
    swap = request(scene, "10:30")
    filament.change_slot(scene.session, OWNER, swap)
    printer.read_open_usage(scene.session, [print_.id])
    assert not print_.settlement_complete

    changed = correct(scene, None)
    assert booked(scene, print_) == {"Black C": 9, "Black A": None}
    assert not print_.settlement_complete

    put_back = undo(scene, changed.event_id)
    assert booked(scene, print_) == ONLY_C
    assert not spools.attempt_usage(scene.session, print_.id).complete
    assert not print_.settlement_complete

    undo(scene, *put_back)
    assert booked(scene, print_) == {"Black C": 9, "Black A": None}
    assert not print_.settlement_complete

    # A start after the print does say that it wasn't in it.
    correct(scene, "12:00")
    assert booked(scene, print_) == ONLY_C
    assert print_.settlement_complete


def test_a_line_that_a_put_back_correction_opens_goes_with_its_undo(scene: Scene) -> None:
    """Black A was there for the whole print when it was confirmed."""
    print_, owner = with_black_a_since(scene, "09:00")

    for step in ("confirm", "10:30", "undo slot"):
        owner.do(step)

    assert booked(scene, print_) == ONLY_A
    owner.do("put back slot")
    assert booked(scene, print_) == A_AND_OPEN_C


@pytest.mark.parametrize(
    ("start", "steps", "refused"),
    [
        ("10:30", "12:00, confirm", "undo slot"),
        ("09:00", "10:30, undo slot, confirm", "put back slot"),
    ],
)
def test_a_correction_that_moved_the_print_stays_once_it_is_confirmed(
    scene: Scene, start: str, steps: str, refused: str
) -> None:
    print_, owner = with_black_a_since(scene, start)

    for step in steps.split(", "):
        owner.do(step)

    with pytest.raises(ConflictError) as refusal:
        owner.do(refused)

    assert refusal.value.code == "cannot_be_undone"
    assert booked(scene, print_) == ONLY_A


@pytest.mark.parametrize("steps", ["unknown, confirm, undo slot", "clear, confirm, undo slot"])
def test_the_demo_opens_the_line_after_an_undo_too(
    session: Session, monkeypatch: pytest.MonkeyPatch, steps: str
) -> None:
    follow(monkeypatch, is_demo=True)
    scene = empty_scene(session, is_demo=True)
    scene.add("Black A", 192)
    scene.add("Black C", 176)
    print_, owner = with_black_a_since(scene, "10:30")

    for step in steps.split(", "):
        owner.do(step)

    assert booked(scene, print_) == A_AND_OPEN_C


def test_grams_given_after_an_undo_stay_when_it_is_put_back(scene: Scene) -> None:
    print_, owner = with_black_a_since(scene, "10:30")

    for step in ("unknown", "confirm", "undo slot"):
        owner.do(step)

    confirm(scene, print_, ("Black A", "6"), ("Black C", "3"))
    owner.do("put back slot")

    assert booked(scene, print_) == {"Black A": 6, "Black C": 3}


def test_a_time_that_contradicts_prints_in_both_directions_asks_about_one(scene: Scene) -> None:
    """ASSUMPTION(both-directions): there is one question, and the other prints are told to stay."""
    fill_slot(scene)
    on_a = clip(scene)
    confirm(scene, on_a, ("Black A", "9"))
    correct(scene, None)
    on_c = clip(scene, started="12:30", ended="13:00")
    # Nobody knows when Black A went in, so the form asks about both (D4, "Slots").
    assert in_print(scene, on_c) == ["Black C", "Black A"]
    confirm(scene, on_c, ("Black C", "5"), ("Black A", "0"))

    # The first print was from before Black A went in, the second one from after it.
    [stays] = preview(scene, "12:00").confirmed_prints_that_stay
    assert (stays.attempt_id, stays.from_spool.label) == (on_a.id, "Black A")
    assert stays.grams == 9

    changed = correct(scene, "12:00")
    [asked] = changed.confirmed_prints
    assert (asked.attempt_id, asked.from_spool.label) == (on_c.id, "Black C")
    assert asked.grams == 5
    assert changed.grams_can_move_to is not None
    assert changed.grams_can_move_to.label == "Black A"
    assert changed.reopened_prints == []

    move_grams(scene, changed)
    # D4: "A confirmed print too: its grams stay, and the other spool is held with an open line,
    # also when it had joined the print before you answered "I don't know"."
    assert booked(scene, on_a) == A_AND_OPEN_C
    assert booked(scene, on_c) == {"Black A": 5}


@pytest.mark.parametrize("is_confirmed", [True, False], ids=["confirmed", "unconfirmed"])
def test_a_wrong_pick_corrected_at_the_same_moment_hides_no_spool(
    scene: Scene, is_confirmed: bool
) -> None:
    """Black B was picked by mistake; before Black A it was still Black C."""
    scene.add("Black B", 158)
    scene.load(1, "Black C")
    scene.load(1, "Black B", "09:00")
    scene.load(1, "Black A", "09:00")
    print_ = clip(scene)

    if is_confirmed:
        confirm(scene, print_, ("Black A", "9"))

    changed = correct(scene, "12:00")

    assert in_print(scene, print_) == ["Black C"]
    assert [one.attempt_id for one in changed.confirmed_prints] == (
        [print_.id] if is_confirmed else []
    )
