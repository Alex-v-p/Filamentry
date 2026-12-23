"""Weigh-ins, empty-spool weights, changes by hand and the explanation of a balance."""

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.signals import Provenance
from filamentry.spools import service as spools
from filamentry.spools.administration import EntryKind, NewAdjustment, NewReading
from filamentry.spools.contracts import AmountState, AttemptTimes
from tests.test_spools_support import (
    AFTER_PRINT,
    DURING_PRINT,
    PRINT_TIMES,
    STARTED_AT,
    WEIGHED_AT,
    add_spool,
    balance,
    count_events,
    hold,
    reserve,
    settle,
    stock_of,
    used,
    weigh,
)

pytestmark = pytest.mark.postgres


# --- Readings -----------------------------------------------------------------------------------


def test_t4_the_preview_shows_the_difference_and_stores_nothing(session: Session) -> None:
    black_b = add_spool(session)
    settle(session, uuid4(), [used(black_b, 44)])
    reading = NewReading(gross_g=Decimal(312), measured_at=AFTER_PRINT)
    preview = spools.preview_reading(session, black_b, reading)

    assert (preview.previous_net_g, preview.net_g, preview.delta_g) == (
        Decimal(114),
        Decimal(111),
        Decimal(-3),
    )
    assert preview.weigh_in_id is None
    assert balance(session, black_b) == (114, 0, 114)

    saved = spools.record_reading(session, OWNER, black_b, reading)

    assert (saved.net_g, saved.delta_g) == (Decimal(111), Decimal(-3))
    assert balance(session, black_b) == (111, 0, 111)
    assert count_events(session, "spool.weighed") == 1


def test_t4_a_weight_below_the_empty_spool_is_refused(session: Session) -> None:
    black_b = add_spool(session)

    with pytest.raises(InvalidInputError) as refused:
        weigh(session, black_b, 190, AFTER_PRINT)

    assert refused.value.code == "below_empty_weight"
    assert balance(session, black_b)[0] == 158


def test_an_older_reading_that_is_entered_late_changes_no_balance(session: Session) -> None:
    black_b = add_spool(session)
    older = NewReading(gross_g=Decimal(500), measured_at=WEIGHED_AT - timedelta(days=1))
    result = spools.record_reading(session, OWNER, black_b, older)

    assert not result.is_latest
    assert (result.delta_g, result.net_g) == (Decimal(0), Decimal(158))
    assert balance(session, black_b)[0] == 158


def test_a_reading_from_during_a_settled_print_is_refused(session: Session) -> None:
    black_b = add_spool(session)
    settle(session, uuid4(), [used(black_b, 44)])

    with pytest.raises(ConflictError) as refused:
        weigh(session, black_b, 339, DURING_PRINT)

    assert refused.value.code == "weigh_in_during_settled_print"


def test_a_reading_in_the_future_is_refused(session: Session) -> None:
    black_b = add_spool(session)

    with pytest.raises(InvalidInputError) as refused:
        weigh(session, black_b, 300, utc_now() + timedelta(hours=1))

    assert refused.value.code == "time_in_future"


def test_the_amount_goes_from_unknown_to_rough_to_measured(session: Session) -> None:
    spool_id = add_spool(session, "Mystery", None)
    unknown = stock_of(session, spool_id)

    assert unknown.amount_state is AmountState.UNKNOWN
    assert (unknown.net_g, unknown.available_g) == (None, None)

    rough = NewReading(rough_net_g=Decimal(300), measured_at=STARTED_AT)
    result = spools.record_reading(session, OWNER, spool_id, rough)

    assert result.delta_g is None
    assert stock_of(session, spool_id).amount_state is AmountState.ROUGH

    # Without an empty weight a scale reading says nothing about what is left.
    with pytest.raises(InvalidInputError) as refused:
        weigh(session, spool_id, 480, AFTER_PRINT)

    assert refused.value.code == "tare_unknown"

    weighed = NewReading(gross_g=Decimal(480), tare_g=Decimal(201), measured_at=AFTER_PRINT)
    spools.record_reading(session, OWNER, spool_id, weighed)

    assert stock_of(session, spool_id).amount_state is AmountState.MEASURED
    assert balance(session, spool_id)[0] == 279


