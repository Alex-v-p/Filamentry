"""A change of a slot is undone after the printer's print is confirmed (D4, criterion 61).

Black C is in slot 1 since 17:00 and Black A since 17:30. Clip prints from slot 1, 18:01 to 18:40,
and is confirmed with 9 g on Black A. Black A had 192 g. Black C has 176 g with 162 g reserved, so
14 g is free. Black B has 158 g.
"""

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import SlotChanged
from filamentry.printer.models import Attempt
from filamentry.spools.contracts import SlotContent
from tests.filament_scene import Scene, enclosure_scene, follow
from tests.test_filament_slots_later import (
    booked,
    clip,
    confirm,
    correct,
    in_print,
    move_grams,
    request,
    undo,
)

pytestmark = pytest.mark.postgres

A_AND_OPEN_C = {"Black A": 9, "Black C": None}


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)

    return enclosure_scene(session)


def change(scene: Scene, content: str, since: str) -> UUID:
    """What is in slot 1 since then. Returns the entry, to undo it."""
    wanted = request(scene, since, spool=None if content == "unknown" else content)
    wanted = wanted.model_copy(update={"move": True})

    if content == "unknown":
        wanted = wanted.model_copy(update={"content": SlotContent.UNKNOWN})

    changed: SlotChanged = filament.change_slot(scene.session, OWNER, wanted)
    assert changed.event_id is not None

    return changed.event_id


def print_clip(scene: Scene) -> Attempt:
    return clip(scene, started="18:01", ended="18:40")


def new_plates(scene: Scene, spool: str) -> Decimal | None:
    return scene.free(spool).new_plates_g


@pytest.fixture
def black_a_in(scene: Scene) -> UUID:
    change(scene, "Black C", "17:00")

    return change(scene, "Black A", "17:30")


def test_c61_the_spool_that_was_there_all_along_joins(scene: Scene, black_a_in: UUID) -> None:
    print_ = print_clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    assert scene.free("Black A").net_g == 183
    assert new_plates(scene, "Black C") == 14

    undone = undo(scene, black_a_in)
    assert booked(scene, print_) == A_AND_OPEN_C
    assert scene.free("Black A").net_g == 183
    assert new_plates(scene, "Black C") == 0
    assert not print_.settlement_complete

    put_back = undo(scene, *undone)
    assert booked(scene, print_) == {"Black A": 9}
    assert new_plates(scene, "Black C") == 14
    assert print_.settlement_complete

    undo(scene, *put_back)
    assert booked(scene, print_) == A_AND_OPEN_C
    confirm(scene, print_, ("Black A", "0"), ("Black C", "9"))
    assert (scene.free("Black A").net_g, scene.free("Black C").net_g) == (192, 167)
    assert print_.settlement_complete


def test_c61_it_makes_no_difference_who_chose_the_spool(scene: Scene, black_a_in: UUID) -> None:
    print_ = print_clip(scene)
    confirm(scene, print_, ("Black B", "9"))
    assert scene.free("Black B").net_g == 149

    undo(scene, black_a_in)

    assert booked(scene, print_) == {"Black B": 9, "Black C": None}
    assert scene.free("Black B").net_g == 149
    assert new_plates(scene, "Black C") == 0

    confirm(scene, print_, ("Black B", "9"), ("Black C", "0"))
    assert new_plates(scene, "Black C") == 14
    assert print_.settlement_complete


def test_c61_a_slot_that_was_unknown_before_asks_nothing(scene: Scene) -> None:
    change(scene, "unknown", "17:00")
    black_a_in = change(scene, "Black A", "17:30")
    print_ = print_clip(scene)
    confirm(scene, print_, ("Black A", "9"))

    undo(scene, black_a_in)

    assert booked(scene, print_) == {"Black A": 9}
    assert scene.free("Black A").net_g == 183
    assert new_plates(scene, "Black C") == 14
    assert print_.settlement_complete


def test_an_unknown_moment_during_the_print_that_comes_back_asks(scene: Scene) -> None:
    change(scene, "unknown", "18:20")
    black_c_in = change(scene, "Black C", "18:20")
    print_ = print_clip(scene)
    confirm(scene, print_, ("Black A", "6"), ("Black C", "3"))
    assert print_.settlement_complete

    undo(scene, black_c_in)

    assert booked(scene, print_) == {"Black A": 6, "Black C": 3}
    assert in_print(scene, print_) == ["Black A", None]
    assert not print_.settlement_complete


@pytest.mark.parametrize("grams", ["0", "3"])
def test_a_spool_with_grams_beside_the_other_one_is_not_asked_about_again(
    scene: Scene, black_a_in: UUID, grams: str
) -> None:
    print_ = print_clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    undone = undo(scene, black_a_in)
    confirm(scene, print_, ("Black A", "9"), ("Black C", grams))
    put_back: Sequence[UUID] = undo(scene, *undone)

    undo(scene, *put_back)

    assert booked(scene, print_) == {"Black A": 9, "Black C": int(grams)}
    assert print_.settlement_complete


def test_grams_that_were_moved_are_no_answer(scene: Scene, black_a_in: UUID) -> None:
    """Black A was in the slot since 17:30 after all, and the 9 g stand on Black C by then."""
    print_ = print_clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    after_the_print = correct(scene, "19:00")
    move_grams(scene, after_the_print)
    assert booked(scene, print_) == {"Black C": 9}

    undo(scene, after_the_print.event_id)

    assert booked(scene, print_) == {"Black A": None, "Black C": 9}
    assert new_plates(scene, "Black A") == 0


def test_a_question_that_was_left_is_not_asked_again_by_another_undo(
    scene: Scene, black_a_in: UUID
) -> None:
    """ "Leave it" (H33.7): Black C was there for the whole print by then, also before the undo."""
    print_ = print_clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    assert len(correct(scene, "19:00").confirmed_prints) == 1
    white_in = change(scene, "White", "19:30")

    undo(scene, white_in)

    assert booked(scene, print_) == {"Black A": 9}
    assert new_plates(scene, "Black C") == 14
    assert print_.settlement_complete


def test_a_print_that_is_not_confirmed_goes_by_the_slots_as_they_are(
    scene: Scene, black_a_in: UUID
) -> None:
    print_ = print_clip(scene)
    assert in_print(scene, print_) == ["Black A"]

    undo(scene, black_a_in)

    assert in_print(scene, print_) == ["Black C"]
    assert new_plates(scene, "Black C") == 0


def test_a_print_from_another_slot_stays_closed(scene: Scene, black_a_in: UUID) -> None:
    print_ = clip(scene, slot=2, started="18:01", ended="18:40")
    confirm(scene, print_, ("White", "9"))

    undo(scene, black_a_in)

    assert booked(scene, print_) == {"White": 9}
    assert new_plates(scene, "Black C") == 14
