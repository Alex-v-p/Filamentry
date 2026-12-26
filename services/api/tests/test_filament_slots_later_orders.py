"""A slot's "Since when" corrected more than once, with undo in between (D4, criterion 54).

The scene is that of ``test_filament_slots_later``: Black C was in slot 1 until Black A, since
09:00, and Test clip printed from slot 1 from 10:00 to 11:00. Whatever the order of the steps, the
same slots with the same charged spool end with the same lines and the same free grams.
"""

from collections.abc import Sequence
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.filament.schemas_slots import SlotChanged
from filamentry.spools import service as spools
from tests.filament_scene import Scene, follow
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
    undo,
)

pytestmark = pytest.mark.postgres

ONLY_A = {"Black A": 9}
ONLY_C = {"Black C": 9}
A_AND_OPEN_C = {"Black A": 9, "Black C": None}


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
        # Black A went in after the print.
        ("12:00", ["Black C"], ONLY_A),
        ("12:00, move, undo move", ["Black C"], ONLY_A),
        ("12:00, move, 10:30, undo move, undo slot", ["Black C"], ONLY_A),
        ("12:00, move, 10:30, undo slot, undo move", ["Black C"], ONLY_A),
        ("10:30, 12:00, undo slot, put back slot", ["Black C"], ONLY_A),
        ("10:30, 12:00, move, undo move", ["Black C"], ONLY_A),
        ("12:00, move, 10:30, 12:30, undo move", ["Black C"], ONLY_A),
        ("12:00, move", ["Black C"], ONLY_C),
        ("unknown, 12:00, move", ["Black C"], ONLY_C),
        ("10:30, unknown, 12:00", ["Black C"], ONLY_A),
        # Black A was there from the start after all.
        ("12:00, move, undo slot, undo move", ["Black A"], ONLY_A),
        ("10:30, unknown, 09:30", ["Black A"], ONLY_A),
        # "I don't know" proves nothing, so what is open stays open.
        ("10:30, unknown", ["Black C"], A_AND_OPEN_C),
        ("10:30, unknown, undo slot, put back slot", ["Black C"], A_AND_OPEN_C),
        ("12:00, move, 10:30, unknown, undo move", ["Black C"], A_AND_OPEN_C),
        ("unknown", ["Black C"], ONLY_A),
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

    is_charged_to_c = lines == ONLY_C
    assert scene.free("Black A").net_g == (192 if is_charged_to_c else 183)
    assert scene.free("Black C").net_g == (167 if is_charged_to_c else 176)

    if lines == A_AND_OPEN_C:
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


def test_a_form_that_had_both_spools_stays_answered_through_i_dont_know(scene: Scene) -> None:
    """Black A was in it since 10:30 when the print was confirmed, so the form showed Black C."""
    scene.load(1, "Black C")
    scene.load(1, "Black A", "10:30")
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    correct(scene, None)

    assert correct(scene, "10:40").reopened_prints == []
    assert booked(scene, print_) == ONLY_A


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