def test_usage_of_a_spool_with_an_unknown_amount_keeps_it_unknown(session: Session) -> None:
    spool_id = add_spool(session, "Mystery", None)
    result = settle(session, uuid4(), [used(spool_id, 44)])

    assert result.lines[0].net_g is None
    assert balance(session, spool_id) == (None, 0, None)


def test_a_tare_above_an_earlier_reading_is_refused(session: Session) -> None:
    black_b = add_spool(session)

    with pytest.raises(InvalidInputError) as refused:
        spools.correct_tare(session, OWNER, black_b, Decimal(400))

    assert refused.value.code == "below_empty_weight"
    assert balance(session, black_b)[0] == 158


# --- Weigh to confirm ---------------------------------------------------------------------------


def test_s1_the_measured_difference_is_proposed_as_usage_and_never_applied(
    session: Session,
) -> None:
    black_b = add_spool(session)
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black_b, run_id))
    spools.link_run(session, attempt_id, run_id)
    spools.await_settlement(session, run_id, PRINT_TIMES)
    result = spools.record_reading(
        session, OWNER, black_b, NewReading(gross_g=Decimal(315), measured_at=AFTER_PRINT)
    )

    assert result.suggestion is not None
    assert result.suggestion.used_g == 44
    assert not result.suggestion.includes_estimates
    [proposed] = result.suggestion.prints
    assert (proposed.attempt_id, proposed.planned_run_id) == (attempt_id, run_id)
    assert count_events(session, "ledger.consumed") == 0

    settle(session, attempt_id, [used(black_b, 44)], run_id=run_id)

    assert balance(session, black_b) == (114, 0, 114)


def test_s1_an_unplanned_print_with_unknown_grams_is_proposed_too(session: Session) -> None:
    black_b = add_spool(session)
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, None)])
    reading = NewReading(gross_g=Decimal(315), measured_at=AFTER_PRINT)
    suggestion = spools.preview_reading(session, black_b, reading).suggestion

    assert suggestion is not None
    assert suggestion.used_g == 44
    assert [item.attempt_id for item in suggestion.prints] == [attempt_id]


@pytest.mark.parametrize(("gross_g", "measured_at"), [(339, DURING_PRINT), (365, AFTER_PRINT)])
def test_s1_nothing_is_proposed_when_the_difference_is_not_the_print(
    session: Session, gross_g: int, measured_at: datetime
) -> None:
    """Weighed while it still ran, or the spool became heavier."""
    black_b = add_spool(session)
    run_id = uuid4()
    reserve(session, hold(black_b, run_id))
    spools.await_settlement(session, run_id, PRINT_TIMES)
    reading = NewReading(gross_g=Decimal(gross_g), measured_at=measured_at)

    assert spools.preview_reading(session, black_b, reading).suggestion is None


@pytest.mark.parametrize("started", [False, True])
def test_s1_nothing_is_proposed_while_another_print_uses_the_spool(
    session: Session, started: bool
) -> None:
    black_b = add_spool(session)
    ended_run, other_run = uuid4(), uuid4()
    reserve(session, hold(black_b, ended_run, 60, 50), hold(black_b, other_run, 60, 50))
    spools.await_settlement(session, ended_run, PRINT_TIMES)

    if started:
        spools.link_run(session, uuid4(), other_run)

    reading = NewReading(gross_g=Decimal(300), measured_at=AFTER_PRINT)
    suggestion = spools.preview_reading(session, black_b, reading).suggestion

    assert (suggestion is None) == started


