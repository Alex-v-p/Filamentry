"""Moving a line with unknown grams to the spool that was in the slot after all (D4, H33.7).

Clip printed from slot 1 from 10:00 to 11:00, with Black A (192 g). Slot 1 is said to have Black C
(176 g) since 10:30, so the print has both. Then Black C turns out to be in it since 11:05 only.
Grams that were confirmed never go, and what nobody knows is never shown as free.
"""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEntry, ActivityFilter
from filamentry.core.signals import Provenance
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import (
    LateSwapMove,
    LateSwapRequest,
    LateSwapResult,
    SlotChanged,
)
from filamentry.filament.schemas_weighing import WeighQuestion
from filamentry.printer import completion
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, WeighedWhen
from filamentry.spools.contracts import UsageLine
from tests.filament_scene import Scene, at, empty_scene, follow
from tests.test_activity_sentences_support import written_out
from tests.test_filament_slots_later import (
    booked,
    clip,
    confirm,
    correct,
    fill_slot,
    request,
    undo,
)
from tests.test_filament_weighing_undo import save

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)
    scene = empty_scene(session)
    scene.add("Black A", 192)
    scene.add("Black C", 176)

    return scene


@pytest.fixture
def swapped(scene: Scene) -> Attempt:
    """The print with both spools, not confirmed yet."""
    scene.load(1, "Black A")
    print_ = clip(scene)
    scene.load(1, "Black C", "10:30")

    return print_


def correct_to_after_the_print(scene: Scene) -> SlotChanged:
    return filament.change_slot(scene.session, OWNER, request(scene, "11:05", spool="Black C"))


def move(scene: Scene, changed: SlotChanged) -> LateSwapResult:
    assert changed.grams_can_move_to is not None
    moves = [
        LateSwapMove(
            attempt_id=one.attempt_id,
            settlement_number=one.settlement_number,
            from_spool_id=one.from_spool.id,
        )
        for one in changed.confirmed_prints
    ]

    return filament.move_late_swap(
        scene.session,
        OWNER,
        LateSwapRequest(to_spool_id=changed.grams_can_move_to.id, moves=moves),
        str(uuid4()),
    )


def shown(scene: Scene, name: str) -> tuple[object, bool, object]:
    """What is left, whether that is "at most", and what new plates get."""
    now = scene.free(name)

    return now.net_g, now.is_upper_bound, now.new_plates_g


def total(scene: Scene, attempt: Attempt) -> tuple[object, bool]:
    """What the print used, and whether that is "at least"."""
    usage = spools.attempt_usage(scene.session, attempt.id)

    return usage.total_g, usage.total_is_minimum


def last_move(scene: Scene) -> ActivityEntry:
    [entry], _ = activity.list_events(
        scene.session, ActivityFilter(actions=("ledger.corrected",)), limit=1
    )

    return entry


def test_measured_grams_stay_when_the_open_line_joins_them(scene: Scene, swapped: Attempt) -> None:
    save(scene, "Black A", 348, yes_for=swapped)
    assert booked(scene, swapped) == {"Black A": 44, "Black C": None}

    moved = move(scene, correct_to_after_the_print(scene))

    # The scale saw everything that came off Black A.
    assert booked(scene, swapped) == {"Black A": 44}
    assert total(scene, swapped) == (44, False)
    assert swapped.settlement_complete
    assert shown(scene, "Black A") == (148, False, 148)
    assert shown(scene, "Black C") == (176, False, 176)

    [event_id] = moved.event_ids
    undone = undo(scene, event_id)
    assert booked(scene, swapped) == {"Black A": 44, "Black C": None}
    assert shown(scene, "Black A") == (148, False, 148)

    undo(scene, *undone)
    assert booked(scene, swapped) == {"Black A": 44}


def test_typed_grams_become_at_least_so_much(scene: Scene, swapped: Attempt) -> None:
    """Nobody weighed Black A since: more than the 9 g can be gone."""
    confirm(scene, swapped, ("Black A", "9"), ("Black C", None))

    moved = move(scene, correct_to_after_the_print(scene))

    assert booked(scene, swapped) == {"Black A": None}
    assert total(scene, swapped) == (9, True)
    assert not swapped.settlement_complete
    assert shown(scene, "Black A") == (183, True, 0)
    assert shown(scene, "Black C") == (176, False, 176)

    entry = last_move(scene)
    assert entry.summary.startswith("Moved the filament of Clip 10:00 from Black C")
    assert [written_out(item.detail) for item in entry.items if item.name == "Black A"] == [
        "9 g to at least 9 g used"
    ]

    [event_id] = moved.event_ids
    undone = undo(scene, event_id)
    assert booked(scene, swapped) == {"Black A": 9, "Black C": None}
    assert shown(scene, "Black A") == (183, False, 183)

    undo(scene, *undone)
    assert total(scene, swapped) == (9, True)
    assert shown(scene, "Black A") == (183, True, 0)

    # Weighed after the print, the amount is known, and the 9 g are still there.
    save(
        scene,
        "Black A",
        370,
        seen_question=WeighQuestion.MEASURED_PRINT,
        seen_attempt_id=swapped.id,
        use_for_print=False,
    )
    assert shown(scene, "Black A") == (170, False, 170)
    assert total(scene, swapped) == (9, True)


