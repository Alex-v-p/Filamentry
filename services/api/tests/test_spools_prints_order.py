"""The order of a print, a weighing and a slot change on one spool (D4, "Weighings and prints
together"; D6, "Weighed during the print").

Clip prints from slot 1 from 18:01 to 18:40, and nobody knows what is in that slot. Black A holds
192 g, is weighed at 172 g at 18:12, and turns out to be the spool in slot 1 at 18:15. The print
took 30 g, of which 10 g after the weighing, so 162 g is left whatever the order of the saves.
"""

from collections.abc import Callable
from dataclasses import replace
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.errors import ConflictError
from filamentry.spools import service as spools
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.contracts import SlotChange, SlotKind
from filamentry.spools.print_contracts import Measured, PrintReport, VoidReason
from tests.test_spools_shelf_support import (
    PRINTER,
    WEIGHED_AFTER,
    WEIGHED_DURING,
    at,
    confirm,
    free,
    from_slot,
    load,
    over,
    running,
    spool,
    tell,
    weigh_scale,
)
from tests.test_spools_support import settle, used

pytestmark = pytest.mark.postgres

NAMED = at("18:15")

AFTER_START = WeighedWhen.AFTER_START


@pytest.fixture
def black_a(session: Session) -> UUID:
    return spool(session, "Black A", 192)


@pytest.fixture
def clip(session: Session) -> PrintReport:
    """Prints from slot 1, which is Unknown."""
    report = running(from_slot(1), label="Clip")
    tell(session, report)

    return report


def finish(session: Session, report: PrintReport) -> PrintReport:
    done = over(report)
    tell(session, done)

    return done


def amount(session: Session, spool_id: UUID) -> tuple[object, object]:
    """What is left, and whether that is "at most". The history always ends at the same."""
    now = free(session, spool_id)
    [newest, *_], _ = spools.spool_history(session, spool_id, limit=1, offset=0)
    explained = spools.explain_balance(session, spool_id)

    assert (newest.left_g, newest.left_is_at_most) == (now.net_g, now.is_upper_bound)
    assert explained.net_g == now.net_g

    if explained.counted and not now.is_upper_bound:
        assert explained.counted[-1].balance_g == now.net_g

    return now.net_g, now.is_upper_bound


def undo_newest(session: Session, action: str) -> UUID:
    """Returns the entry that puts it back."""
    [entry], _ = activity.list_events(session, ActivityFilter(actions=(action,)), limit=1)
    undone = spools.undo(session, OWNER, entry.id)
    assert undone.event_id is not None

    return undone.event_id


# --- Weighed "After it started" ------------------------------------------------------------------


def test_grams_come_off_once_when_the_slot_is_named_after_the_weighing(
    session: Session, black_a: UUID, clip: PrintReport
) -> None:
    weigh_scale(session, black_a, 372, WEIGHED_DURING, AFTER_START, clip.attempt_id)
    assert amount(session, black_a) == (172, True)

    load(session, black_a, 1, NAMED)
    assert amount(session, black_a) == (172, True)
    assert free(session, black_a).new_plates_g == 0

    done = finish(session, clip)
    assert spools.used_before_weighing(session, clip.attempt_id, black_a) == 20

    with pytest.raises(ConflictError) as asked:
        confirm(session, done, used(black_a, 30))

    assert asked.value.code == "weigh_in_during_print"

    confirm(session, done, used(black_a, 30, after_weigh_in_g=10))

    assert amount(session, black_a) == (162, False)
    assert free(session, black_a).new_plates_g == 162


def test_without_the_part_after_the_weighing_it_stays_at_most(
    session: Session, black_a: UUID, clip: PrintReport
) -> None:
    weigh_scale(session, black_a, 372, WEIGHED_DURING, AFTER_START, clip.attempt_id)
    load(session, black_a, 1, NAMED)
    done = finish(session, clip)
    confirm(session, done, replace(used(black_a, 30), part_after_unknown=True))

    assert amount(session, black_a) == (172, True)
    assert free(session, black_a).new_plates_g == 142

    confirm(session, done, used(black_a, 30, after_weigh_in_g=10), corrects=1)

    assert amount(session, black_a) == (162, False)


