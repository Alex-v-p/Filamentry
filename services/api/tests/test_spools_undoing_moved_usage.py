"""Booking lines again that say what came off after a weighing, while the weighings changed since.

Clip printed from 18:01 to 18:40 with 30 g of Black A, which held 192 g.
"""

from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.spools import service as spools
from filamentry.spools.print_contracts import PrintReport, UsageMove, VoidReason
from tests.test_activity_sentences_support import the_entry
from tests.test_spools_shelf_support import (
    WEIGHED_AFTER,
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


@pytest.fixture
def black_a(session: Session) -> UUID:
    black_a = spool(session, "Black A", 192)
    load(session, black_a, 1, at("08:05"))

    return black_a


@pytest.fixture
def clip(session: Session, black_a: UUID) -> PrintReport:
    """Ended, not confirmed yet."""
    report = running(from_slot(1), label="Clip")
    tell(session, report)
    done = over(report)
    tell(session, done)

    return done


def amount(session: Session, spool_id: UUID) -> tuple[object, bool]:
    now = free(session, spool_id)

    return now.net_g, now.is_upper_bound


def move_and_back(session: Session, clip: PrintReport, black_a: UUID) -> None:
    black_c = spool(session, "Black C", 176)
    spools.move_usage(session, OWNER, [UsageMove(clip.attempt_id, 1, black_a, black_c)], "move")
    assert amount(session, black_c) == (146, False)

    spools.undo(session, OWNER, the_entry(session, "ledger.corrected").id)
    assert amount(session, black_c) == (176, False)


def remove_and_put_back(session: Session, clip: PrintReport, black_a: UUID, after_g: int) -> None:
    spools.void_usage(session, clip.attempt_id, "void", because=VoidReason.REMOVED)
    settle(
        session, clip.attempt_id, [used(black_a, 30, after_weigh_in_g=after_g)], times=clip.times
    )


@pytest.mark.parametrize("moved", [True, False])
def test_nothing_after_a_weighing_that_was_undone_since(
    session: Session, black_a: UUID, clip: PrintReport, moved: bool
) -> None:
    weigh_scale(session, black_a, 362, WEIGHED_AFTER)
    confirm(session, clip, used(black_a, 30, after_weigh_in_g=0))
    spools.undo(session, OWNER, the_entry(session, "spool.weighed").id)

    if moved:
        move_and_back(session, clip, black_a)
    else:
        remove_and_put_back(session, clip, black_a, 0)

    assert amount(session, black_a) == (162, False)


@pytest.mark.parametrize("moved", [True, False])
def test_all_of_it_with_a_weighing_since(
    session: Session, black_a: UUID, clip: PrintReport, moved: bool
) -> None:
    confirm(session, clip, used(black_a, 30, after_weigh_in_g=30))
    weigh_scale(session, black_a, 361, WEIGHED_AFTER)

    if moved:
        move_and_back(session, clip, black_a)
    else:
        remove_and_put_back(session, clip, black_a, 30)

    assert amount(session, black_a) == (161, False)

    spools.undo(session, OWNER, the_entry(session, "spool.weighed").id)
    assert amount(session, black_a) == (162, False)
