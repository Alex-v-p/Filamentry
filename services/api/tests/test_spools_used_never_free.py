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
from filamentry.core.errors import ConflictError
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


def test_another_spool_since_unknown_is_held_by_every_confirmed_print_before_it(
    scene: Scene,
) -> None:
    earlier = clip(scene, started="09:10", ended="09:40")
    confirm(scene, earlier, ("Black A", "4"))
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    assert not waits(scene, print_)

    changed = put(scene, 1, "Black C", None)

    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert new_plates(scene, "Black C") == 0
    assert waits(scene, print_)
    # One swap, but nobody knows in which of the two prints.
    assert booked(scene, earlier) == {"Black A": 4, "Black C": None}

    undo(scene, changed.event_id)

    assert booked(scene, earlier) == {"Black A": 4}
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


# --- Only the start of the spool in the slot becomes "I don't know" (D4, "Slots"; D6) -------------


def with_black_c_before(session: Session, since: str) -> Scene:
    """Black C was in slot 1 until Black A, ``since`` then."""
    scene = new_scene(session)
    scene.load(1, "Black C")
    scene.load(1, "Black A", since)

    return scene


def estimates(scene: Scene, print_: Attempt) -> list[Decimal | None]:
    return [one.estimate_g for one in spools.spools_of_print(scene.session, print_.id)]


def assert_both_held(scene: Scene, print_: Attempt) -> None:
    assert sorted(map(str, in_print(scene, print_))) == ["Black A", "Black C"]
    assert estimates(scene, print_) == [None, None]
    assert new_plates(scene, "Black A") == new_plates(scene, "Black C") == 0
    assert waits(scene, print_)


@pytest.fixture
def _clock(monkeypatch: pytest.MonkeyPatch) -> None:
    follow(monkeypatch)


START_BEFORE_DURING_AFTER = ["09:00", "10:30", "12:00"]


@pytest.mark.usefixtures("_clock")
@pytest.mark.parametrize("start", START_BEFORE_DURING_AFTER)
def test_a_start_corrected_to_unknown_holds_both_spools(session: Session, start: str) -> None:
    scene = with_black_c_before(session, start)
    print_ = clip(scene)
    before = in_print(scene, print_)
    free_before = [new_plates(scene, name) for name in ("Black A", "Black C")]

    changed = put(scene, 1, "Black A", None)
    assert_both_held(scene, print_)

    # The same answer again changes nothing.
    assert not put(scene, 1, "Black A", None).changed
    assert_both_held(scene, print_)

    [put_back] = undo(scene, changed.event_id)
    assert in_print(scene, print_) == before
    assert [new_plates(scene, name) for name in ("Black A", "Black C")] == free_before

    undo(scene, put_back)
    assert_both_held(scene, print_)


@pytest.mark.usefixtures("_clock")
@pytest.mark.parametrize("start", START_BEFORE_DURING_AFTER)
@pytest.mark.parametrize(
    ("since", "in_form"),
    [("09:30", ["Black A"]), ("10:40", ["Black C", "Black A"]), ("12:30", ["Black C"])],
)
def test_a_known_time_after_an_unknown_start_decides(
    session: Session, start: str, since: str, in_form: list[str]
) -> None:
    scene = with_black_c_before(session, start)
    print_ = clip(scene)
    put(scene, 1, "Black A", None)

    put(scene, 1, "Black A", since)
    assert in_print(scene, print_) == in_form

    for name in ("Black A", "Black C"):
        assert (new_plates(scene, name) == 0) is (name in in_form)

    # Corrected twice.
    put(scene, 1, "Black A", None)
    assert_both_held(scene, print_)


@pytest.mark.usefixtures("_clock")
@pytest.mark.parametrize("start", START_BEFORE_DURING_AFTER)
def test_the_hold_of_a_start_that_became_unknown_ends_with_the_grams(
    session: Session, start: str
) -> None:
    scene = with_black_c_before(session, start)
    print_ = clip(scene)
    put(scene, 1, "Black A", None)

    confirm(scene, print_, ("Black A", "9"))
    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert new_plates(scene, "Black C") == 0

    confirm(scene, print_, ("Black A", "9"), ("Black C", "0"))
    assert new_plates(scene, "Black C") == 176
    assert not waits(scene, print_)


@pytest.mark.usefixtures("_clock")
@pytest.mark.parametrize("start", START_BEFORE_DURING_AFTER)
def test_a_form_without_the_spool_of_the_slot_leaves_it_held(session: Session, start: str) -> None:
    scene = with_black_c_before(session, start)
    print_ = clip(scene)
    put(scene, 1, "Black A", None)

    confirm(scene, print_, ("Black C", "9"))

    assert booked(scene, print_) == {"Black C": 9, "Black A": None}
    assert new_plates(scene, "Black A") == 0


