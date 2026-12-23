"""Settling a print: acceptance rows A1 to A17, A47 and A51."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.signals import Provenance
from filamentry.spools import service as spools
from filamentry.spools.contracts import AttemptTimes, LineEffect, ReservationState
from filamentry.spools.models import SettlementLine, SettlementRow
from tests.test_spools_support import (
    AFTER_PRINT,
    DURING_PRINT,
    ENDED_AT,
    PRINT_TIMES,
    STARTED_AT,
    WEIGHED_AT,
    add_spool,
    balance,
    count_events,
    hold,
    reserve,
    settle,
    states,
    stock_of,
    used,
    weigh,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def black_b(session: Session) -> UUID:
    return add_spool(session)


@pytest.fixture
def failed_run(session: Session, black_b: UUID) -> UUID:
    """Run 06 reserved 150 g on Black B and failed; the usage is not known yet (A1, A2)."""
    run_id = uuid4()
    reserve(session, hold(black_b, run_id))
    spools.await_settlement(session, run_id, PRINT_TIMES)

    return run_id


def test_a1_a2_a_reservation_waits_in_full_until_the_usage_is_confirmed(
    session: Session, black_b: UUID
) -> None:
    run_id = uuid4()
    reserve(session, hold(black_b, run_id))

    assert balance(session, black_b) == (158, 150, 8)

    spools.await_settlement(session, run_id, PRINT_TIMES)
    spools.await_settlement(session, run_id, PRINT_TIMES)

    assert balance(session, black_b) == (158, 150, 8)
    assert states(session, run_id) == [ReservationState.AWAITING_SETTLEMENT]
    assert count_events(session, "reservation.awaiting_usage") == 1


def test_a3_settling_deducts_the_usage_and_closes_the_reservation(
    session: Session, black_b: UUID, failed_run: UUID
) -> None:
    result = settle(session, uuid4(), [used(black_b, 44)], run_id=failed_run)

    assert balance(session, black_b) == (114, 0, 114)
    assert states(session, failed_run) == [ReservationState.CONSUMED]
    assert (result.number, result.changed, result.complete) == (1, True, True)
    assert (result.lines[0].effect, result.lines[0].net_g) == (LineEffect.DEDUCTED, Decimal(114))


@pytest.mark.parametrize("second_key", ["same-key", "other-key"])
def test_a4_a6_the_same_usage_again_changes_nothing(
    session: Session, black_b: UUID, failed_run: UUID, second_key: str
) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)], run_id=failed_run, key="same-key")
    revision = stock_of(session, black_b).stock_revision

    repeated = settle(session, attempt_id, [used(black_b, 44)], run_id=failed_run, key=second_key)

    assert (repeated.number, repeated.changed) == (1, False)
    assert balance(session, black_b) == (114, 0, 114)
    assert stock_of(session, black_b).stock_revision == revision
    assert count_events(session, "ledger.consumed") == 1


def test_a6_an_accepted_estimate_and_the_same_typed_amount_count_once(
    session: Session, black_b: UUID
) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44, provenance=Provenance.SLICER)])
    repeated = settle(session, attempt_id, [used(black_b, 44)])

    assert (repeated.number, repeated.changed) == (1, False)
    assert stock_of(session, black_b).estimated_since_g == 44

    # Said as a correction, the same grams do become a confirmed amount.
    corrected = settle(session, attempt_id, [used(black_b, 44)], corrects=1)

    assert (corrected.number, corrected.changed) == (2, True)
    assert stock_of(session, black_b).estimated_since_g == 0
    assert balance(session, black_b) == (114, 0, 114)


@pytest.mark.parametrize(
    ("second_key", "code"),
    [("same-key", "idempotency_key_reused"), ("other-key", "already_settled")],
)
def test_a5_a7_another_amount_is_refused_without_a_correction(
    session: Session, black_b: UUID, second_key: str, code: str
) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)], key="same-key")

    with pytest.raises(ConflictError) as refused:
        settle(session, attempt_id, [used(black_b, 45)], key=second_key)

    assert refused.value.code == code
    assert balance(session, black_b) == (114, 0, 114)


def test_a8_a_correction_replaces_the_amount_and_keeps_the_old_one(
    session: Session, black_b: UUID
) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)])
    corrected = settle(session, attempt_id, [used(black_b, 50)], corrects=1)
    report = spools.attempt_usage(session, attempt_id)

    assert corrected.number == 2
    assert balance(session, black_b) == (108, 0, 108)
    assert [(line.grams, line.settlement_number) for line in report.lines] == [(Decimal(50), 2)]
    assert [(line.grams, line.superseded_by) for line in report.history] == [(Decimal(44), 2)]


def test_a_correction_of_an_outdated_settlement_is_refused(session: Session, black_b: UUID) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)])
    settle(session, attempt_id, [used(black_b, 50)], corrects=1)

    with pytest.raises(ConflictError) as refused:
        settle(session, attempt_id, [used(black_b, 60)], corrects=1)

    assert refused.value.code == "settlement_outdated"
    assert balance(session, black_b) == (108, 0, 108)


def test_a9_t8_usage_from_before_the_weigh_in_is_not_deducted_again(
    session: Session, black_b: UUID, failed_run: UUID
) -> None:
    attempt_id = uuid4()
    weigh(session, black_b, 315, AFTER_PRINT)

    # The scale has seen the usage, so the waiting reservation no longer lowers what is free.
    assert balance(session, black_b) == (114, 0, 114)
    assert states(session, failed_run) == [ReservationState.AWAITING_SETTLEMENT]

    settled = settle(session, attempt_id, [used(black_b, 44)], run_id=failed_run)

    assert settled.lines[0].effect is LineEffect.ALREADY_WEIGHED
    assert balance(session, black_b) == (114, 0, 114)

    settle(session, attempt_id, [used(black_b, 50)], corrects=1)

    assert balance(session, black_b) == (114, 0, 114)


def test_a_correction_after_a_later_weigh_in_leaves_the_measured_amount(
    session: Session, black_b: UUID
) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)])
    weigh(session, black_b, 312, AFTER_PRINT)
    settle(session, attempt_id, [used(black_b, 50)], corrects=1)

    assert balance(session, black_b) == (111, 0, 111)


def test_a10_equal_amounts_of_two_prints_both_count(session: Session, black_b: UUID) -> None:
    settle(session, uuid4(), [used(black_b, 44)])
    settle(session, uuid4(), [used(black_b, 44)])

    assert balance(session, black_b) == (70, 0, 70)


def test_a11_a12_a_weigh_in_during_the_print_asks_how_much_came_later(
    session: Session, black_b: UUID
) -> None:
    run_id = uuid4()
    attempt_id = uuid4()
    reserve(session, hold(black_b, run_id))
    weigh(session, black_b, 339, DURING_PRINT)
    spools.await_settlement(session, run_id, PRINT_TIMES)

    assert stock_of(session, black_b).net_g == 138

    with pytest.raises(ConflictError) as refused:
        settle(session, attempt_id, [used(black_b, "135.23")], run_id=run_id)

    assert refused.value.code == "weigh_in_during_print"
    assert stock_of(session, black_b).net_g == 138
    assert states(session, run_id) == [ReservationState.AWAITING_SETTLEMENT]

    split = used(black_b, "135.23", after_weigh_in_g="115.23")
    settle(session, attempt_id, [split], run_id=run_id)

    assert balance(session, black_b) == (Decimal("22.77"), 0, Decimal("22.77"))


def test_a_weigh_in_during_a_telemetry_gap_also_asks(session: Session, black_b: UUID) -> None:
    gap = AttemptTimes(started_at=STARTED_AT, ended_after=DURING_PRINT, ended_by=AFTER_PRINT)
    weigh(session, black_b, 315, ENDED_AT)

    with pytest.raises(ConflictError) as refused:
        settle(session, uuid4(), [used(black_b, 44)], times=gap)

    assert refused.value.code == "weigh_in_during_print"


def test_a13_the_safety_margin_is_not_consumed(
    session: Session, black_b: UUID, failed_run: UUID
) -> None:
    estimate = used(black_b, "135.23", provenance=Provenance.SLICER)
    settle(session, uuid4(), [estimate], run_id=failed_run)
    stock = stock_of(session, black_b)

    assert balance(session, black_b) == (Decimal("22.77"), 0, Decimal("22.77"))
    assert stock.estimated_since_g == Decimal("135.23")


def test_a14_two_spools_are_settled_together_or_not_at_all(session: Session) -> None:
    black_a = add_spool(session, "Black A", 192)
    white = add_spool(session, "White", 584, colour="White")
    settle(session, uuid4(), [used(black_a, 15, 1), used(white, 5, 2)])

    assert balance(session, black_a)[0] == 177
    assert balance(session, white)[0] == 579

    # White was weighed during the next print, so its line fails after the line of Black A.
    later = AttemptTimes(
        started_at=AFTER_PRINT,
        ended_after=AFTER_PRINT + timedelta(hours=2),
        ended_by=AFTER_PRINT + timedelta(hours=2),
    )
    weigh(session, white, 780, AFTER_PRINT + timedelta(hours=1))

    with pytest.raises(ConflictError):
        settle(session, uuid4(), [used(black_a, 15, 1), used(white, 5, 2)], times=later)

    assert balance(session, black_a)[0] == 177
    assert balance(session, white)[0] == 579
    assert count_events(session, "ledger.consumed") == 1


def test_a15_an_unknown_amount_keeps_its_reservation(session: Session) -> None:
    black_a = add_spool(session, "Black A", 192)
    white = add_spool(session, "White", 584, colour="White")
    run_id = uuid4()
    attempt_id = uuid4()
    reserve(session, hold(black_a, run_id, 20, 15, 1), hold(white, run_id, 9, 5, 2))
    spools.await_settlement(session, run_id, PRINT_TIMES)

    result = settle(
        session, attempt_id, [used(black_a, 15, 1), used(white, None, 2)], run_id=run_id
    )

    assert not result.complete
    assert result.lines[1].effect is LineEffect.UNKNOWN_GRAMS
    assert result.lines[1].grams is None
    assert balance(session, black_a) == (177, 0, 177)
    assert balance(session, white) == (584, 9, 575)

    completed = [used(black_a, 15, 1), used(white, 5, 2)]
    result = settle(session, attempt_id, completed, corrects=1)

    assert result.complete
    assert balance(session, black_a) == (177, 0, 177)
    assert balance(session, white) == (579, 0, 579)


def test_an_unknown_spool_keeps_the_reservation_until_it_is_named(
    session: Session, black_b: UUID, failed_run: UUID
) -> None:
    attempt_id = uuid4()
    result = settle(session, attempt_id, [used(None, 44)], run_id=failed_run)

    assert not result.complete
    assert result.lines[0].effect is LineEffect.HISTORY_ONLY
    assert balance(session, black_b) == (158, 150, 8)

    settle(session, attempt_id, [used(black_b, 44)], corrects=1)

    assert balance(session, black_b) == (114, 0, 114)


def test_a16_the_book_balance_may_go_below_zero_but_is_never_free(session: Session) -> None:
    spool_id = add_spool(session, "Almost empty", 8)
    attempt_id = uuid4()
    settle(session, attempt_id, [used(spool_id, 10)])

    assert balance(session, spool_id) == (-2, 0, 0)

    settle(session, attempt_id, [used(spool_id, 6)], corrects=1)

    assert balance(session, spool_id) == (2, 0, 2)


def test_a17_a_tare_correction_restates_the_balance(session: Session, black_b: UUID) -> None:
    settle(session, uuid4(), [used(black_b, 44)])
    preview = spools.preview_tare_correction(session, black_b, Decimal(211))

    assert (preview.previous_net_g, preview.net_g) == (Decimal(114), Decimal(104))
    assert [(item.previous_net_g, item.net_g) for item in preview.readings] == [
        (Decimal(158), Decimal(148))
    ]
    assert balance(session, black_b)[0] == 114

    spools.correct_tare(session, OWNER, black_b, Decimal(211))
    spools.correct_tare(session, OWNER, black_b, Decimal(211))

    assert balance(session, black_b) == (104, 0, 104)
    assert count_events(session, "spool.tare_corrected") == 1


def test_a51_one_spool_on_two_channels_counts_both(session: Session, black_b: UUID) -> None:
    settle(session, uuid4(), [used(black_b, 15, 1), used(black_b, 5, 2)])

    assert balance(session, black_b)[0] == 138


def test_a51_the_same_spool_twice_without_a_channel_is_refused(
    session: Session, black_b: UUID
) -> None:
    with pytest.raises(InvalidInputError) as refused:
        settle(session, uuid4(), [used(black_b, 15, None), used(black_b, 5, None)])

    assert refused.value.code == "duplicate_line"
    assert balance(session, black_b)[0] == 158


def test_the_database_itself_allows_one_active_line_per_spool_and_channel(
    session: Session, black_b: UUID
) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 15, None)])
    second = SettlementRow(attempt_id=attempt_id, number=99)
    session.add(second)
    session.flush()
    session.add(
        SettlementLine(
            attempt_id=attempt_id,
            settlement_id=second.id,
            spool_id=black_b,
            channel=None,
            grams=Decimal(5),
            provenance=Provenance.MANUAL,
        )
    )

    with pytest.raises(IntegrityError, match="uq_spools_settlement_lines_active"):
        session.flush()


def test_a_correction_can_move_the_usage_to_another_spool(
    session: Session, black_b: UUID, failed_run: UUID
) -> None:
    black_c = add_spool(session, "Black C", 176)
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)], run_id=failed_run)
    settle(session, attempt_id, [used(black_c, 44)], corrects=1)

    assert balance(session, black_b) == (158, 0, 158)
    assert balance(session, black_c) == (132, 0, 132)


def test_a_simulated_print_changes_no_spool_and_no_reservation(
    session: Session, black_b: UUID, failed_run: UUID
) -> None:
    result = settle(session, uuid4(), [used(black_b, 44)], run_id=failed_run, simulated=True)

    assert result.lines[0].effect is LineEffect.HISTORY_ONLY
    assert balance(session, black_b) == (158, 150, 8)


def test_a_print_without_a_known_end_counts_as_ended_by_now(session: Session) -> None:
    spool_id = add_spool(session)
    unknown_end = AttemptTimes(started_at=STARTED_AT, ended_after=None, ended_by=None)
    settle(session, uuid4(), [used(spool_id, 44)], times=unknown_end)

    assert balance(session, spool_id)[0] == 114


def test_a47_cost_follows_the_price_and_names_what_is_missing(session: Session) -> None:
    priced = add_spool(session, price="20.00", bought_net_g="1000")
    unpriced = add_spool(session, "White", 584, colour="White")
    complete, unknown, partial = uuid4(), uuid4(), uuid4()
    settle(session, complete, [used(priced, 44)])
    settle(session, unknown, [used(unpriced, 44)])
    settle(session, partial, [used(priced, 44, 1), used(unpriced, None, 2)])
    costs = spools.attempt_costs(session, [complete, unknown, partial, uuid4()])

    assert set(costs) == {complete, unknown, partial}
    assert (costs[complete].known_cost, costs[complete].complete) == (Decimal("0.88"), True)
    assert (costs[unknown].known_cost, costs[unknown].complete) == (None, False)
    assert (costs[partial].known_cost, costs[partial].complete) == (Decimal("0.88"), False)

    details = spools.get_spool(session, priced)
    corrected = replace(details.description, price=Decimal("25.00"))
    spools.update_spool(session, OWNER, priced, corrected, version_read=details.version)

    assert spools.attempt_costs(session, [complete])[complete].known_cost == Decimal("1.10")


def test_a_print_from_before_the_first_weigh_in_is_history_only(
    session: Session, black_b: UUID
) -> None:
    long_ago = WEIGHED_AT - timedelta(days=30)
    result = settle(
        session,
        uuid4(),
        [used(black_b, "12.7")],
        times=AttemptTimes(long_ago, long_ago, long_ago),
    )

    assert result.lines[0].effect is LineEffect.ALREADY_WEIGHED
    assert balance(session, black_b)[0] == 158