@pytest.mark.parametrize("undone_first", [False, True])
def test_undoing_the_weighing_takes_the_whole_print_off_the_amount_before(
    session: Session, black_a: UUID, clip: PrintReport, undone_first: bool
) -> None:
    """``undone_first``: before the print is confirmed, so there is no part to enter."""
    weigh_scale(session, black_a, 372, WEIGHED_DURING, AFTER_START, clip.attempt_id)
    load(session, black_a, 1, NAMED)
    done = finish(session, clip)

    if undone_first:
        put_back = undo_newest(session, "spool.weighed")
        confirm(session, done, used(black_a, 30))
    else:
        confirm(session, done, used(black_a, 30, after_weigh_in_g=10))
        put_back = undo_newest(session, "spool.weighed")

    assert amount(session, black_a) == (162, False)

    spools.undo(session, OWNER, put_back)

    # Confirmed without the weighing, nobody said what came off after it.
    assert amount(session, black_a) == ((172, True) if undone_first else (162, False))


def test_undoing_the_slot_change_leaves_the_answer_as_it_was(
    session: Session, black_a: UUID, clip: PrintReport
) -> None:
    weigh_scale(session, black_a, 372, WEIGHED_DURING, AFTER_START, clip.attempt_id)
    load(session, black_a, 1, NAMED)
    put_back = undo_newest(session, "slot.assigned")

    assert amount(session, black_a) == (172, True)
    assert free(session, black_a).new_plates_g == 0

    # Unknown again, and chosen in the form.
    done = finish(session, clip)
    confirm(session, done, used(black_a, 30, after_weigh_in_g=10))
    assert amount(session, black_a) == (162, False)

    spools.undo(session, OWNER, put_back)
    assert amount(session, black_a) == (162, False)


def test_the_last_of_two_weighings_splits_the_print(
    session: Session, black_a: UUID, clip: PrintReport
) -> None:
    """12 g before the first, 8 g until the second and 10 g after it."""
    weigh_scale(session, black_a, 380, at("18:08"), AFTER_START, clip.attempt_id)
    weigh_scale(session, black_a, 372, WEIGHED_DURING, AFTER_START, clip.attempt_id)
    load(session, black_a, 1, NAMED)
    done = finish(session, clip)
    confirm(session, done, used(black_a, 30, after_weigh_in_g=10))
    assert amount(session, black_a) == (162, False)

    undo_newest(session, "spool.weighed")

    # The first one counts again: 10 g surely came off after it, and of 20 g nobody knows.
    assert amount(session, black_a) == (170, True)
    assert free(session, black_a).new_plates_g == 150


def test_a_weighing_after_the_print_keeps_the_part_after_the_one_during_it(
    session: Session, black_a: UUID, clip: PrintReport
) -> None:
    weigh_scale(session, black_a, 372, WEIGHED_DURING, AFTER_START, clip.attempt_id)
    load(session, black_a, 1, NAMED)
    done = finish(session, clip)
    weigh_scale(session, black_a, 361, WEIGHED_AFTER)
    confirm(session, done, used(black_a, 30, after_weigh_in_g=10))
    assert amount(session, black_a) == (161, False)

    undo_newest(session, "spool.weighed")
    assert amount(session, black_a) == (162, False)


def test_the_print_before_it_does_not_get_these_grams(session: Session, black_a: UUID) -> None:
    """The weighing shows the use of both prints, so it measures neither of them."""
    load(session, black_a, 1, at("08:05"))
    hook = running(from_slot(1), label="Desk hook", started_at=at("16:00"))
    tell(session, over(hook, at("17:00")))
    spools.clear_slot(session, OWNER, SlotChange(PRINTER, SlotKind.FEEDER, 1, None, at("17:30")))
    clip = running(from_slot(1), label="Clip")
    tell(session, clip)
    weigh_scale(session, black_a, 372, WEIGHED_DURING, AFTER_START, clip.attempt_id)
    load(session, black_a, 1, NAMED)

    measured = spools.measured_by_weighing(session, hook.attempt_id)[black_a]
    assert not isinstance(measured, Measured)