@pytest.mark.usefixtures("_clock")
@pytest.mark.parametrize("start", START_BEFORE_DURING_AFTER)
def test_a_weighing_after_the_print_frees_a_spool_with_an_unknown_start(
    session: Session, start: str
) -> None:
    scene = with_black_c_before(session, start)
    print_ = clip(scene)
    put(scene, 1, "Black A", None)

    weighed = NewReading(gross_g=Decimal(376), measured_at=at("11:30"))
    spools.record_reading(scene.session, OWNER, scene.spools["Black C"], weighed)

    assert new_plates(scene, "Black C") == 176
    assert new_plates(scene, "Black A") == 0
    assert waits(scene, print_)


@pytest.mark.usefixtures("_clock")
@pytest.mark.parametrize("start", ["10:30", "12:00"])
def test_a_print_logged_on_the_spool_before_holds_the_one_that_followed(
    session: Session, start: str
) -> None:
    scene = with_black_c_before(session, start)
    print_ = log(scene, ("Black C", "9"))

    put(scene, 1, "Black A", None)

    assert booked(scene, print_)["Black C"] == 9
    assert new_plates(scene, "Black A") == 0
    assert waits(scene, print_)


@pytest.mark.usefixtures("_clock")
@pytest.mark.parametrize("start", START_BEFORE_DURING_AFTER)
def test_a_logged_print_without_a_result_holds_both_spools(session: Session, start: str) -> None:
    scene = with_black_c_before(session, start)
    new = NewAttempt(
        AttemptState.SUCCEEDED,
        name="Desk hook",
        printer_id=scene.printer.id,
        started_at=at("10:00"),
        ended_at=at("11:00"),
    )
    print_ = attempts.log(scene.session, OWNER, new)

    put(scene, 1, "Black A", None)

    # Phone decision 1: "A print logged by hand without a spool holds NO spool."
    assert (new_plates(scene, "Black A"), new_plates(scene, "Black C")) == (192, 176)
    assert waits(scene, print_)


# --- The same start, of another spool, after a confirmed print -----------------------------------


def test_just_now_corrected_to_unknown_is_held_by_the_confirmed_prints(scene: Scene) -> None:
    earlier = clip(scene, started="09:10", ended="09:40")
    confirm(scene, earlier, ("Black A", "4"))
    print_ = clip(scene)
    confirm(scene, print_, ("Black A", "9"))
    put(scene, 1, "Black C", "12:00")
    assert new_plates(scene, "Black C") == 176

    changed = put(scene, 1, "Black C", None)

    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert booked(scene, earlier) == {"Black A": 4, "Black C": None}
    assert new_plates(scene, "Black C") == 0
    assert waits(scene, print_)

    [put_back] = undo(scene, changed.event_id)
    assert booked(scene, print_) == {"Black A": 9}
    assert new_plates(scene, "Black C") == 176

    undo(scene, put_back)
    assert booked(scene, print_) == {"Black A": 9, "Black C": None}

    put(scene, 1, "Black C", "12:30")
    assert booked(scene, print_) == {"Black A": 9}
    assert new_plates(scene, "Black C") == 176


def test_an_answer_about_the_other_spool_stays_when_its_start_becomes_unknown(
    scene: Scene,
) -> None:
    print_ = clip(scene)
    put(scene, 1, "Black C", None)
    confirm(scene, print_, ("Black A", "9"), ("Black C", "0"))
    put(scene, 1, "Black C", "12:00")

    put(scene, 1, "Black C", None)

    assert booked(scene, print_) == {"Black A": 9, "Black C": 0}
    assert new_plates(scene, "Black C") == 176


# --- Every confirmed print that the swap may lie in -----------------------------------------------


def two_confirmed(scene: Scene) -> tuple[Attempt, Attempt]:
    earlier = clip(scene, started="09:10", ended="09:40")
    confirm(scene, earlier, ("Black A", "4"))
    later = clip(scene)
    confirm(scene, later, ("Black A", "9"))

    return earlier, later


@pytest.mark.parametrize("is_later_first", [True, False])
def test_an_unknown_swap_is_held_until_every_print_is_accounted_for(
    scene: Scene, *, is_later_first: bool
) -> None:
    earlier, later = two_confirmed(scene)
    put(scene, 1, "Black C", None)
    assert waits(scene, earlier) and waits(scene, later)
    answers = [(later, "9"), (earlier, "4")]

    if not is_later_first:
        answers.reverse()

    [(first, first_g), (second, second_g)] = answers
    confirm(scene, first, ("Black A", first_g), ("Black C", "0"))
    assert not waits(scene, first)
    assert new_plates(scene, "Black C") == 0

    confirm(scene, second, ("Black A", second_g), ("Black C", "0"))
    assert not waits(scene, second)
    assert new_plates(scene, "Black C") == 176


