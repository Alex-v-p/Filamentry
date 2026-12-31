"""What went on and off one spool (H40): the lines and the amount after each of them."""

from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.spools import service as spools
from filamentry.spools.administration import EntryKind, NewAdjustment, NewReading, WeighedWhen
from filamentry.spools.contracts import AttemptTimes
from filamentry.spools.history_contracts import HistoryKind, HistoryLine, NotCountedReason
from filamentry.spools.print_contracts import PrintReport, UsageMove, VoidReason
from tests.test_activity_sentences_support import the_entry
from tests.test_spools_free_filament_support import figures
from tests.test_spools_shelf_support import (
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
from tests.test_spools_support import correct_amount, settle, used

pytestmark = pytest.mark.postgres

LOGGED = AttemptTimes(at("10:00"), at("11:00"), at("11:00"))


def _history(session: Session, spool_id: UUID) -> list[HistoryLine]:
    """Oldest first, and checked: it always ends at what is on the spool."""
    lines, total = spools.spool_history(session, spool_id, limit=50, offset=0)
    now = free(session, spool_id)

    assert total == len(lines)
    assert (lines[0].left_g, lines[0].left_is_at_most) == (now.net_g, now.is_upper_bound)

    return lines[::-1]


def _told(lines: list[HistoryLine]) -> list[tuple[object, ...]]:
    return [(line.kind, line.change_g, line.left_g) for line in lines]


@pytest.mark.parametrize("weighed_since", [False, True])
def test_c35_a_print_that_was_removed_and_put_back(session: Session, weighed_since: bool) -> None:
    white = spool(session, "White", "867.75", colour="White")
    clip = uuid4()
    settle(session, clip, [used(white, 8)], times=LOGGED)

    if weighed_since:
        weigh_scale(session, white, 1050, at("12:00"))

    spools.void_usage(session, clip, "void-key", because=VoidReason.REMOVED)
    settle(session, clip, [used(white, 8)], times=LOGGED)
    lines = [line for line in _history(session, white) if line.attempt_id == clip]

    if weighed_since:
        assert _told(lines[1:]) == [
            (HistoryKind.PRINT_REMOVED, 0, 850),
            (HistoryKind.PRINT_PUT_BACK, 0, 850),
        ]
        assert [(line.already_weighed, line.used_g) for line in lines[1:]] == [
            figures(True, 8),
            figures(True, 8),
        ]
    else:
        assert _told(lines) == [
            (HistoryKind.PRINT, -8, Decimal("859.75")),
            (HistoryKind.PRINT_REMOVED, 8, Decimal("867.75")),
            (HistoryKind.PRINT_PUT_BACK, -8, Decimal("859.75")),
        ]


def test_every_kind_of_weighing(session: Session) -> None:
    black_a = spool(session, "Black A", 192)
    load(session, black_a, 1, at("08:05"))
    label = running(from_slot(1))
    print_id = tell(session, label)
    weigh_scale(session, black_a, 391, at("18:10"), WeighedWhen.NOT_SURE, print_id)
    weigh_scale(session, black_a, 388, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)

    waiting = _history(session, black_a)
    assert _told(waiting) == [
        (HistoryKind.FIRST_AMOUNT, None, 192),
        (HistoryKind.WEIGHED_NOT_COUNTED, None, 192),
        (HistoryKind.WEIGHED, -4, 188),
        (HistoryKind.PRINT_OPEN, None, 188),
    ]
    assert waiting[1].not_counted is NotCountedReason.ORDER_UNKNOWN

    done = over(label)
    tell(session, done)
    confirm(session, done, used(black_a, 9, 1, after_weigh_in_g=5))
    correct_amount(session, black_a, 180, at("20:00"), "Scale was off")
    spools.correct_tare(session, OWNER, black_a, Decimal(199))
    lines = _history(session, black_a)

    assert _told(lines) == [
        (HistoryKind.FIRST_AMOUNT, None, 193),
        (HistoryKind.WEIGHED_NOT_COUNTED, None, 193),
        (HistoryKind.WEIGHED, -4, 189),
        (HistoryKind.PRINT, -5, 184),
        (HistoryKind.NUMBER_WAS_WRONG, -4, 180),
        (HistoryKind.EMPTY_WEIGHT_CHANGED, 0, 180),
    ]
    assert (lines[0].previous_net_g, lines[2].previous_net_g) == figures(192, 188)
    assert (lines[3].used_g, lines[4].note) == figures(9, "Scale was off")


def test_a_total_without_its_part_is_no_change_and_at_most(session: Session) -> None:
    black_a = spool(session, "Black A", 192)
    load(session, black_a, 1, at("08:05"))
    label = running(from_slot(1))
    print_id = tell(session, label)
    weigh_scale(session, black_a, 388, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)
    done = over(label)
    tell(session, done)
    total = replace(used(black_a, 9, 1), part_after_unknown=True)
    confirm(session, done, total)
    line = _history(session, black_a)[-1]

    assert (line.kind, line.change_g, line.used_g) == figures(HistoryKind.PRINT, 0, 9)
    assert line.left_is_at_most

    spools.void_usage(session, print_id, "void-key", because=VoidReason.MERGED)

    [*_, taken_back, _open_print] = _history(session, black_a)
    assert _told([taken_back]) == [(HistoryKind.PRINT_TAKEN_BACK, 0, 188)]
    assert taken_back.left_is_at_most


def test_h3_the_same_confirmation_again_is_a_line_of_its_own(session: Session) -> None:
    black_b = spool(session, "Black B", 158)
    attempt_id = uuid4()

    for key in ("first-key", "first-key", "other-key"):
        settle(session, attempt_id, [used(black_b, 44)], key=key, times=LOGGED)

    lines = _history(session, black_b)

    assert _told(lines)[1:] == [
        (HistoryKind.PRINT, -44, 114),
        (HistoryKind.ALREADY_RECORDED, 0, 114),
    ]


def test_grams_that_moved_and_an_undo(session: Session) -> None:
    black_a, black_c = spool(session, "Black A", 192), spool(session, "Black C", 176)
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_a, 4)], times=LOGGED)
    spools.move_usage(session, OWNER, [UsageMove(attempt_id, 1, black_a, black_c)], "move-key")
    spools.adjust_spool(
        session, OWNER, black_a, NewAdjustment(EntryKind.DISPOSAL, Decimal(10), "", at("12:00"))
    )
    spools.undo(session, OWNER, the_entry(session, "ledger.adjusted").id)
    left, came = _history(session, black_a), _history(session, black_c)

    assert _told(left)[1:] == [
        (HistoryKind.PRINT, -4, 188),
        (HistoryKind.THREW_AWAY, -10, 178),
        (HistoryKind.PRINT_MOVED, 4, 182),
        (HistoryKind.UNDONE, 10, 192),
    ]
    assert left[3].other_spool_id == black_c
    assert _told(came)[1:] == [(HistoryKind.PRINT_MOVED, -4, 172)]
    assert came[1].other_spool_id == black_a


