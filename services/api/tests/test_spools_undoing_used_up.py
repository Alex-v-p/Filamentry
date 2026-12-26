"""Undo and put back around used up and deleted spools: the same rules as marking them (D4)."""

from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter, UndoAvailability
from filamentry.core.errors import ConflictError
from filamentry.spools import service as spools
from filamentry.spools.administration import EntryKind, NewAdjustment
from tests.test_activity_sentences_support import the_entry
from tests.test_spools_shelf_support import PRINTER, at, free, load, planned, spool
from tests.test_spools_support import add_spool, reserve, stock_of

pytestmark = pytest.mark.postgres


@pytest.fixture
def black_a(session: Session) -> UUID:
    return spool(session, "Black A", 192)


def _in_slots(session: Session) -> list[UUID | None]:
    return [slot.spool_id for slot in spools.slot_states(session, PRINTER, [1, 2]).slots]


def _undo(session: Session, event_id: UUID) -> UUID:
    undone = spools.undo(session, OWNER, event_id).event_id
    assert undone is not None

    return undone


def _refused(session: Session, event_id: UUID) -> str:
    with pytest.raises(ConflictError) as refused, session.begin_nested():
        spools.undo(session, OWNER, event_id)

    return refused.value.code


def test_undoing_use_again_is_refused_while_something_is_reserved(
    session: Session, black_a: UUID
) -> None:
    spools.retire_spool(session, OWNER, black_a)
    spools.restore_spool(session, OWNER, black_a)
    reserve(session, planned(black_a, "Plate", "100", "90"))
    load(session, black_a, 1, at("08:05"))

    assert _refused(session, the_entry(session, "spool.restored").id) == "open_reservations"
    assert not stock_of(session, black_a).retired
    assert free(session, black_a).reserved_g == 100
    assert _in_slots(session) == [black_a, None]


def test_undoing_use_again_takes_the_spool_out_of_its_slot(session: Session, black_a: UUID) -> None:
    spools.retire_spool(session, OWNER, black_a)
    spools.restore_spool(session, OWNER, black_a)
    load(session, black_a, 1, at("08:05"))
    restored = the_entry(session, "spool.restored").id
    expected = spools.preview_undo(session, restored)
    undone = _undo(session, restored)

    # Before and after, and in the history for good.
    assert expected.back_in_slot == ((black_a, False),)
    assert "out of slot 1" in activity.get_event(session, undone).summary
    assert stock_of(session, black_a).retired
    assert _in_slots(session) == [None, None]

    _undo(session, undone)

    assert not stock_of(session, black_a).retired
    assert _in_slots(session) == [None, None]


def test_putting_used_up_back_is_refused_while_something_is_reserved(
    session: Session, black_a: UUID
) -> None:
    spools.retire_spool(session, OWNER, black_a)
    undone = _undo(session, the_entry(session, "spool.retired").id)
    reserve(session, planned(black_a, "Plate", "100", "90"))

    assert _refused(session, undone) == "open_reservations"
    assert not stock_of(session, black_a).retired


def test_putting_used_up_back_empties_the_slot_the_spool_is_in_by_then(
    session: Session, black_a: UUID
) -> None:
    load(session, black_a, 1, at("08:05"))
    spools.retire_spool(session, OWNER, black_a)
    undone = _undo(session, the_entry(session, "spool.retired").id)

    assert _in_slots(session) == [black_a, None]

    load(session, black_a, 2, at("09:00"), move=True)
    put_back = _undo(session, undone)

    assert "out of slot 2" in activity.get_event(session, put_back).summary

    assert stock_of(session, black_a).retired
    assert _in_slots(session) == [None, None]


@pytest.mark.parametrize("swapped_at", ["10:00", "08:05"])
def test_undoing_a_slot_change_never_puts_a_used_up_spool_back(
    session: Session, black_a: UUID, swapped_at: str
) -> None:
    """At 08:05 the change replaced the whole time that Black A was in the slot."""
    black_c = spool(session, "Black C", 176)
    load(session, black_a, 1, at("08:05"))
    load(session, black_c, 1, at(swapped_at))
    spools.retire_spool(session, OWNER, black_a)
    outcome = spools.undo(session, OWNER, _newest_slot_change(session))

    assert outcome.back_in_slot == ((black_a, False),)
    assert _in_slots(session) == [None, None]
    assert stock_of(session, black_a).retired

    assert outcome.event_id is not None
    _undo(session, outcome.event_id)

    assert _in_slots(session) == [black_c, None]


def test_a_slot_change_with_a_spool_that_is_used_up_since_is_not_put_back(
    session: Session, black_a: UUID
) -> None:
    load(session, black_a, 1, at("08:05"))
    undone = _undo(session, _newest_slot_change(session))
    spools.retire_spool(session, OWNER, black_a)

    assert _refused(session, undone) == "spool_retired"
    assert _in_slots(session) == [None, None]


def test_a_used_up_sample_leaves_its_slot_on_the_clock_of_the_recording(session: Session) -> None:
    sample = add_spool(session, "Black A", 192, sample_code="B-04")
    spools.retire_spool(session, OWNER, sample)
    spools.restore_spool(session, OWNER, sample)
    load(session, sample, 1, at("08:30"))
    spools.undo(session, OWNER, the_entry(session, "spool.restored").id, demo_now=at("12:00"))
    interval, empty = spools.slots_during(session, PRINTER, at("08:00"), at("20:00"))

    assert (interval.spool_id, interval.loaded_until) == (sample, at("12:00"))
    assert (empty.spool_id, empty.loaded_from) == (None, at("12:00"))


# --- Deleted for good -----------------------------------------------------------------------------


def test_deleting_a_spool_ends_the_undo_of_older_entries(session: Session, black_a: UUID) -> None:
    black_c = spool(session, "Black C", 176)
    load(session, black_a, 1, at("08:05"))
    load(session, black_c, 1, at("10:00"))
    swap = _newest_slot_change(session)
    thrown_away = NewAdjustment(EntryKind.DISPOSAL, Decimal(10), occurred_at=at("11:00"))
    spools.adjust_spool(session, OWNER, black_a, thrown_away)
    spools.retire_spool(session, OWNER, black_a)
    older = [
        swap,
        the_entry(session, "ledger.adjusted").id,
        the_entry(session, "spool.retired").id,
    ]
    spools.delete_spool(session, OWNER, black_a)

    for event_id in older:
        entry = activity.get_event(session, event_id)

        assert entry.undo.availability is UndoAvailability.IMPOSSIBLE
        assert _refused(session, event_id) == "cannot_be_undone"

    assert _in_slots(session) == [black_c, None]


def _newest_slot_change(session: Session) -> UUID:
    wanted = ActivityFilter(actions=("slot.assigned",))
    entries, _ = activity.list_events(session, wanted, limit=1)

    return entries[0].id
