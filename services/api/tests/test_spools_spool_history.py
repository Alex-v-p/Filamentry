"""What went on and off one spool (H40): the lines and the amount after each of them."""

from dataclasses import replace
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
from filamentry.spools.print_contracts import UsageMove, VoidReason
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
from tests.test_spools_support import settle, used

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
    wrong = NewAdjustment(EntryKind.CORRECTION, Decimal(180), "Scale was off", at("20:00"))
    spools.adjust_spool(session, OWNER, black_a, wrong)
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

    assert _told(_history(session, black_a))[-2] == (HistoryKind.PRINT_TAKEN_BACK, 0, 188)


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
