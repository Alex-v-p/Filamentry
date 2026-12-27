"""A spool that joined a confirmed print goes again, also when the owner saved the form meanwhile.

"Don't know yet" is no answer, so the open line goes with the spool. Grams stay (D4, "Undo of the
slot change takes the new spool off the print", criteria 60 and 61). Black A had 192 g. Black C has
176 g with 162 g reserved, so 14 g is free. The print ran from 18:01 to 18:40, with 9 g on Black A.
"""

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import SlotChanged
from filamentry.printer import attempts, completion
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.models import Attempt
from filamentry.spools import slot_starts
from filamentry.spools.contracts import UsageLine
from tests.filament_scene import Scene, at, enclosure_scene, follow
from tests.test_filament_slots_later import booked, clip, confirm, request, undo
from tests.test_filament_slots_swapped import put

pytestmark = pytest.mark.postgres

TYPED = Provenance.MANUAL
KINDS = ["reported", "logged"]


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)

    return enclosure_scene(session)


def print_of(scene: Scene, kind: str, black_a: str | None = "9") -> Attempt:
    if kind == "reported":
        print_ = clip(scene, started="18:01", ended="18:40")
        confirm(scene, print_, ("Black A", black_a))

        return print_

    grams = None if black_a is None else Decimal(black_a)

    return log(scene, (UsageLine(scene.spools["Black A"], 1, grams, TYPED),))


def log(scene: Scene, lines: tuple[UsageLine, ...]) -> Attempt:
    new = NewAttempt(
        AttemptState.SUCCEEDED,
        name="Clip",
        printer_id=scene.printer.id,
        started_at=at("18:01"),
        ended_at=at("18:40"),
        form=completion.Confirmation(lines=lines),
    )

    return attempts.log(scene.session, OWNER, new)


def is_free(scene: Scene, print_: Attempt) -> bool:
    """Black C is free as usual, and the print waits for nothing."""
    free = scene.free("Black C").new_plates_g == 14
    assert free == print_.settlement_complete

    return free


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("black_c", [None, "3"])
def test_the_undo_of_an_undo_takes_the_open_line_away(
    scene: Scene, kind: str, black_c: str | None
) -> None:
    put(scene, 1, "Black C", "17:00")
    black_a_in = put(scene, 1, "Black A", "18:01" if kind == "reported" else "18:10")
    print_ = print_of(scene, kind)
    undone = undo(scene, black_a_in.event_id)
    assert not is_free(scene, print_)
    confirm(scene, print_, ("Black A", "9"), ("Black C", black_c))

    put_back = undo(scene, *undone)

    if black_c is not None:
        assert booked(scene, print_) == {"Black A": 9, "Black C": 3}
        return

    assert booked(scene, print_) == {"Black A": 9}
    assert is_free(scene, print_)
    undo(scene, *put_back)
    assert not is_free(scene, print_)


@pytest.mark.parametrize("kind", KINDS)
def test_the_undo_of_a_swap_takes_the_open_line_away(scene: Scene, kind: str) -> None:
    print_ = print_of(scene, kind)
    black_c_in = put(scene, 1, "Black C", "18:10")
    assert not is_free(scene, print_)
    confirm(scene, print_, ("Black A", "9"), ("Black C", None))

    put_back = undo(scene, black_c_in.event_id)

    assert booked(scene, print_) == {"Black A": 9}
    assert is_free(scene, print_)
    undo(scene, *put_back)
    assert not is_free(scene, print_)


def in_since(scene: Scene, since: str | None) -> SlotChanged:
    """Black C in slot 1. None: "I don't know"."""
    return filament.change_slot(scene.session, OWNER, request(scene, since, spool="Black C"))


@pytest.fixture
def saved_at_seven(monkeypatch: pytest.MonkeyPatch) -> None:
    """ "I don't know" counts from the moment of saving, 19:00."""
    monkeypatch.setattr(slot_starts, "utc_now", lambda: at("19:00"))


@pytest.mark.usefixtures("saved_at_seven")
@pytest.mark.parametrize("kind", KINDS)
def test_an_unknown_start_that_is_put_back_takes_no_spool_out(scene: Scene, kind: str) -> None:
    print_ = print_of(scene, kind)
    first = put(scene, 1, "Black C", "18:10")
    confirm(scene, print_, ("Black A", "9"), ("Black C", None))
    unknown = in_since(scene, None)
    assert booked(scene, print_) == {"Black A": 9, "Black C": None}

    undone = undo(scene, unknown.event_id)
    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    put_back = undo(scene, *undone)

    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert not is_free(scene, print_)

    # Without the spool in the slot at all it still goes.
    undo(scene, *put_back)
    undo(scene, first.event_id)
    assert booked(scene, print_) == {"Black A": 9}
    assert is_free(scene, print_)