@pytest.mark.parametrize(
    ("since", "with_black_c"),
    [("12:00", []), ("10:30", ["later"]), ("09:20", ["earlier", "later"])],
)
def test_a_known_start_takes_the_question_from_the_prints_before_it(
    scene: Scene, since: str, with_black_c: list[str]
) -> None:
    earlier, later = two_confirmed(scene)
    put(scene, 1, "Black C", None)

    put(scene, 1, "Black C", since)

    found = {"earlier": booked(scene, earlier), "later": booked(scene, later)}
    assert [name for name, lines in found.items() if "Black C" in lines] == with_black_c
    assert (new_plates(scene, "Black C") == 0) is bool(with_black_c)


def test_a_weighing_after_both_prints_frees_the_other_spool(scene: Scene) -> None:
    two_confirmed(scene)
    put(scene, 1, "Black C", None)

    weighed = NewReading(gross_g=Decimal(376), measured_at=at("11:30"))
    spools.record_reading(scene.session, OWNER, scene.spools["Black C"], weighed)

    assert new_plates(scene, "Black C") == 176


def test_prints_before_the_last_known_content_are_not_asked(scene: Scene) -> None:
    earlier = clip(scene, started="09:10", ended="09:40")
    confirm(scene, earlier, ("Black A", "4"))
    scene.add("White", 584)
    put(scene, 1, "White", "09:50")
    print_ = clip(scene)
    confirm(scene, print_, ("White", "9"))

    put(scene, 1, "Black C", None)

    assert booked(scene, earlier) == {"Black A": 4}
    assert booked(scene, print_) == {"White": 9, "Black C": None}


# --- Confirmed while the slot change was undone ---------------------------------------------------


@pytest.mark.parametrize("named_first", [None, "12:00"])
def test_a_print_confirmed_while_the_change_was_undone_is_asked_when_it_is_put_back(
    scene: Scene, named_first: str | None
) -> None:
    """``named_first``: Black C had a known start, and only that became "I don't know"."""
    print_ = clip(scene)

    if named_first is not None:
        put(scene, 1, "Black C", named_first)

    changed = put(scene, 1, "Black C", None)
    [put_back] = undo(scene, changed.event_id)
    confirm(scene, print_, ("Black A", "9"))
    assert booked(scene, print_) == {"Black A": 9}

    [undo_again] = undo(scene, put_back)
    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert new_plates(scene, "Black C") == 0
    assert waits(scene, print_)

    [put_back] = undo(scene, undo_again)
    assert booked(scene, print_) == {"Black A": 9}
    assert new_plates(scene, "Black C") == 176

    undo(scene, put_back)
    assert booked(scene, print_) == {"Black A": 9, "Black C": None}

    put(scene, 1, "Black C", "12:30")
    assert booked(scene, print_) == {"Black A": 9}
    assert new_plates(scene, "Black C") == 176


def test_a_known_start_that_freed_the_spool_stays_once_the_print_is_confirmed(
    scene: Scene,
) -> None:
    """So "I don't know" can't come back for a print that was confirmed without Black C."""
    print_ = clip(scene)
    put(scene, 1, "Black C", None)
    changed = put(scene, 1, "Black C", "12:00")
    confirm(scene, print_, ("Black A", "9"))
    assert booked(scene, print_) == {"Black A": 9}

    with pytest.raises(ConflictError) as refusal:
        undo(scene, changed.event_id)

    assert refusal.value.code == "cannot_be_undone"
    assert booked(scene, print_) == {"Black A": 9}
    assert new_plates(scene, "Black C") == 176


def test_an_answer_given_while_the_change_was_undone_is_kept(scene: Scene) -> None:
    print_ = clip(scene)
    changed = put(scene, 1, "Black C", None)
    confirm(scene, print_, ("Black A", "9"), ("Black C", "0"))

    undo(scene, *undo(scene, changed.event_id))

    assert booked(scene, print_) == {"Black A": 9, "Black C": 0}
    assert new_plates(scene, "Black C") == 176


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


def test_an_unknown_start_during_a_running_print_holds_both_prints(scene: Scene) -> None:
    # D4, "I don't know" at Since when: "A confirmed print too: its grams stay, and the other
    # spool is held with an open line, also when it had joined the print before you answered
    # "I don't know"."
    earlier = clip(scene)
    confirm(scene, earlier, ("Black A", "9"))
    running = scene.start_print("Long one", 1, started="12:00", seen="12:30")

    put(scene, 1, "Black C", None)

    assert booked(scene, earlier) == {"Black A": 9, "Black C": None}
    assert set(in_print(scene, running)) == {"Black A", "Black C"}
    assert new_plates(scene, "Black C") == 0

    scene.end(running, "13:00")
    confirm(scene, running, ("Black A", "0"), ("Black C", "0"))
    assert new_plates(scene, "Black C") == 0
    assert waits(scene, earlier)

    confirm(scene, earlier, ("Black A", "9"), ("Black C", "0"))
    assert booked(scene, earlier) == {"Black A": 9, "Black C": 0}
    assert new_plates(scene, "Black C") == 176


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
