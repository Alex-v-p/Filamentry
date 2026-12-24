"""Undoing entries of this module, and putting them back. "C9" is criterion 9 of D4."""

from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.errors import ConflictError
from filamentry.spools import service as spools
from filamentry.spools.administration import EntryKind, NewAdjustment, NewReading, WeighedWhen
from filamentry.spools.contracts import SlotChange, SlotColourAnswer, SlotContent, SlotKind
from tests.test_activity_sentences_support import the_entry
from tests.test_spools_shelf_support import (
    PRINTER,
    WEIGHED_AFTER,
    WEIGHED_DURING,
    at,
    confirm,
    fill_shelf,
    free,
    load,
    over,
    running,
    shown,
    spool,
    tell,
    weigh_scale,
)
from tests.test_spools_support import used

pytestmark = pytest.mark.postgres


@pytest.fixture
def black_a(session: Session) -> UUID:
    return spool(session, "Black A", 192)


def _left(session: Session, spool_id: UUID) -> Decimal | None:
    return free(session, spool_id).net_g


def _throw_away(session: Session, spool_id: UUID, when: datetime) -> None:
    disposal = NewAdjustment(EntryKind.DISPOSAL, Decimal(10), occurred_at=when)
    spools.adjust_spool(session, OWNER, spool_id, disposal)


def _undo(session: Session, action: str) -> UUID:
    """Undoes the newest entry with this action, checks the preview, and returns the undo."""
    [entry], _ = activity.list_events(session, ActivityFilter(actions=(action,)), limit=1)
    expected = spools.preview_undo(session, entry.id)
    outcome = spools.undo(session, OWNER, entry.id)

    assert outcome.event_id is not None
    assert replace(outcome, event_id=None) == expected

    return outcome.event_id


def test_c32_an_undo_counts_from_the_moment_of_what_it_takes_back(
    session: Session, black_a: UUID
) -> None:
    _throw_away(session, black_a, at("09:00", 15))
    weigh_scale(session, black_a, 387, at("09:00", 16))
    undone = _undo(session, "ledger.adjusted")

    assert _left(session, black_a) == 187
    assert activity.get_event(session, undone).summary.startswith("Undid: Threw away 10 g")
    assert "No change." in activity.get_event(session, undone).summary


def test_without_a_weighing_the_grams_come_back_and_go_again(
    session: Session, black_a: UUID
) -> None:
    _throw_away(session, black_a, at("09:00"))

    assert _left(session, black_a) == 182

    undone = _undo(session, "ledger.adjusted")

    assert _left(session, black_a) == 192

    with pytest.raises(ConflictError) as twice:
        spools.undo(session, OWNER, the_entry(session, "ledger.adjusted").id)

    assert twice.value.code == "already_undone"

    put_back = spools.undo(session, OWNER, undone)

    assert _left(session, black_a) == 182
    assert put_back.event_id is not None

    spools.undo(session, OWNER, put_back.event_id)

    assert _left(session, black_a) == 192


def test_undoing_a_weighing_works_the_amount_out_again(session: Session) -> None:
    """The weighing of 388 undone after "9, I don't know": 192 - 9, and exact again."""
    shelf = fill_shelf(session)
    label = running()
    print_id = tell(session, label)
    weigh_scale(session, shelf.black_a, 388, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)
    done = over(label)
    tell(session, done)
    unknown_part = replace(used(shelf.black_a, 9, 1), part_after_unknown=True)
    confirm(session, done, unknown_part, used(shelf.white, 6, 2))
    undone = _undo(session, "spool.weighed")

    assert shown(session, shelf.black_a) == (183, False, 174, 9, 9)

    spools.undo(session, OWNER, undone)

    assert shown(session, shelf.black_a) == (188, True, 174, None, 5)


def test_undoing_a_weighing_after_the_print_holds_the_spool_again(session: Session) -> None:
    shelf = fill_shelf(session)
    tell(session, over(running()))
    weigh_scale(session, shelf.black_a, 383, WEIGHED_AFTER)

    assert shown(session, shelf.black_a)[-1] == 9

    _undo(session, "spool.weighed")

    assert shown(session, shelf.black_a) == (192, False, 174, 18, 0)


def test_a_weighing_can_only_be_undone_while_it_is_the_last(
    session: Session, black_a: UUID
) -> None:
    weigh_scale(session, black_a, 388, at("09:00"))
    first = the_entry(session, "spool.weighed")
    weigh_scale(session, black_a, 380, at("10:00"))

    with pytest.raises(ConflictError) as refused:
        spools.undo(session, OWNER, first.id)

    assert refused.value.context["reason"] == "newer_weighing"


def test_c9_the_empty_weight_works_out_every_weighing_again(
    session: Session, black_a: UUID
) -> None:
    weigh_scale(session, black_a, 407, at("09:00"))
    corrected = spools.correct_tare(session, OWNER, black_a, Decimal(205))

    assert [one.net_g for one in corrected.readings] == [187, 202]

    undone = _undo(session, "spool.tare_corrected")
    lines, _ = spools.spool_history(session, black_a, limit=9, offset=0)

    assert _left(session, black_a) == 207
    assert spools.get_spool(session, black_a).saved_tare_g == 200
    assert [line.left_g for line in lines if line.gross_g is not None] == [207, 192]

    spools.undo(session, OWNER, undone)

    assert _left(session, black_a) == 202


