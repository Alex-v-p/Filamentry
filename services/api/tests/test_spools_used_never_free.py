"""Used filament that must never show as free: what the owner says about a slot or a print later.

Black A (192 g) is in slot 1 since 09:00, Black C (176 g) in no slot. Test clip printed from slot 1
from 10:00 to 11:00.
"""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import SlotChanged, SlotChangeRequest
from filamentry.printer import attempts, completion, removing
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.contracts import SlotContent, SlotKind, UsageLine
from filamentry.spools.models import LedgerEntry
from tests.filament_scene import Scene, at, follow
from tests.test_filament_slots_later import (
    booked,
    clip,
    confirm,
    in_print,
    move_grams,
    new_scene,
    undo,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)
    scene = new_scene(session)
    scene.load(1, "Black A", "09:00")

    return scene


def put(scene: Scene, slot: int, spool: str, since: str | None) -> SlotChanged:
    """``since`` None: "I don't know"."""
    return filament.change_slot(
        scene.session,
        OWNER,
        SlotChangeRequest(
            printer_id=scene.slots_id,
            slot_kind=SlotKind.FEEDER,
            channel=slot,
            content=SlotContent.SPOOL,
            spool_id=scene.spools[spool],
            since=None if since is None else at(since),
            since_unknown=since is None,
            move=True,
        ),
    )


def waits(scene: Scene, print_: Attempt) -> bool:
    scene.session.flush()

    return print_ in scene.session.scalars(completion.to_confirm()).all()


def new_plates(scene: Scene, spool: str) -> object:
    return scene.free(spool).new_plates_g


def asked(changed: SlotChanged) -> list[tuple[UUID, str, Decimal | None]]:
    return [(one.attempt_id, one.from_spool.label, one.grams) for one in changed.confirmed_prints]


# --- Another spool since "I don't know", after a confirmed print (D4, "Slots") --------------------


def test_another_spool_since_unknown_is_held_by_the_last_confirmed_print(scene: Scene) -> None:
    earlier = clip(scene, started="09:10", ended="09:40")
    confirm(scene, earlier, ("Black A", "4"))
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    assert not waits(scene, print_)

    changed = put(scene, 1, "Black C", None)

    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert new_plates(scene, "Black C") == 0
    assert waits(scene, print_)
    # One swap, so one print asks about it.
    assert booked(scene, earlier) == {"Black A": 4}

    undo(scene, changed.event_id)

    assert booked(scene, print_) == {"Black A": 9}
    assert new_plates(scene, "Black C") == 176
    assert not waits(scene, print_)


def test_the_hold_of_an_unknown_start_ends_with_an_answer(scene: Scene) -> None:
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    put(scene, 1, "Black C", None)

    confirm(scene, print_, ("Black A", "9"), ("Black C", "0"))

    assert new_plates(scene, "Black C") == 176
    assert not waits(scene, print_)


@pytest.mark.parametrize(("since", "is_held"), [("12:00", False), ("10:30", True)])
def test_a_start_that_is_given_later_decides(scene: Scene, since: str, *, is_held: bool) -> None:
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    put(scene, 1, "Black C", None)

    # "Since when" can move back up to the change before it.
    put(scene, 1, "Black C", since)

    assert (new_plates(scene, "Black C") == 0) is is_held
    assert waits(scene, print_) is is_held


def test_an_unknown_start_opens_nothing_in_a_print_from_another_slot(scene: Scene) -> None:
    print_ = clip(scene, slot=3)
    confirm(scene, print_, ("Black A", "9"))

    put(scene, 1, "Black C", None)

    assert booked(scene, print_) == {"Black A": 9}
    assert new_plates(scene, "Black C") == 176


def test_another_spool_since_unknown_is_held_by_a_print_that_waits(scene: Scene) -> None:
    print_ = clip(scene)
    assert in_print(scene, print_) == ["Black A"]

    changed = put(scene, 1, "Black C", None)

    assert in_print(scene, print_) == ["Black A", "Black C"]
    assert new_plates(scene, "Black A") == new_plates(scene, "Black C") == 0
    assert waits(scene, print_)

    undo(scene, changed.event_id)

    assert in_print(scene, print_) == ["Black A"]
    assert new_plates(scene, "Black C") == 176


def test_an_answer_in_an_older_print_does_not_free_what_a_waiting_one_holds(scene: Scene) -> None:
    earlier = clip(scene, started="09:10", ended="09:40")
    confirm(scene, earlier, ("Black A", "4"))
    print_ = clip(scene)
    put(scene, 1, "Black C", None)

    confirm(scene, earlier, ("Black A", "4"), ("Black C", "0"))
    assert new_plates(scene, "Black C") == 0

    confirm(scene, print_, ("Black A", "9"), ("Black C", "0"))
    assert new_plates(scene, "Black C") == 176
    assert not waits(scene, print_)


def test_a_form_without_the_other_spool_leaves_it_held(scene: Scene) -> None:
    print_ = clip(scene)
    put(scene, 1, "Black C", None)

    confirm(scene, print_, ("Black A", "9"))

    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert new_plates(scene, "Black C") == 0