def test_after_it_ended_becomes_after_it_started_when_it_still_printed(
    session: Session, black_a: UUID, clip: PrintReport
) -> None:
    """D4, "After weighing during a print": an end that lies after the weighing."""
    weigh_scale(session, black_a, 372, WEIGHED_DURING, WeighedWhen.AFTER_END, clip.attempt_id)
    load(session, black_a, 1, NAMED)
    assert amount(session, black_a) == (172, False)

    done = finish(session, clip)
    assert amount(session, black_a) == (172, True)

    confirm(session, done, used(black_a, 30, after_weigh_in_g=10))
    assert amount(session, black_a) == (162, False)


# --- The other answers ---------------------------------------------------------------------------


@pytest.mark.parametrize("named_first", [False, True])
def test_before_it_started_takes_the_whole_print_off(
    session: Session, black_a: UUID, clip: PrintReport, named_first: bool
) -> None:
    """192 g on the scale, weighed before the print and saved during it."""
    if named_first:
        load(session, black_a, 1, at("18:10"))

    weigh_scale(session, black_a, 392, WEIGHED_DURING, WeighedWhen.BEFORE, clip.attempt_id)

    if not named_first:
        load(session, black_a, 1, NAMED)

    assert amount(session, black_a) == (192, False)

    confirm(session, finish(session, clip), used(black_a, 30))
    assert amount(session, black_a) == (162, False)


def test_not_sure_takes_the_whole_print_off_the_amount_before(
    session: Session, black_a: UUID, clip: PrintReport
) -> None:
    weigh_scale(session, black_a, 372, WEIGHED_DURING, WeighedWhen.NOT_SURE, clip.attempt_id)
    load(session, black_a, 1, NAMED)
    assert amount(session, black_a) == (192, True)

    confirm(session, finish(session, clip), used(black_a, 30))
    assert amount(session, black_a) == (162, False)


def test_a_new_spool_weighed_before_it_went_in_the_slot_was_weighed_before_the_print(
    session: Session, black_a: UUID
) -> None:
    """D4, "Slots": a real swap, so no question came with that weighing."""
    black_c = spool(session, "Black C", 176)
    load(session, black_a, 1, at("08:05"))
    clip = running(from_slot(1), label="Clip")
    tell(session, clip)
    weigh_scale(session, black_c, 370, WEIGHED_DURING)
    load(session, black_c, 1, NAMED)
    done = finish(session, clip)
    confirm(session, done, used(black_a, 6), used(black_c, 3))

    assert amount(session, black_a) == (186, False)
    assert amount(session, black_c) == (167, False)


# --- Grams "after the weighing" that the order doesn't allow -------------------------------------


@pytest.mark.parametrize("total_g", [30, None])
@pytest.mark.parametrize(
    "weigh",
    [
        lambda session, spool_id, clip: None,
        lambda session, spool_id, clip: weigh_scale(
            session, spool_id, 392, WEIGHED_DURING, WeighedWhen.BEFORE, clip.attempt_id
        ),
        lambda session, spool_id, clip: weigh_scale(
            session, spool_id, 372, WEIGHED_DURING, WeighedWhen.NOT_SURE, clip.attempt_id
        ),
        lambda session, spool_id, clip: weigh_scale(session, spool_id, 362, WEIGHED_AFTER),
    ],
    ids=["never", "before", "not_sure", "after_the_end"],
)
def test_a_part_after_a_weighing_that_was_not_during_the_print_is_refused(
    session: Session,
    black_a: UUID,
    clip: PrintReport,
    weigh: Callable[[Session, UUID, PrintReport], object],
    total_g: int | None,
) -> None:
    load(session, black_a, 1, NAMED)
    weigh(session, black_a, clip)
    done = finish(session, clip)
    before = amount(session, black_a)

    with pytest.raises(ConflictError) as refused, session.begin_nested():
        confirm(session, done, used(black_a, total_g, after_weigh_in_g=10))

    assert refused.value.code == "weigh_in_not_during_print"
    assert amount(session, black_a) == before