# --- Changes by hand ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "change_g", "left_g"),
    [
        (EntryKind.RECEIPT, 100, 258),
        (EntryKind.DISPOSAL, 58, 100),
        (EntryKind.CORRECTION, -8, 150),
    ],
)
def test_changes_by_hand_move_the_balance_with_a_reason(
    session: Session, kind: EntryKind, change_g: int, left_g: int
) -> None:
    black_b = add_spool(session)
    spools.adjust_spool(
        session, OWNER, black_b, NewAdjustment(kind, Decimal(change_g), "Tangled part")
    )

    assert balance(session, black_b)[0] == left_g
    assert count_events(session, "ledger.adjusted") == 1


@pytest.mark.parametrize(
    "change",
    [
        NewAdjustment(EntryKind.DISPOSAL, Decimal(159), "More than there is"),
        NewAdjustment(EntryKind.DISPOSAL, Decimal(5), "  "),
        NewAdjustment(EntryKind.RECEIPT, Decimal(0), "Nothing"),
        NewAdjustment(EntryKind.USAGE, Decimal(5), "Belongs to a print"),
    ],
)
def test_a_change_by_hand_that_makes_no_sense_is_refused(
    session: Session, change: NewAdjustment
) -> None:
    black_b = add_spool(session)

    with pytest.raises(InvalidInputError):
        spools.adjust_spool(session, OWNER, black_b, change)

    assert balance(session, black_b)[0] == 158


# --- Explaining ---------------------------------------------------------------------------------


def test_s2_the_explanation_adds_up_and_names_what_the_weigh_in_contains(
    session: Session,
) -> None:
    black_b = add_spool(session)
    earlier, later = uuid4(), uuid4()
    settle(session, earlier, [used(black_b, 44)])
    weigh(session, black_b, 312, AFTER_PRINT)
    settle(
        session,
        later,
        [used(black_b, 11, provenance=Provenance.SLICER)],
        times=AttemptTimes(
            AFTER_PRINT + timedelta(hours=1),
            AFTER_PRINT + timedelta(hours=2),
            AFTER_PRINT + timedelta(hours=2),
        ),
    )
    explained = spools.explain_balance(session, black_b)

    assert explained.anchor is not None
    assert (explained.anchor.gross_g, explained.anchor.balance_g) == (Decimal(312), Decimal(111))
    assert explained.anchor.grams == -3
    assert [(step.attempt_id, step.grams) for step in explained.contained] == [
        (earlier, Decimal(-44))
    ]
    assert [(step.attempt_id, step.grams) for step in explained.counted] == [(later, Decimal(-11))]
    assert explained.counted[-1].balance_g == explained.net_g == 100


def test_s2_an_entry_recorded_late_is_placed_when_it_took_effect(session: Session) -> None:
    black_b = add_spool(session)
    weigh(session, black_b, 315, AFTER_PRINT)
    settle(session, uuid4(), [used(black_b, 44)])
    explained = spools.explain_balance(session, black_b)

    assert explained.net_g == 114
    assert explained.counted == ()
    [contained] = explained.contained
    assert contained.occurred_at == PRINT_TIMES.ended_by
    assert contained.recorded_at > AFTER_PRINT
    assert not contained.counts


def test_the_ledger_pages_from_new_to_old_with_a_running_balance(session: Session) -> None:
    black_b = add_spool(session)
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)])
    settle(session, attempt_id, [used(black_b, 50)], corrects=1)
    newest, total = spools.spool_ledger(session, black_b, limit=1, offset=0)
    rest, _ = spools.spool_ledger(session, black_b, limit=10, offset=1)

    # The weigh-in, the first amount, its reversal and the corrected amount.
    assert total == 4
    assert newest[0].balance_g == 108
    assert sorted(step.grams for step in [*newest, *rest] if step.grams is not None) == [
        -50,
        -44,
        44,
    ]
    assert rest[-1].kind is None