@pytest.mark.parametrize(("since", "is_held"), [("12:00", False), ("10:30", True)])
def test_a_later_start_decides_for_a_print_that_waits(
    scene: Scene, since: str, *, is_held: bool
) -> None:
    print_ = clip(scene)
    put(scene, 1, "Black C", None)

    put(scene, 1, "Black C", since)

    assert ("Black C" in in_print(scene, print_)) is is_held
    assert (new_plates(scene, "Black C") == 0) is is_held


def test_a_weighing_after_the_waiting_print_frees_the_other_spool(scene: Scene) -> None:
    clip(scene)
    weighed = NewReading(gross_g=Decimal(376), measured_at=at("11:30"))
    spools.record_reading(scene.session, OWNER, scene.spools["Black C"], weighed)

    put(scene, 1, "Black C", None)

    assert new_plates(scene, "Black C") == 176


def test_a_print_that_is_put_back_asks_about_the_other_spool(scene: Scene) -> None:
    """Black C was named while the print was removed, so no form had it."""
    print_ = log(scene, ("Black A", "9"))
    removing.remove(scene.session, OWNER, print_.id, print_.version, str(uuid4()))
    put(scene, 1, "Black C", None)

    removing.put_back(scene.session, OWNER, print_.id, None, str(uuid4()))

    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert new_plates(scene, "Black C") == 0


def test_just_now_corrected_to_unknown_is_held_by_a_print_that_waits(scene: Scene) -> None:
    print_ = clip(scene)
    put(scene, 1, "Black C", "12:00")
    assert in_print(scene, print_) == ["Black A"]

    put(scene, 1, "Black C", None)

    assert in_print(scene, print_) == ["Black A", "Black C"]
    assert new_plates(scene, "Black C") == 0


# --- The content before it is since "I don't know" as well ----------------------------------------


def test_a_second_spool_since_unknown_is_held_too(scene: Scene) -> None:
    """Naming Black C only said when it was saved, so Black D can have been in the print as well."""
    scene.add("Black D", 150)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    put(scene, 1, "Black C", None)

    put(scene, 1, "Black D", None)

    assert booked(scene, print_) == {"Black A": 9, "Black C": None, "Black D": None}
    assert new_plates(scene, "Black D") == 0


def test_a_second_spool_since_unknown_is_held_by_a_print_that_waits(scene: Scene) -> None:
    scene.add("Black D", 150)
    print_ = clip(scene)
    put(scene, 1, "Black C", None)

    put(scene, 1, "Black D", None)

    assert in_print(scene, print_) == ["Black A", "Black C", "Black D"]
    assert new_plates(scene, "Black D") == 0


@pytest.mark.parametrize("is_confirmed", [True, False])
def test_a_spool_after_a_start_that_became_unknown_is_held(
    scene: Scene, *, is_confirmed: bool
) -> None:
    print_ = clip(scene)

    if is_confirmed:
        confirm(scene, print_, ("Black A", "9"))

    put(scene, 1, "Black A", None)
    put(scene, 1, "Black C", None)

    assert new_plates(scene, "Black C") == 0
    assert waits(scene, print_)

    if is_confirmed:
        assert booked(scene, print_) == {"Black A": 9, "Black C": None}


def test_a_known_change_after_the_print_ends_the_doubt(scene: Scene) -> None:
    scene.add("Black D", 150)
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    waiting = clip(scene, started="11:05", ended="11:20")
    put(scene, 1, "Black C", "11:30")

    put(scene, 1, "Black D", None)

    assert booked(scene, print_) == {"Black A": 9}
    assert in_print(scene, waiting) == ["Black A"]
    assert new_plates(scene, "Black D") == 150


def test_another_spool_since_unknown_is_held_by_a_logged_print(scene: Scene) -> None:
    print_ = log(scene, ("Black A", "9"))

    put(scene, 1, "Black C", None)

    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert new_plates(scene, "Black C") == 0


def test_an_unknown_start_during_a_running_print_asks_that_one_only(scene: Scene) -> None:
    earlier = clip(scene)
    confirm(scene, earlier, ("Black A", "9"))
    running = scene.start_print("Long one", 1, started="12:00", seen="12:30")

    put(scene, 1, "Black C", None)

    assert booked(scene, earlier) == {"Black A": 9}
    assert set(in_print(scene, running)) == {"Black A", "Black C"}
    assert new_plates(scene, "Black C") == 0


def test_a_print_that_waits_does_not_hide_the_confirmed_one(scene: Scene) -> None:
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    clip(scene, started="12:00", ended="13:00")

    put(scene, 1, "Black C", None)

    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert new_plates(scene, "Black C") == 0


# --- A spool that a later correction names (D4, criterion 64) -------------------------------------


def log(scene: Scene, *lines: tuple[str, str | None]) -> Attempt:
    """By hand, so without a slot on its lines."""
    return log_lines(scene, *typed(scene, *lines))


