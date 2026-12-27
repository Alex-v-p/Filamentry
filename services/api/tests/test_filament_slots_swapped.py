"""Two spools swapped and entered late, one after the other (D4, criterion 56).

Black A (192 g) in slot 1 and Black C (176 g) in slot 2 since 08:05. Test clip, 10:00 to 11:00 from
slot 1, is confirmed with 9 g on Black A. Then they turn out to be swapped since 09:00. After the
first save slot 1 is empty, or unknown, so the second save asks about the 9 g.
"""

from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.signals import Provenance
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import (
    LateSwapMove,
    LateSwapRequest,
    LateSwapResult,
    SlotChanged,
    SlotChangeRequest,
    SlotPreview,
)
from filamentry.filament.trial import leaving_nothing
from filamentry.printer import attempts, completion
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt
from filamentry.spools.contracts import SlotContent, SlotKind, UsageLine
from tests.filament_scene import Scene, at, follow
from tests.test_filament_slots_later import (
    booked,
    clip,
    confirm,
    move_grams,
    new_scene,
    on_spools,
    undo,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)
    scene = new_scene(session)
    scene.load(1, "Black A")
    scene.load(2, "Black C")

    return scene


def wanted(scene: Scene, slot: int, content: str, since: str = "09:00") -> SlotChangeRequest:
    """``content``: a spool, "empty" or "unknown"."""
    is_spool = content in scene.spools

    return SlotChangeRequest(
        printer_id=scene.printer.id,
        slot_kind=SlotKind.FEEDER,
        channel=slot,
        content=SlotContent.SPOOL if is_spool else SlotContent(content),
        spool_id=scene.spools[content] if is_spool else None,
        since=at(since),
        move=True,
    )


def put(scene: Scene, slot: int, content: str, since: str = "09:00") -> SlotChanged:
    return filament.change_slot(scene.session, OWNER, wanted(scene, slot, content, since))


def look(scene: Scene, slot: int, content: str) -> SlotPreview:
    return filament.preview_slot_change(scene.session, wanted(scene, slot, content))


def asked(changed: SlotChanged) -> list[UUID]:
    return [one.attempt_id for one in changed.confirmed_prints]


def log(scene: Scene, spool: str) -> Attempt:
    """The owner logs the print by hand."""
    line = UsageLine(scene.spools[spool], None, Decimal(9), Provenance.MANUAL)
    new = NewAttempt(
        AttemptState.SUCCEEDED,
        name="Desk hook",
        printer_id=scene.printer.id,
        started_at=at("10:00"),
        ended_at=at("11:00"),
        form=completion.Confirmation(lines=(line,)),
    )

    return attempts.log(scene.session, OWNER, new)


def test_c56_the_save_that_puts_the_second_one_in_asks(scene: Scene) -> None:
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    [stays] = look(scene, 2, "Black A").confirmed_prints_that_stay
    assert stays.attempt_id == print_.id

    assert asked(put(scene, 2, "Black A")) == []
    second = put(scene, 1, "Black C")

    assert asked(second) == [print_.id]
    assert second.grams_can_move_to is not None
    assert second.grams_can_move_to.label == "Black C"
    assert on_spools(scene) == [183, 176]

    moved = move_grams(scene, second)
    assert on_spools(scene) == [192, 167]
    assert booked(scene, print_) == {"Black C": 9}
    undo(scene, *moved)
    assert on_spools(scene) == [183, 176]


@pytest.mark.parametrize("before", ["empty", "unknown"])
def test_a_slot_without_a_spool_asks_for_the_one_that_was_in_it(scene: Scene, before: str) -> None:
    put(scene, 1, before)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))

    assert asked(put(scene, 1, "Black C")) == [print_.id]


def test_an_earlier_start_after_an_empty_slot_asks_too(scene: Scene) -> None:
    put(scene, 1, "empty")
    put(scene, 1, "Black C", "12:00")
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))

    assert asked(put(scene, 1, "Black C")) == [print_.id]


@pytest.mark.parametrize("before", ["empty", "unknown"])
def test_an_earlier_start_than_one_during_the_print_asks_too(scene: Scene, before: str) -> None:
    """Black C is entered with 10:30 by mistake, so it joined the print until this correction."""
    if before == "unknown":
        put(scene, 1, "unknown")

    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    put(scene, 2, "Black A")
    put(scene, 1, "Black C", "10:30")
    assert scene.free("Black C").new_plates_g == 0

    changed = put(scene, 1, "Black C")

    assert asked(changed) == [print_.id]
    move_grams(scene, changed)
    assert booked(scene, print_) == {"Black C": 9}
    assert on_spools(scene) == [192, 167]


def test_an_earlier_start_of_a_spool_that_was_there_all_along_asks_nothing(scene: Scene) -> None:
    put(scene, 1, "Black C", "09:30")
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))

    assert asked(put(scene, 1, "Black C")) == []


def two_colours(scene: Scene) -> Attempt:
    """5 g of Black A from slot 1, and 3 g of Black C from slot 2."""
    running = scene.start_print("Two-tone clip", 1, 2, started="10:00", seen="11:00")
    print_ = scene.end(running, "11:00")
    lines = tuple(
        UsageLine(scene.spools[name], slot, Decimal(grams), Provenance.MANUAL)
        for name, slot, grams in (("Black A", 1, 5), ("Black C", 2, 3))
    )
    completion.confirm(scene.session, OWNER, print_, completion.Confirmation(lines=lines), "form")

    return print_