def test_grams_that_moved_to_a_spool_weighed_since_the_print_came_off_it_first(
    session: Session,
) -> None:
    """Both spools were added after the print, and it was entered later that White was in use."""
    black, white = spool(session, "Black", None), spool(session, "White", None, colour="White")

    for spool_id in (black, white):
        spools.record_reading(
            session,
            OWNER,
            spool_id,
            NewReading(rough_net_g=Decimal(192), measured_at=at("12:00")),
        )

    attempt_id = uuid4()
    settle(session, attempt_id, [used(black, 5)], times=LOGGED)
    spools.move_usage(session, OWNER, [UsageMove(attempt_id, 1, black, white)], "move-key")
    left, came = _history(session, black), _history(session, white)

    assert [(line.kind, line.change_g) for line in left] == [
        (HistoryKind.PRINT, -5),
        (HistoryKind.FIRST_AMOUNT, None),
        (HistoryKind.PRINT_MOVED, 0),
    ]
    assert left[2].other_spool_id == white
    assert [(line.kind, line.change_g) for line in came] == [
        (HistoryKind.PRINT_MOVED, -5),
        (HistoryKind.FIRST_AMOUNT, None),
    ]
    assert (came[0].other_spool_id, came[0].happened_at) == (black, LOGGED.ended_by)
    # The weighing contains it, so no grams change.
    assert left[-1].left_g == came[-1].left_g


def test_a_spool_with_an_unknown_amount_shows_the_change_only(session: Session) -> None:
    sage = spool(session, "Sage 1", None, colour="Sage")
    settle(session, uuid4(), [used(sage, 22, provenance=Provenance.SLICER)], times=LOGGED)
    [line] = _history(session, sage)

    assert (line.change_g, line.left_g, line.is_estimate) == figures(-22, None, True)