@pytest.mark.usefixtures("saved_at_seven")
@pytest.mark.parametrize("kind", KINDS)
def test_a_start_that_is_unknown_again_takes_no_spool_out(scene: Scene, kind: str) -> None:
    print_ = print_of(scene, kind)
    put(scene, 1, "Black C", "18:10")
    confirm(scene, print_, ("Black A", "9"), ("Black C", None))
    in_since(scene, None)
    corrected = in_since(scene, "18:20")

    undo(scene, corrected.event_id)

    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert not is_free(scene, print_)


# Black C joins by itself at 18:10. No form was saved since, so no line is booked for it.
BLACK_A_USED = pytest.mark.parametrize("black_a", ["9", None], ids=["9 g", "unknown grams"])


@pytest.mark.usefixtures("saved_at_seven")
@pytest.mark.parametrize("kind", KINDS)
@BLACK_A_USED
def test_an_unknown_start_keeps_a_spool_that_joined_without_a_form(
    scene: Scene, kind: str, black_a: str | None
) -> None:
    """ASSUMPTION(joined-unknown): D4 has "the same two lines and the same hold" for a print that
    isn't confirmed yet. One that is confirmed goes the same way."""
    print_ = print_of(scene, kind, black_a)
    grams = None if black_a is None else Decimal(black_a)
    black_c_in = put(scene, 1, "Black C", "18:10")
    before = scene.free("Black C")
    assert before.new_plates_g == 0

    unknown = in_since(scene, None)

    after = scene.free("Black C")
    assert (after.new_plates_g, after.is_upper_bound) == (0, before.is_upper_bound)
    assert booked(scene, print_) == {"Black A": grams, "Black C": None}
    assert not print_.settlement_complete

    # Undone, put back and undone: it stays. Without the swap it goes.
    [undone] = undo(scene, unknown.event_id)
    assert scene.free("Black C").new_plates_g == 0
    [put_back] = undo(scene, undone)
    assert scene.free("Black C").new_plates_g == 0
    undo(scene, put_back)
    undo(scene, black_c_in.event_id)
    assert booked(scene, print_) == {"Black A": grams}
    assert scene.free("Black C").new_plates_g == 14


@pytest.mark.usefixtures("saved_at_seven")
def test_a_known_time_after_the_print_takes_that_spool_out_again(scene: Scene) -> None:
    print_ = print_of(scene, "reported")
    put(scene, 1, "Black C", "18:10")
    in_since(scene, None)

    in_since(scene, "18:50")

    assert booked(scene, print_) == {"Black A": 9}
    assert is_free(scene, print_)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("has_lines", [False, True], ids=["result only", "with Black A"])
@BLACK_A_USED
def test_a_result_that_is_not_known_keeps_a_spool_that_joined_without_a_form(
    scene: Scene, kind: str, black_a: str | None, *, has_lines: bool
) -> None:
    """D6, "Every route of the grams", 5 and 6."""
    print_ = print_of(scene, kind, black_a)
    put(scene, 1, "Black C", "18:10")
    before = scene.free("Black C")
    assert before.new_plates_g == 0
    grams = None if black_a is None else Decimal(black_a)
    lines = (UsageLine(scene.spools["Black A"], 1, grams, TYPED),) if has_lines else None
    form = completion.Confirmation(
        result=OwnerResult.UNKNOWN, lines=lines, corrects=print_.settlement_number
    )

    completion.confirm(scene.session, OWNER, print_, form, "not known")

    after = scene.free("Black C")
    assert (after.new_plates_g, after.is_upper_bound) == (0, before.is_upper_bound)
    assert not print_.settlement_complete


def test_c60_the_named_spool_in_another_slot_takes_the_open_line_away(scene: Scene) -> None:
    put(scene, 1, "Black C", "17:00")
    black_a_in = put(scene, 1, "Black A", "18:10")
    print_ = print_of(scene, "logged")
    undo(scene, black_a_in.event_id)
    confirm(scene, print_, ("Black A", "9"), ("Black C", None))

    in_slot_3 = put(scene, 3, "Black A", "17:00")

    assert booked(scene, print_) == {"Black A": 9}
    assert is_free(scene, print_)
    undo(scene, in_slot_3.event_id)
    assert not is_free(scene, print_)


def test_a_spool_that_was_named_from_the_start_keeps_its_open_line(scene: Scene) -> None:
    """The owner logged the print with both, so the slots say nothing about Black C."""
    lines = tuple(
        UsageLine(scene.spools[name], None, None if grams is None else Decimal(grams), TYPED)
        for name, grams in (("Black A", "9"), ("Black C", None))
    )
    print_ = log(scene, lines)
    black_c_in = put(scene, 1, "Black C", "18:10")

    undo(scene, black_c_in.event_id)

    assert booked(scene, print_) == {"Black A": 9, "Black C": None}
    assert not is_free(scene, print_)
