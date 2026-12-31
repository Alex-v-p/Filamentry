"""One print that was recorded twice, and a weighing that asked about only one of the records.

Black A holds 192 g and is weighed at 172 g while Clip prints from slot 1, which is Unknown. Then
Black A turns out to be the spool in it. The print took 30 g, of which 10 g after the weighing.
"""

from dataclasses import replace
from datetime import datetime
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.spools import service as spools
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.contracts import SlotChange, SlotKind
from filamentry.spools.print_contracts import PrintReport
from tests.test_spools_shelf_support import (
    PRINTER,
    STARTED,
    WEIGHED_DURING,
    at,
    confirm,
    free,
    from_slot,
    load,
    name_now,
    over,
    running,
    spool,
    tell,
    weigh_scale,
)
from tests.test_spools_support import used

pytestmark = pytest.mark.postgres

NAMED = at("18:15")


@pytest.fixture
def black_a(session: Session) -> UUID:
    return spool(session, "Black A", 192)


def clip(session: Session, started_at: datetime | None = STARTED) -> PrintReport:
    report = running(from_slot(1), label="Clip", started_at=started_at)
    tell(session, report)

    return report


def merge(session: Session, absorbed: PrintReport, survivor: PrintReport) -> PrintReport:
    tell(session, replace(absorbed, uses=(), removed=True))
    merged = replace(survivor, merged_ids=(*survivor.merged_ids, absorbed.attempt_id))
    tell(session, merged)

    return merged


def amount(session: Session, spool_id: UUID) -> tuple[object, bool]:
    """What is left, and whether that is "at most". The history ends at the same."""
    now = free(session, spool_id)
    [newest, *_], _ = spools.spool_history(session, spool_id, limit=1, offset=0)
    assert (newest.left_g, newest.left_is_at_most) == (now.net_g, now.is_upper_bound)

    return now.net_g, now.is_upper_bound


# --- The answer goes along with the record that was merged ----------------------------------------


@pytest.mark.parametrize("survivor_started", ["17:58", "18:02", "18:14"])
def test_after_it_started_counts_for_the_record_that_is_left(
    session: Session, black_a: UUID, survivor_started: str
) -> None:
    """Also when the record that is left says that it only started after the weighing."""
    asked_about, other = clip(session), clip(session, at(survivor_started))
    weigh_scale(
        session, black_a, 372, WEIGHED_DURING, WeighedWhen.AFTER_START, asked_about.attempt_id
    )
    load(session, black_a, 1, NAMED)
    merged = merge(session, asked_about, other)

    assert amount(session, black_a) == (172, True)

    done = over(merged)
    tell(session, done)

    with pytest.raises(ConflictError) as asked:
        confirm(session, done, used(black_a, 30))

    assert asked.value.code == "weigh_in_during_print"

    confirm(session, done, used(black_a, 30, after_weigh_in_g=10))
    assert amount(session, black_a) == (162, False)


def test_before_it_started_counts_for_the_record_that_is_left(
    session: Session, black_a: UUID
) -> None:
    asked_about, earlier = clip(session), clip(session, at("17:58"))
    weigh_scale(session, black_a, 392, WEIGHED_DURING, WeighedWhen.BEFORE, asked_about.attempt_id)
    load(session, black_a, 1, NAMED)
    merged = merge(session, asked_about, earlier)

    assert amount(session, black_a) == (192, False)

    done = over(merged)
    tell(session, done)
    confirm(session, done, used(black_a, 30))
    assert amount(session, black_a) == (162, False)


def test_before_a_later_part_started_is_during_the_whole_print(
    session: Session, black_a: UUID
) -> None:
    """The first part had used filament by then, so what came off after it has to be asked."""
    load(session, black_a, 1, at("08:05"))
    first, second = clip(session, at("17:50")), clip(session)
    weigh_scale(session, black_a, 372, WEIGHED_DURING, WeighedWhen.BEFORE, second.attempt_id)
    merged = replace(first, merged_ids=(second.attempt_id,), later_part_ids=(second.attempt_id,))
    tell(session, replace(second, uses=(), removed=True))
    tell(session, merged)

    assert amount(session, black_a) == (172, True)

    done = over(merged)
    tell(session, done)

    with pytest.raises(ConflictError) as asked:
        confirm(session, done, used(black_a, 30))

    assert asked.value.code == "weigh_in_during_print"

    confirm(session, done, used(black_a, 30, after_weigh_in_g=10))
    assert amount(session, black_a) == (162, False)


