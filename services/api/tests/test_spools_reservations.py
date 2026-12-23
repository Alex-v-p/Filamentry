"""Promising filament to planned runs, and matching runs to attempts afterwards."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError
from filamentry.spools import service as spools
from filamentry.spools.contracts import AttemptTimes, ReservationState
from tests.test_spools_support import (
    AFTER_PRINT,
    DURING_PRINT,
    ENDED_AT,
    PRINT_TIMES,
    STARTED_AT,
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


def _run_at_once(*operations: Callable[[], object]) -> list[Exception | None]:
    """Starts all operations at the same moment and returns the error of each."""
    barrier = Barrier(len(operations))

    def attempt(operation: Callable[[], object]) -> Exception | None:
        barrier.wait(timeout=10)

        try:
            operation()
        except Exception as error:
            return error

        return None

    with ThreadPoolExecutor(len(operations)) as pool:
        return list(pool.map(attempt, operations))


# --- Reserving ----------------------------------------------------------------------------------


def test_reserving_more_than_is_free_changes_nothing_and_names_the_shortfall(
    session: Session,
) -> None:
    black_b = add_spool(session)
    white = add_spool(session, "White", 584, colour="White")
    run_id = uuid4()

    with pytest.raises(ConflictError) as refused:
        reserve(session, hold(white, run_id, 9, 5, 2), hold(black_b, run_id, 194, 176))

    assert refused.value.code == "not_enough_filament"
    assert refused.value.context["shortfalls"] == [
        {"spool_id": str(black_b), "label": "Black B", "short_g": "36"}
    ]
    assert balance(session, white) == (584, 0, 584)
    assert states(session, run_id) == []


def test_a_plan_can_swap_reservations_in_one_step(session: Session) -> None:
    black_b = add_spool(session)
    old_run, new_run = uuid4(), uuid4()
    reserve(session, hold(black_b, old_run))
    spools.replace_reservations(
        session, OWNER, release_runs=[old_run], reserve=[hold(black_b, new_run, 158, 140)]
    )

    assert balance(session, black_b) == (158, 158, 0)
    assert states(session, old_run) == [ReservationState.RELEASED]


def test_accepting_the_same_plan_again_changes_nothing(session: Session) -> None:
    black_b = add_spool(session)
    line = hold(black_b, uuid4())
    reserve(session, line)
    revision = stock_of(session, black_b).stock_revision
    reserve(session, line)

    assert balance(session, black_b) == (158, 150, 8)
    assert stock_of(session, black_b).stock_revision == revision
    assert count_events(session, "reservation.created") == 1


def test_a_spool_of_unknown_amount_cannot_be_reserved(session: Session) -> None:
    unknown = add_spool(session, "Mystery", None)

    with pytest.raises(ConflictError) as refused:
        reserve(session, hold(unknown, uuid4(), 1, 1))

    assert refused.value.code == "amount_unknown"


def test_a18_a_preview_from_before_a_weigh_in_cannot_be_accepted(session: Session) -> None:
    white = add_spool(session, "White", 584, colour="White")
    run_id = uuid4()
    previewed = {white: stock_of(session, white).stock_revision}
    weigh(session, white, 751, AFTER_PRINT)

    with pytest.raises(ConflictError) as refused:
        spools.replace_reservations(
            session,
            OWNER,
            release_runs=[],
            reserve=[hold(white, run_id, 500, 460)],
            expected_revisions=previewed,
        )

    assert refused.value.code == "stock_changed"
    assert balance(session, white) == (550, 0, 550)
    assert states(session, run_id) == []


@pytest.mark.parametrize("settled", [False, True])
def test_a_run_that_ended_cannot_be_released_by_a_new_plan(session: Session, settled: bool) -> None:
    black_b = add_spool(session)
    run_id = uuid4()
    reserve(session, hold(black_b, run_id))
    spools.await_settlement(session, run_id, PRINT_TIMES)

    if settled:
        settle(session, uuid4(), [used(black_b, 44)], run_id=run_id)

    before = balance(session, black_b)

    with pytest.raises(ConflictError):
        spools.replace_reservations(session, OWNER, release_runs=[run_id], reserve=[])

    assert balance(session, black_b) == before


def test_reservations_are_listed_per_run_with_the_estimate_without_margin(
    session: Session,
) -> None:
    black_b = add_spool(session)
    run_id, unplanned = uuid4(), uuid4()
    line = hold(black_b, run_id)
    reserve(session, line)
    found = spools.reservations_for_runs(session, [run_id, unplanned])

    assert [item.line for item in found[run_id]] == [line]
    assert found[unplanned] == []


# --- Attempt times ------------------------------------------------------------------------------


def test_a_hold_only_stops_counting_when_the_print_certainly_ended_before_the_weigh_in(
    session: Session,
) -> None:
    black_b = add_spool(session)
    run_id = uuid4()
    reserve(session, hold(black_b, run_id, 100, 90))
    weigh(session, black_b, 315, ENDED_AT)

    # After a telemetry gap the print may have gone on after the weighing.
    spools.await_settlement(session, run_id, AttemptTimes(STARTED_AT, DURING_PRINT, AFTER_PRINT))

    assert balance(session, black_b) == (114, 100, 14)

    spools.await_settlement(session, run_id, AttemptTimes(STARTED_AT, DURING_PRINT, DURING_PRINT))

    assert balance(session, black_b) == (114, 0, 114)
    assert states(session, run_id) == [ReservationState.AWAITING_SETTLEMENT]


# --- Linking ------------------------------------------------------------------------------------


@pytest.fixture
def black_b(session: Session) -> UUID:
    return add_spool(session)


@pytest.fixture
def planned_run(session: Session, black_b: UUID) -> UUID:
    run_id = uuid4()
    reserve(session, hold(black_b, run_id, 100, 90))

    return run_id


def test_linking_a_settled_attempt_closes_the_reservation_once(
    session: Session, black_b: UUID, planned_run: UUID
) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)])

    assert balance(session, black_b) == (114, 100, 14)

    spools.link_run(session, attempt_id, planned_run)
    spools.link_run(session, attempt_id, planned_run)

    assert balance(session, black_b) == (114, 0, 114)
    assert states(session, planned_run) == [ReservationState.CONSUMED]
    assert count_events(session, "reservation.closed") == 1


def test_undoing_a_link_restores_the_reservation_and_keeps_the_usage(
    session: Session, black_b: UUID, planned_run: UUID
) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)], run_id=planned_run)
    spools.unlink_run(session, attempt_id, planned_run)
    spools.unlink_run(session, attempt_id, planned_run)

    assert balance(session, black_b) == (114, 100, 14)
    assert states(session, planned_run) == [ReservationState.HELD]
    assert spools.attempt_usage(session, attempt_id).planned_run_id is None
    assert count_events(session, "reservation.restored") == 1


def test_a_link_cannot_be_undone_when_the_filament_is_promised_elsewhere(
    session: Session, black_b: UUID, planned_run: UUID
) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)], run_id=planned_run)
    reserve(session, hold(black_b, uuid4(), 100, 90))

    with pytest.raises(ConflictError) as refused:
        spools.unlink_run(session, attempt_id, planned_run)

    assert refused.value.code == "not_enough_filament"
    assert states(session, planned_run) == [ReservationState.CONSUMED]
    assert spools.attempt_usage(session, attempt_id).planned_run_id == planned_run


@pytest.mark.parametrize("told_by_link_run", [False, True])
def test_undoing_a_link_before_settling_makes_the_run_plannable_again(
    session: Session, black_b: UUID, planned_run: UUID, told_by_link_run: bool
) -> None:
    attempt_id = uuid4()

    if told_by_link_run:
        spools.link_run(session, attempt_id, planned_run)

    spools.await_settlement(session, planned_run, PRINT_TIMES)

    # Too little is left for the reservation, which must not keep a wrong match in place.
    weigh(session, black_b, 291, DURING_PRINT)
    spools.unlink_run(session, attempt_id, planned_run)

    assert states(session, planned_run) == [ReservationState.HELD]
    assert balance(session, black_b) == (90, 100, 0)

    spools.replace_reservations(session, OWNER, release_runs=[planned_run], reserve=[])

    assert balance(session, black_b) == (90, 0, 90)


def test_undoing_a_link_leaves_the_run_of_another_attempt_alone(
    session: Session, planned_run: UUID
) -> None:
    wrong, right = uuid4(), uuid4()
    spools.link_run(session, wrong, planned_run)
    spools.unlink_run(session, wrong, planned_run)
    spools.link_run(session, right, planned_run)
    spools.await_settlement(session, planned_run, PRINT_TIMES)
    spools.unlink_run(session, wrong, planned_run)

    assert states(session, planned_run) == [ReservationState.AWAITING_SETTLEMENT]


def test_one_run_belongs_to_one_attempt(session: Session, planned_run: UUID) -> None:
    attempt_id = uuid4()
    spools.link_run(session, attempt_id, planned_run)

    with pytest.raises(ConflictError) as second_attempt:
        spools.link_run(session, uuid4(), planned_run)
    with pytest.raises(ConflictError) as second_run:
        spools.link_run(session, attempt_id, uuid4())

    assert second_attempt.value.code == "run_already_linked"
    assert second_run.value.code == "attempt_already_linked"


def test_a_link_cannot_be_undone_onto_a_retired_spool(
    session: Session, black_b: UUID, planned_run: UUID
) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)], run_id=planned_run)
    spools.retire_spool(session, OWNER, black_b)

    with pytest.raises(ConflictError) as refused:
        spools.unlink_run(session, attempt_id, planned_run)

    assert refused.value.code == "spool_retired"


# --- At the same moment -------------------------------------------------------------------------


def test_two_plans_at_once_cannot_reserve_the_same_filament(
    session_factory: sessionmaker[Session],
) -> None:
    with unit_of_work(session_factory) as session:
        black_b = add_spool(session)

    def accept() -> None:
        with unit_of_work(session_factory) as session:
            reserve(session, hold(black_b, uuid4()))

    errors = _run_at_once(accept, accept, accept)

    assert sum(error is None for error in errors) == 1
    assert all(
        isinstance(error, ConflictError) and error.code == "not_enough_filament"
        for error in errors
        if error is not None
    )

    with session_factory() as session:
        assert balance(session, black_b) == (158, 150, 8)


def test_prints_settled_at_once_on_shared_spools_lose_no_update(
    session_factory: sessionmaker[Session],
) -> None:
    with unit_of_work(session_factory) as session:
        black = add_spool(session, "Black A", 192)
        white = add_spool(session, "White", 584, colour="White")

    def confirm(first: UUID, second: UUID) -> Callable[[], None]:
        def run() -> None:
            with unit_of_work(session_factory) as session:
                settle(session, uuid4(), [used(first, 10, 1), used(second, 10, 2)])

        return run

    # Opposite orders would deadlock without a fixed lock order.
    errors = _run_at_once(*[confirm(black, white), confirm(white, black)] * 3)

    assert errors == [None] * 6

    with session_factory() as session:
        assert balance(session, black)[0] == 132
        assert balance(session, white)[0] == 524


def test_one_settlement_delivered_twice_at_once_counts_once(
    session_factory: sessionmaker[Session],
) -> None:
    attempt_id = uuid4()

    with unit_of_work(session_factory) as session:
        black_b = add_spool(session)

    def confirm(key: str) -> Callable[[], None]:
        def run() -> None:
            with unit_of_work(session_factory) as session:
                settle(session, attempt_id, [used(black_b, 44)], key=key)

        return run

    errors = _run_at_once(confirm("first-key"), confirm("first-key"), confirm("other-key"))

    assert errors == [None] * 3

    with session_factory() as session:
        assert balance(session, black_b) == (Decimal(114), 0, 114)
        assert count_events(session, "ledger.consumed") == 1
