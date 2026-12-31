"""Matching a planned run to an attempt, and undoing a wrong match."""

from dataclasses import replace
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationState
from filamentry.spools.print_contracts import ReturnReservation
from tests.test_spools_support import (
    DURING_PRINT,
    PRINT_TIMES,
    add_spool,
    balance,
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


def test_undoing_a_link_never_refuses_and_says_how_much_is_short(
    session: Session, black_b: UUID, planned_run: UUID
) -> None:
    """D6, routes 23 and 35: the reservation is back in the same step, also when it falls short."""
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)], run_id=planned_run)
    reserve(session, hold(black_b, uuid4(), 100, 90))
    unlinked = spools.unlink_run(session, attempt_id, planned_run)

    assert unlinked.restored
    assert unlinked.short_g == {black_b: 86}
    assert states(session, planned_run) == [ReservationState.HELD]
    assert balance(session, black_b) == (114, 200, 0)


def test_unlinking_a_confirmed_print_reserves_again_only_when_it_fits(session: Session) -> None:
    """D6, route 32: 14.46 g is free and the plate needs 27 g, so nothing is reserved."""
    black_a = add_spool(session, "Black A", 183)
    plate_01, rear_sleeve, attempt_id = uuid4(), uuid4(), uuid4()
    reserve(session, hold(black_a, plate_01, 27, "21.54"), hold(black_a, rear_sleeve, 147, 133))
    settle(session, attempt_id, [used(black_a, "21.54")], run_id=plate_01)

    refused = spools.unlink_run(session, attempt_id, plate_01, ReturnReservation.IF_IT_FITS)

    assert not refused.restored
    assert refused.short_g == {black_a: Decimal("12.54")}
    assert balance(session, black_a) == (Decimal("161.46"), 147, Decimal("14.46"))

    # The plate is open: a new plan can reserve for it.
    reserve(session, hold(black_a, plate_01, 14, 10))

    assert states(session, plate_01) == [ReservationState.RELEASED, ReservationState.HELD]


def test_a_plate_that_still_fits_is_reserved_again(session: Session, black_b: UUID) -> None:
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black_b, run_id, 27, "21.54"))
    settle(session, attempt_id, [used(black_b, "21.54")], run_id=run_id)
    unlinked = spools.unlink_run(session, attempt_id, run_id, ReturnReservation.IF_IT_FITS)

    assert (unlinked.restored, unlinked.short_g) == (True, {})
    assert balance(session, black_b) == (Decimal("136.46"), 27, Decimal("109.46"))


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


def test_a_used_up_spool_gets_no_reservation_back(
    session: Session, black_b: UUID, planned_run: UUID
) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_b, 44)], run_id=planned_run)
    spools.retire_spool(session, OWNER, black_b)

    assert not spools.unlink_run(session, attempt_id, planned_run).restored
    assert balance(session, black_b)[1] == 0


@pytest.mark.parametrize("is_demo_print", [True, False])
def test_a_print_only_fills_a_plate_of_its_own_kind(session: Session, is_demo_print: bool) -> None:
    """D0, "Spools don't mix": the other kind of plate stays as it was, with its reservation."""
    plate_spool = add_spool(session, sample_code=None if is_demo_print else "B-04")
    used_spool = add_spool(session, "Black C", 176, sample_code="B-06" if is_demo_print else None)
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, replace(hold(plate_spool, run_id), simulated=not is_demo_print))
    settle(session, attempt_id, [used(used_spool, 9)], simulated=is_demo_print)

    with pytest.raises(ConflictError) as refused:
        spools.link_run(session, attempt_id, run_id)

    assert refused.value.code == "other_kind_of_plate"
    assert states(session, run_id) == [ReservationState.HELD]