def log_lines(scene: Scene, *lines: UsageLine) -> Attempt:
    new = NewAttempt(
        AttemptState.SUCCEEDED,
        name="Desk hook",
        printer_id=scene.printer.id,
        started_at=at("10:00"),
        ended_at=at("11:00"),
        form=completion.Confirmation(lines=lines),
    )

    return attempts.log(scene.session, OWNER, new)


def typed(scene: Scene, *lines: tuple[str, str | None]) -> tuple[UsageLine, ...]:
    return tuple(
        UsageLine(
            scene.spools[spool],
            None,
            None if grams is None else Decimal(grams),
            Provenance.MANUAL,
        )
        for spool, grams in lines
    )


def correct_print(scene: Scene, print_: Attempt, *lines: tuple[str, str | None]) -> None:
    form = completion.Confirmation(lines=typed(scene, *lines), corrects=print_.settlement_number)
    completion.confirm(scene.session, OWNER, print_, form, str(uuid4()))


@pytest.mark.parametrize("grams", ["9", None])
def test_a_spool_named_in_a_later_correction_is_asked_about(
    scene: Scene, grams: str | None
) -> None:
    """Slot 2 got Black C after the print was logged, and then the print was put on Black C."""
    scene.add("White", 584)
    print_ = log(scene, ("Black A", "9"))
    put(scene, 2, "Black C", "09:00")
    correct_print(scene, print_, ("Black C", grams))

    changed = put(scene, 2, "White", "09:30")

    wanted = None if grams is None else Decimal(grams)
    assert asked(changed) == [(print_.id, "Black C", wanted)]

    move_grams(scene, changed)

    assert booked(scene, print_) == {"White": wanted}
    assert scene.free("Black C").net_g == 176


# --- A confirmed print that used the slot, but stands on a third spool (S22) ----------------------


@pytest.mark.xfail(strict=True, reason="S22: a filled slot hides a print charged to a third spool")
def test_s22_a_print_from_this_slot_on_a_third_spool_is_asked_about(scene: Scene) -> None:
    """Black A was recorded in slot 1, and the owner put the print on Black B. Then the slot turns
    out to have had Black C all along: every print from it on another spool is asked about."""
    scene.add("Black B", 158)
    print_ = clip(scene)
    confirm(scene, print_, ("Black B", "9"))

    changed = put(scene, 1, "Black C", "09:30")

    assert asked(changed) == [(print_.id, "Black B", Decimal(9))]

    move_grams(scene, changed)

    assert booked(scene, print_) == {"Black C": 9}
    assert scene.free("Black C").net_g == 167


@pytest.mark.xfail(strict=True, reason="S22: a filled slot hides a print charged to a third spool")
def test_s22_a_logged_print_that_was_left_on_its_spool_is_asked_about(scene: Scene) -> None:
    """Named while Black A was in slot 1, and left there when that turned out to be Black C. Then
    it turns out to have been White."""
    scene.add("White", 584)
    print_ = log(scene, ("Black A", "9"))
    assert asked(put(scene, 1, "Black C", "09:20")) == [(print_.id, "Black A", Decimal(9))]

    changed = put(scene, 1, "White", "09:30")

    assert asked(changed) == [(print_.id, "Black A", Decimal(9))]

    move_grams(scene, changed)

    assert booked(scene, print_) == {"White": 9}
    assert scene.free("Black A").net_g == 192


def test_s22_grams_from_another_slot_are_not_asked_about(scene: Scene) -> None:
    scene.add("Black B", 158)
    scene.load(3, "Black B", "09:00")
    print_ = clip(scene, slot=3)
    confirm(scene, print_, ("Black B", "9"))

    assert asked(put(scene, 1, "Black C", "09:30")) == []


# --- Grams that are only partly known, and moved --------------------------------------------------


def test_moved_grams_around_the_first_weighing_come_off_once(scene: Scene) -> None:
    """Two prints gave Black C 5 g each. It was weighed during the second one, so nobody knows on
    which side of that weighing those 5 g came off: "at most", and nothing for new plates."""
    scene.load(2, "Black C", "08:30")
    first = clip(scene, slot=2, started="09:10", ended="09:40")
    confirm(scene, first, ("Black C", "5"))
    at_least = UsageLine(
        scene.spools["Black A"],
        None,
        None,
        Provenance.MANUAL,
        after_weigh_in_g=Decimal(5),
        part_after_unknown=True,
    )
    weighed = NewReading(gross_g=Decimal(376), measured_at=at("10:30"))
    spools.record_reading(scene.session, OWNER, scene.spools["Black C"], weighed)
    print_ = log_lines(scene, at_least)

    move_grams(scene, put(scene, 1, "Black C", "09:45"))

    assert booked(scene, print_) == {"Black C": None}
    free = scene.free("Black C")
    assert (free.net_g, free.new_plates_g) == (Decimal(176), Decimal(0))
    assert free.is_upper_bound
    assert scene.free("Black A").net_g == 192
    entries = scene.session.scalars(
        select(LedgerEntry.grams).where(LedgerEntry.spool_id == scene.spools["Black C"])
    ).all()
    assert entries == [Decimal(-5), Decimal(-5)]