def test_not_sure_counts_for_the_record_that_is_left(session: Session, black_a: UUID) -> None:
    asked_about, other = clip(session), clip(session, at("18:02"))
    weigh_scale(session, black_a, 372, WEIGHED_DURING, WeighedWhen.NOT_SURE, asked_about.attempt_id)
    load(session, black_a, 1, NAMED)
    merged = merge(session, asked_about, other)

    assert amount(session, black_a) == (192, True)

    done = over(merged)
    tell(session, done)
    confirm(session, done, used(black_a, 30))
    assert amount(session, black_a) == (162, False)


def test_undoing_the_merge_gives_the_answer_back_to_its_own_record(
    session: Session, black_a: UUID
) -> None:
    asked_about, later = clip(session), clip(session, at("18:14"))
    weigh_scale(
        session, black_a, 372, WEIGHED_DURING, WeighedWhen.AFTER_START, asked_about.attempt_id
    )
    load(session, black_a, 1, NAMED)
    merge(session, asked_about, later)

    # The other record turns out to be a print of its own, that began after the weighing.
    tell(session, later)
    assert amount(session, black_a) == (172, False)

    tell(session, asked_about)
    assert amount(session, black_a) == (172, True)


# --- A print that the weighing didn't ask about ---------------------------------------------------


def test_another_print_from_the_unknown_slot_asks_what_came_after_too(
    session: Session, black_a: UUID
) -> None:
    asked_about, other = clip(session, at("17:50")), clip(session)
    weigh_scale(
        session, black_a, 372, WEIGHED_DURING, WeighedWhen.AFTER_START, asked_about.attempt_id
    )
    name_now(session, black_a, 1, NAMED)

    first, second = over(asked_about), over(other)
    tell(session, first)
    tell(session, second)
    confirm(session, first, used(black_a, 0))
    assert amount(session, black_a) == (172, True)

    with pytest.raises(ConflictError) as asked:
        confirm(session, second, used(black_a, 30))

    assert asked.value.code == "weigh_in_during_print"

    confirm(session, second, used(black_a, 30, after_weigh_in_g=10))
    assert amount(session, black_a) == (162, False)


def test_a_spool_from_another_slot_was_weighed_before_it_joined(
    session: Session, black_a: UUID
) -> None:
    """It was in slot 2 until 18:15, so it can't have been the unknown spool in slot 1."""
    load(session, black_a, 2, at("08:05"))
    report = clip(session)
    weigh_scale(session, black_a, 392, WEIGHED_DURING)
    load(session, black_a, 1, NAMED, move=True)

    assert amount(session, black_a) == (192, False)

    done = over(report)
    tell(session, done)
    confirm(session, done, used(black_a, 30))
    assert amount(session, black_a) == (162, False)


def test_a_spool_that_is_put_in_an_empty_slot_was_weighed_before_it_joined(
    session: Session, black_a: UUID
) -> None:
    load(session, None, 1, at("18:05"))
    report = clip(session)
    weigh_scale(session, black_a, 392, WEIGHED_DURING, WeighedWhen.BEFORE, report.attempt_id)
    load(session, black_a, 1, NAMED)

    assert amount(session, black_a) == (192, False)


@pytest.mark.parametrize(("weighed", "at_most"), [("18:08", False), ("18:12", True)])
def test_a_spool_can_have_joined_from_when_the_slot_became_unknown(
    session: Session, black_a: UUID, weighed: str, at_most: bool
) -> None:
    black_c = spool(session, "Black C", 176)
    load(session, black_a, 1, at("08:05"))
    clip(session)
    spools.clear_slot(session, OWNER, SlotChange(PRINTER, SlotKind.FEEDER, 1, None, at("18:10")))
    weigh_scale(session, black_c, 370, at(weighed))
    name_now(session, black_c, 1, NAMED)

    assert amount(session, black_c) == (170, at_most)