def test_unknown_grams_that_a_later_weighing_settled(session: Session) -> None:
    black_a = spool(session, "Black A", 192)
    settle(session, uuid4(), [used(black_a, None)], times=LOGGED)

    assert _history(session, black_a)[-1].left_is_at_most

    spools.record_reading(
        session, OWNER, black_a, NewReading(gross_g=Decimal(383), measured_at=WEIGHED_AFTER)
    )

    assert _told(_history(session, black_a))[-1] == (HistoryKind.WEIGHED, -9, 183)


def test_the_history_comes_in_pages(session: Session) -> None:
    black_a = spool(session, "Black A", 192)
    weigh_scale(session, black_a, 390, at("09:00"))
    page, total = spools.spool_history(session, black_a, limit=1, offset=1)

    assert (total, [line.kind for line in page]) == (2, [HistoryKind.FIRST_AMOUNT])


# --- "At most" in the history and on the spool ----------------------------------------------------


def _clip_on_black_a(session: Session, gross_g: int, when: datetime) -> tuple[UUID, PrintReport]:
    """Clip runs from slot 1, and Black A was weighed there "After it started"."""
    black_a = spool(session, "Black A", 192)
    load(session, black_a, 1, at("08:05"))
    clip = running(from_slot(1), label="Clip")
    tell(session, clip)
    weigh_scale(session, black_a, gross_g, when, WeighedWhen.AFTER_START, clip.attempt_id)

    return black_a, clip


def test_an_end_reported_before_the_weighing_leaves_it_measured(session: Session) -> None:
    black_a, clip = _clip_on_black_a(session, 380, at("18:30"))
    done = over(clip, at("18:20"))
    tell(session, done)
    weighing = next(line for line in _history(session, black_a) if line.gross_g == 380)

    assert (weighing.left_g, weighing.left_is_at_most) == figures(180, False)

    confirm(session, done, used(black_a, 12), ended=at("18:20"))

    assert not any(line.left_is_at_most for line in _history(session, black_a))


def test_a_known_part_after_a_weighing_that_was_undone_stays_at_most(session: Session) -> None:
    black_a, clip = _clip_on_black_a(session, 372, WEIGHED_DURING)
    done = over(clip)
    tell(session, done)
    confirm(session, done, used(black_a, None, 1, after_weigh_in_g=10))
    spools.undo(session, OWNER, the_entry(session, "spool.weighed").id)
    newest = _history(session, black_a)[-1]

    assert (newest.left_g, newest.left_is_at_most) == figures(182, True)


def test_the_part_that_is_entered_later_ends_at_most(session: Session) -> None:
    black_a, clip = _clip_on_black_a(session, 372, WEIGHED_DURING)
    done = over(clip)
    tell(session, done)
    confirm(session, done, replace(used(black_a, 30, 1), part_after_unknown=True))
    assert _history(session, black_a)[-1].left_is_at_most

    confirm(session, done, used(black_a, 30, 1, after_weigh_in_g=10), corrects=1)
    newest = _history(session, black_a)[-1]

    assert (newest.kind, newest.left_g, newest.left_is_at_most) == (
        HistoryKind.PRINT_CORRECTED,
        *figures(162, False),
    )


def test_not_sure_about_a_spool_that_may_be_the_one_is_at_most(session: Session) -> None:
    black_a = spool(session, "Black A", 192)
    clip = running(from_slot(1), label="Clip")
    tell(session, clip)
    not_sure = WeighedWhen.NOT_SURE
    weigh_scale(session, black_a, 372, WEIGHED_DURING, not_sure, clip.attempt_id)
    newest = _history(session, black_a)[-1]

    assert (newest.left_g, newest.left_is_at_most) == figures(192, True)


def test_a_spool_that_joined_and_was_not_named_is_at_most(session: Session) -> None:
    """The print has no line on Black C, whose only line is its weighing."""
    black_a, black_c = spool(session, "Black A", 192), spool(session, "Black C", 176)
    load(session, black_a, 1, at("08:05"))
    clip = running(from_slot(1), label="Clip")
    tell(session, clip)
    load(session, black_c, 1, at("18:15"))
    done = over(clip)
    tell(session, done)
    confirm(session, done, used(black_a, 6, 1))
    [weighing] = _history(session, black_c)

    assert (weighing.left_g, weighing.left_is_at_most) == figures(176, True)