def test_a_first_empty_weight_counts_the_weighings_that_waited(session: Session) -> None:
    sage = spool(session, "Sage 1", None, colour="Sage")
    kept = weigh_scale(session, sage, 640, at("09:00"))

    assert (kept.net_g, kept.not_counted) == (None, "empty_weight_unknown")
    assert free(session, sage).net_g is None

    spools.correct_tare(session, OWNER, sage, Decimal(200))

    assert _left(session, sage) == 440

    _undo(session, "spool.tare_corrected")

    assert _left(session, sage) is None
    assert spools.get_spool(session, sage).saved_tare_g is None


def test_a_weighing_that_brought_the_empty_weight_takes_it_back(session: Session) -> None:
    sage = spool(session, "Sage 1", None, colour="Sage")
    weigh_scale(session, sage, 640, at("09:00"))
    reading = NewReading(Decimal(630), tare_g=Decimal(200), measured_at=at("10:00"))
    spools.record_reading(session, OWNER, sage, reading)

    assert _left(session, sage) == 430

    _undo(session, "spool.weighed")

    assert _left(session, sage) is None


def test_changed_details_go_back(session: Session, black_a: UUID) -> None:
    read = spools.get_spool(session, black_a)
    wanted = replace(read.description, label="Shelf 2", price=Decimal("21.99"), lot="L-7")
    spools.update_spool(session, OWNER, black_a, wanted, version_read=read.version)
    undone = _undo(session, "spool.updated")

    assert spools.get_spool(session, black_a).description == read.description

    spools.undo(session, OWNER, undone)

    assert spools.get_spool(session, black_a).description == wanted


# --- Slots and used up ----------------------------------------------------------------------------


def _in_slot(session: Session, channel: int) -> tuple[SlotContent, UUID | None]:
    slot = spools.slot_states(session, PRINTER, [1, 2, 3]).slots[channel - 1]

    return slot.content, slot.spool_id


def test_undoing_a_slot_change_takes_the_new_spool_off_the_print(session: Session) -> None:
    shelf = fill_shelf(session)
    tell(session, running())
    load(session, shelf.black_c, 1, at("18:10"))

    assert shown(session, shelf.black_c)[-1] == 0

    undone = _undo(session, "slot.assigned")

    assert _in_slot(session, 1) == (SlotContent.SPOOL, shelf.black_a)
    assert shown(session, shelf.black_c)[-1] == 14

    spools.undo(session, OWNER, undone)

    assert _in_slot(session, 1) == (SlotContent.SPOOL, shelf.black_c)
    assert shown(session, shelf.black_c)[-1] == 0


@pytest.mark.parametrize("is_taken", [False, True])
def test_used_up_goes_back_into_its_slot_only_when_that_is_empty(
    session: Session, is_taken: bool
) -> None:
    black_d, orange = spool(session, "Black D", 164), spool(session, "Orange", 612, colour="Orange")
    load(session, black_d, 3, at("08:05"))
    spools.retire_spools(session, OWNER, [black_d, orange])
    entry = the_entry(session, "spool.retired")

    assert entry.summary.startswith("Marked 2 spools as used up")
    assert _in_slot(session, 3)[0] is SlotContent.UNKNOWN

    if is_taken:
        black_e = spool(session, "Black E", 500)
        spools.assign_slot(session, OWNER, SlotChange(PRINTER, SlotKind.FEEDER, 3, black_e))

    outcome = spools.undo(session, OWNER, entry.id)

    assert outcome.back_in_slot == ((black_d, not is_taken),)
    assert not spools.get_spool(session, black_d).stock.retired
    assert (_in_slot(session, 3)[1] == black_d) is not is_taken


def test_white_is_right_until_the_slot_gets_another_spool(session: Session) -> None:
    """C25: the answer is stored for every device."""
    shelf = fill_shelf(session)
    answer = SlotColourAnswer(PRINTER, SlotKind.FEEDER, 2, shelf.white, "Black")

    assert spools.keep_slot_spool(session, OWNER, answer)
    assert not spools.keep_slot_spool(session, OWNER, answer)
    assert spools.slot_colour_answers(session, PRINTER) == [answer]
    assert the_entry(session, "slot.kept").summary.startswith("Kept White W-01 in slot 2")

    undone = _undo(session, "slot.kept")
    assert spools.slot_colour_answers(session, PRINTER) == []

    spools.undo(session, OWNER, undone)
    load(session, shelf.black_b, 2, at("09:00"))

    assert spools.slot_colour_answers(session, PRINTER) == []

    with pytest.raises(ConflictError) as refused:
        spools.keep_slot_spool(session, OWNER, answer)

    assert refused.value.code == "slot_changed"


def test_a_confirmation_is_not_undone_here(session: Session, black_a: UUID) -> None:
    done = over(running())
    tell(session, done)
    confirm(session, done, used(black_a, 9, 1))

    with pytest.raises(ConflictError) as refused:
        spools.undo(session, OWNER, the_entry(session, "ledger.consumed").id)

    assert refused.value.code == "cannot_be_undone"
    assert _left(session, black_a) == 183