def test_at_least_so_much_moves_on_with_its_grams(scene: Scene, swapped: Attempt) -> None:
    """Slot 1 had Black C after all, from before the print."""
    confirm(scene, swapped, ("Black A", "9"), ("Black C", None))
    move(scene, correct_to_after_the_print(scene))

    changed = filament.change_slot(scene.session, OWNER, request(scene, "09:00", spool="Black C"))
    moved = move(scene, changed)

    assert booked(scene, swapped) == {"Black C": None}
    assert total(scene, swapped) == (9, True)
    assert shown(scene, "Black A") == (192, False, 192)
    assert shown(scene, "Black C") == (167, True, 0)
    entry = last_move(scene)
    assert entry.summary.startswith("Moved at least 9 g of Clip 10:00 from Black A")

    undo(scene, *moved.event_ids)
    assert shown(scene, "Black A") == (183, True, 0)


def test_known_grams_that_move_onto_an_open_line_stay_too(scene: Scene, swapped: Attempt) -> None:
    confirm(scene, swapped, ("Black A", None), ("Black C", "5"))

    moved = move(scene, correct_to_after_the_print(scene))

    assert total(scene, swapped) == (5, True)
    assert shown(scene, "Black A") == (187, True, 0)
    assert shown(scene, "Black C") == (176, False, 176)

    undo(scene, *moved.event_ids)
    assert booked(scene, swapped) == {"Black A": None, "Black C": 5}


@pytest.mark.parametrize("after_g", [None, "4"])
def test_a_weighing_during_the_print_frees_nothing(
    scene: Scene, swapped: Attempt, after_g: str | None
) -> None:
    """Nobody knows which part of "at least 9 g" that weighing already saw."""
    spools.record_reading(
        scene.session,
        OWNER,
        scene.spools["Black A"],
        NewReading(
            gross_g=Decimal(387),
            measured_at=at("10:20"),
            when=WeighedWhen.AFTER_START,
            during_attempt_id=swapped.id,
        ),
    )
    confirm_weighed(scene, swapped, after_g)
    before = shown(scene, "Black A")

    moved = move(scene, correct_to_after_the_print(scene))

    assert total(scene, swapped) == (9, True)
    assert shown(scene, "Black A") == (187, True, 0)

    undo(scene, *moved.event_ids)
    assert shown(scene, "Black A") == before


def confirm_weighed(scene: Scene, attempt: Attempt, after_g: str | None) -> None:
    of_a = UsageLine(
        scene.spools["Black A"],
        1,
        Decimal(9),
        Provenance.MANUAL,
        after_weigh_in_g=None if after_g is None else Decimal(after_g),
        part_after_unknown=after_g is None,
    )
    of_c = UsageLine(scene.spools["Black C"], 1, None, Provenance.MANUAL)
    completion.confirm(
        scene.session, OWNER, attempt, completion.Confirmation(lines=(of_a, of_c)), str(uuid4())
    )


def test_one_print_with_unknown_grams_keeps_the_undo_of_all(scene: Scene) -> None:
    fill_slot(scene)
    prints = [
        clip(scene, started="10:00", ended="10:20"),
        clip(scene, started="10:30", ended="10:50"),
        clip(scene, started="11:00", ended="11:20"),
    ]

    for print_, grams in zip(prints, ("4", None, "6"), strict=True):
        confirm(scene, print_, ("Black A", grams))

    moved = move(scene, correct(scene, "12:00"))

    assert shown(scene, "Black A") == (192, False, 192)
    assert shown(scene, "Black C") == (166, True, 0)
    assert len(moved.event_ids) == 3

    undo(scene, *moved.event_ids)

    assert shown(scene, "Black A") == (182, True, 0)
    assert shown(scene, "Black C") == (176, False, 176)
