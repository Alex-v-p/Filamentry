"""Matching a planned run to an attempt, and undoing a wrong match."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationState
from tests.test_spools_support import (
    AFTER_PRINT,
    DURING_PRINT,
    PRINT_TIMES,
    add_spool,
    balance,
    count_events,
    hold,
    reserve,
    settle,
    states,
    used,
    weigh,
)

pytestmark = pytest.mark.postgres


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


@pytest.mark.parametrize("linked_when_settling", [False, True])
@pytest.mark.parametrize("other_reserved_g", [None, 8])
def test_a_link_can_be_undone_when_only_the_usage_makes_the_reservation_too_big(
    session: Session, black_b: UUID, linked_when_settling: bool, other_reserved_g: int | None
) -> None:
    """158 g with 150 g reserved and 44 g used. An older reservation was not promised since."""
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black_b, run_id))

    if other_reserved_g is not None:
        reserve(session, hold(black_b, uuid4(), other_reserved_g, other_reserved_g))

    if linked_when_settling:
        settle(session, attempt_id, [used(black_b, 44)], run_id=run_id)
    else:
        settle(session, attempt_id, [used(black_b, 44)])
        spools.link_run(session, attempt_id, run_id)

    spools.unlink_run(session, attempt_id, run_id)
    reserved_g = 150 + (other_reserved_g or 0)

    assert states(session, run_id) == [ReservationState.HELD]
    assert balance(session, black_b) == (114, reserved_g, 0)
    assert spools.get_spool(session, black_b).over_reserved_g == reserved_g - 114


def test_a_link_cannot_be_undone_when_weighed_filament_was_promised_before_settling(
    session: Session, black_b: UUID
) -> None:
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black_b, run_id))
    spools.link_run(session, attempt_id, run_id)
    spools.await_settlement(session, run_id, PRINT_TIMES)

    # The weigh-in contains the print, so its waiting reservation frees the rest of the spool.
    weigh(session, black_b, 315, AFTER_PRINT)
    reserve(session, hold(black_b, uuid4(), 100, 90))
    settle(session, attempt_id, [used(black_b, 44)], run_id=run_id)

    with pytest.raises(ConflictError) as refused:
        spools.unlink_run(session, attempt_id, run_id)

    assert refused.value.code == "not_enough_filament"
    assert states(session, run_id) == [ReservationState.CONSUMED]


def test_undoing_a_link_before_settling_makes_the_run_plannable_again(
    session: Session, black_b: UUID, planned_run: UUID
) -> None:
    attempt_id = uuid4()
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


def test_undoing_a_link_that_does_not_exist_changes_nothing(
    session: Session, planned_run: UUID
) -> None:
    """A late repeat for an earlier attempt arrives before the right attempt is linked."""
    wrong = uuid4()
    spools.link_run(session, wrong, planned_run)
    spools.unlink_run(session, wrong, planned_run)
    spools.await_settlement(session, planned_run, PRINT_TIMES)

    spools.unlink_run(session, wrong, planned_run)
    spools.unlink_run(session, uuid4(), planned_run)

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