@pytest.mark.parametrize("order", [("Black A", "Black C"), ("Black C", "Black A")])
def test_two_spools_of_one_print_swap_each_with_their_own_grams(
    scene: Scene, order: tuple[str, str]
) -> None:
    print_ = two_colours(scene)
    new_slot = {"Black A": 2, "Black C": 1}
    grams = {"Black A": Decimal(3), "Black C": Decimal(5)}
    moves = []

    for name in order:
        changed = put(scene, new_slot[name], name)
        [question] = changed.confirmed_prints
        assert question.channel == new_slot[name]
        assert question.grams == grams[name]
        moves.append(move_grams(scene, changed))
        [entry], _ = activity.list_events(
            scene.session, ActivityFilter(actions=("ledger.corrected",)), limit=1
        )
        assert f"Moved {grams[name]} g" in entry.sentence[0].plain

    assert booked(scene, print_) == {"Black A": 3, "Black C": 5}
    assert on_spools(scene) == [189, 171]

    for event_ids in reversed(moves):
        undo(scene, *event_ids)

    assert booked(scene, print_) == {"Black A": 5, "Black C": 3}
    assert on_spools(scene) == [187, 173]


def test_the_grams_of_one_slot_stay_when_its_change_is_undone_meanwhile(scene: Scene) -> None:
    """Black C was in slot 2 during the print, which says nothing about the 5 g from slot 1."""
    print_ = two_colours(scene)
    changed = put(scene, 1, "Black C")
    undo(scene, changed.event_id)

    assert answer(scene, changed).left_out == [print_.id]
    assert on_spools(scene) == [187, 173]


def test_only_prints_that_used_the_slot_since_then_are_asked_about(scene: Scene) -> None:
    earlier = clip(scene, started="08:10", ended="08:50")
    confirm(scene, earlier, ("Black A", "1"))
    other_slot = clip(scene, slot=3)
    confirm(scene, other_slot, ("Black A", "2"))
    on_black_c = clip(scene, started="11:10", ended="11:40")
    confirm(scene, on_black_c, ("Black C", "3"))
    put(scene, 2, "Black A")

    assert asked(put(scene, 1, "Black C")) == []


def test_a_print_logged_by_hand_that_used_the_slot_is_asked_about(scene: Scene) -> None:
    """Black A was in slot 1 when the owner named it, and then in no known slot."""
    print_ = log(scene, "Black A")
    put(scene, 1, "unknown")

    assert asked(put(scene, 1, "Black C")) == [print_.id]


@pytest.mark.parametrize("before", ["empty", "unknown"])
def test_c62_a_logged_print_on_a_spool_in_no_slot_asks_nothing(scene: Scene, before: str) -> None:
    put(scene, 1, before)
    print_ = log(scene, "Black A")

    assert asked(put(scene, 1, "Black C")) == []

    assert booked(scene, print_) == {"Black A": 9}
    assert on_spools(scene) == [183, 176]
    assert scene.free("Black C").new_plates_g == 176
    assert print_.settlement_complete


# --- The answer comes when it no longer applies ---------------------------------------------------


def answer(scene: Scene, changed: SlotChanged) -> LateSwapResult:
    assert changed.grams_can_move_to is not None
    moves = [
        LateSwapMove(
            attempt_id=one.attempt_id,
            settlement_number=one.settlement_number,
            from_spool_id=one.from_spool.id,
            channel=one.channel,
        )
        for one in changed.confirmed_prints
    ]
    late = LateSwapRequest(to_spool_id=changed.grams_can_move_to.id, moves=moves)

    return filament.move_late_swap(scene.session, OWNER, late, "answer")


@pytest.mark.parametrize("meanwhile", ["undone", "used up", "went in during the print"])
def test_grams_stay_when_the_slot_or_the_spool_changed_meanwhile(
    scene: Scene, meanwhile: str
) -> None:
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    changed = put(scene, 1, "Black C")
    assert asked(changed) == [print_.id]

    if meanwhile == "undone":
        undo(scene, changed.event_id)
    elif meanwhile == "used up":
        filament.mark_used_up(scene.session, OWNER, [scene.spools["Black C"]])
    else:
        put(scene, 1, "Black C", "10:30")

    result = answer(scene, changed)

    assert (result.moved, result.left_out, result.event_ids) == ([], [print_.id], [])
    assert scene.free("Black A").net_g == 183


def test_a_later_start_that_is_undone_moves_nothing(scene: Scene) -> None:
    """Black C was in slot 1 until Black A, since 09:00. That becomes 12:00 and then 09:00 again."""
    put(scene, 1, "Black C", "08:10")
    put(scene, 1, "Black A")
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    changed = put(scene, 1, "Black A", "12:00")
    assert asked(changed) == [print_.id]
    put_back = undo(scene, changed.event_id)

    assert answer(scene, changed).left_out == [print_.id]

    undo(scene, *put_back)
    assert preview_answer(scene, changed) == [print_.id]


def preview_answer(scene: Scene, changed: SlotChanged) -> list[UUID]:
    with leaving_nothing(scene.session):
        return answer(scene, changed).moved