@pytest.mark.parametrize("used_g", [0, 30])
def test_all_of_it_after_a_weighing_before_the_print_is_true(
    session: Session, black_a: UUID, clip: PrintReport, used_g: int
) -> None:
    load(session, black_a, 1, NAMED)
    confirm(session, finish(session, clip), used(black_a, used_g, after_weigh_in_g=used_g))

    assert amount(session, black_a) == (192 - used_g, False)


def test_nothing_after_a_weighing_after_the_end_is_true(
    session: Session, black_a: UUID, clip: PrintReport
) -> None:
    """ "Yes, the print was done": the form can be older than the end that was reported since."""
    load(session, black_a, 1, NAMED)
    done = finish(session, clip)
    weigh_scale(session, black_a, 362, WEIGHED_AFTER)
    confirm(session, done, used(black_a, 30, after_weigh_in_g=0))

    assert amount(session, black_a) == (162, False)


@pytest.mark.parametrize(("total_g", "expected"), [(30, (162, False)), (None, (182, True))])
def test_a_removed_print_is_put_back_as_it_was_confirmed(
    session: Session,
    black_a: UUID,
    clip: PrintReport,
    total_g: int | None,
    expected: tuple[int, bool],
) -> None:
    """Also when its weighing was undone since: the owner says nothing new here."""
    weigh_scale(session, black_a, 372, WEIGHED_DURING, AFTER_START, clip.attempt_id)
    done = finish(session, clip)
    line = used(black_a, total_g, after_weigh_in_g=10)
    confirm(session, done, line)
    put_back = undo_newest(session, "spool.weighed")
    assert amount(session, black_a) == expected

    spools.void_usage(session, clip.attempt_id, "void", because=VoidReason.REMOVED)
    settle(session, clip.attempt_id, [line], times=done.times)
    assert amount(session, black_a) == expected

    spools.undo(session, OWNER, put_back)
    assert amount(session, black_a) == (162, False)


# --- A slot that is Unknown from halfway ---------------------------------------------------------


def test_a_weighing_from_before_the_slot_was_unknown_stays_measured(
    session: Session, black_a: UUID
) -> None:
    """Black D lay on the shelf, so the print can only have used it after that weighing."""
    black_d = spool(session, "Black D", 510)
    load(session, black_a, 1, at("08:05"))
    clip = running(from_slot(1), label="Clip")
    tell(session, clip)
    weigh_scale(session, black_d, 700, WEIGHED_DURING)
    spools.clear_slot(session, OWNER, SlotChange(PRINTER, SlotKind.FEEDER, 1, None, NAMED))

    assert amount(session, black_d) == (500, False)
    # It may be the one, so it is held.
    assert free(session, black_d).new_plates_g == 0

    done = finish(session, clip)
    confirm(session, done, used(black_a, 5), used(black_d, 6))

    assert amount(session, black_a) == (187, False)
    assert amount(session, black_d) == (494, False)


def test_a_weighing_while_the_slot_was_unknown_asks_what_came_after(
    session: Session, black_a: UUID
) -> None:
    black_d = spool(session, "Black D", 510)
    load(session, black_a, 1, at("08:05"))
    clip = running(from_slot(1), label="Clip")
    tell(session, clip)
    spools.clear_slot(session, OWNER, SlotChange(PRINTER, SlotKind.FEEDER, 1, None, at("18:10")))
    weigh_scale(session, black_d, 700, WEIGHED_DURING, AFTER_START, clip.attempt_id)

    assert amount(session, black_d) == (500, True)

    done = finish(session, clip)

    with pytest.raises(ConflictError) as asked:
        confirm(session, done, used(black_a, 5), used(black_d, 6))

    assert asked.value.code == "weigh_in_during_print"
