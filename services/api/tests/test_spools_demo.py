"""Demo prints use sample spools and own prints own spools, on every route (D0, D6 C8 to C11)."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.contracts import (
    AmountState,
    AttemptTimes,
    LineEffect,
    ReservationState,
    Settlement,
    SlotChange,
    SlotKind,
)
from filamentry.spools.print_contracts import UsageMove, VoidReason
from tests.test_spools_shelf_support import (
    PRINTER,
    WEIGHED_DURING,
    at,
    confirm,
    free,
    from_slot,
    load,
    over,
    planned,
    running,
    shown,
    tell,
)
from tests.test_spools_support import (
    WEIGHED_AT,
    add_spool,
    balance,
    reserve,
    settle,
    states,
    stock_of,
    used,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def sample(session: Session) -> UUID:
    return add_spool(session, "Black A", 192, sample_code="B-04")


@pytest.fixture
def own(session: Session) -> UUID:
    return add_spool(session, "My black", 300)


def test_a_demo_print_does_everything_on_a_sample_spool(
    session: Session, sample: UUID, own: UUID
) -> None:
    """D6: the label confirmed with 9 g gives 183 g, and taking it back 192 g."""
    load(session, sample, 1, at("08:05"))
    label = replace(running(from_slot(1)), simulated=True)
    print_id = tell(session, label)

    assert shown(session, sample)[-1] == 0

    done = over(label)
    tell(session, done)
    result = confirm(session, done, used(sample, 9, 1))

    assert result.lines[0].effect is LineEffect.DEDUCTED
    assert balance(session, sample) == (183, 0, 183)

    spools.void_usage(session, print_id, "undo-key", because=VoidReason.UNDONE)

    assert free(session, sample).net_g == 192
    assert balance(session, own) == (300, 0, 300)


def _confirms(session: Session, spool_id: UUID, simulated: bool) -> None:
    settle(session, uuid4(), [used(spool_id, 9)], simulated=simulated)


def _confirms_without_grams(session: Session, spool_id: UUID, simulated: bool) -> None:
    settle(session, uuid4(), [used(spool_id, None)], simulated=simulated)


def _corrects(session: Session, spool_id: UUID, simulated: bool) -> None:
    attempt_id = uuid4()
    settle(session, attempt_id, [used(None, 9)], simulated=simulated)
    settle(session, attempt_id, [used(spool_id, 9)], simulated=simulated, corrects=1)


def _asks_first(session: Session, spool_id: UUID, simulated: bool) -> None:
    times = AttemptTimes(at("10:00"), at("11:00"), at("11:00"))
    settlement = Settlement(
        uuid4(), None, times, (used(spool_id, 9),), "preview", simulated=simulated
    )
    spools.free_filament(session, if_settled=[settlement])


def _moves(session: Session, spool_id: UUID, simulated: bool) -> None:
    attempt_id = uuid4()
    right = add_spool(session, "Right one", 100, sample_code="B-09" if simulated else None)
    settle(session, attempt_id, [used(right, 9)], simulated=simulated)
    spools.move_usage(session, OWNER, [UsageMove(attempt_id, 1, right, spool_id)], "move-key")


def _reserves(session: Session, spool_id: UUID, simulated: bool) -> None:
    reserve(session, replace(planned(spool_id, "Plate", "5", "1"), simulated=simulated))


def _loads(session: Session, spool_id: UUID, simulated: bool) -> None:
    change = SlotChange(PRINTER, SlotKind.FEEDER, 1, spool_id, simulated=simulated)
    spools.assign_slot(session, OWNER, change)


def _chooses(session: Session, spool_id: UUID, simulated: bool) -> None:
    label = running(from_slot(1))
    tell(session, replace(label, simulated=simulated))
    chosen = replace(from_slot(1), chosen_spool_id=spool_id)
    tell(session, replace(label, simulated=simulated, uses=(chosen,)))


@pytest.mark.parametrize("simulated", [True, False])
@pytest.mark.parametrize(
    "act",
    [
        _confirms,
        _confirms_without_grams,
        _corrects,
        _asks_first,
        _moves,
        _reserves,
        _loads,
        _chooses,
    ],
)
def test_the_other_kind_of_spool_is_refused_on_every_route(
    session: Session,
    sample: UUID,
    own: UUID,
    act: Callable[[Session, UUID, bool], None],
    simulated: bool,
) -> None:
    wrong = own if simulated else sample
    before = spools.free_filament(session, [wrong])

    with pytest.raises(ConflictError) as refused:
        act(session, wrong, simulated)

    assert refused.value.code == ("demo_print_own_spool" if simulated else "own_print_demo_spool")
    assert spools.free_filament(session, [wrong]) == before


def test_a_print_with_an_unknown_spool_holds_only_its_own_kind(
    session: Session, sample: UUID, own: UUID
) -> None:
    tell(session, replace(running(from_slot(4)), simulated=True))

    assert shown(session, sample)[-1] == 0
    assert shown(session, own)[-1] == 300


def test_an_own_spool_in_a_slot_of_the_demo_is_never_the_one(
    session: Session, sample: UUID, own: UUID
) -> None:
    """A caller that doesn't say whose printer it is can't make the two meet either."""
    load(session, own, 1, at("08:05"))
    tell(session, replace(running(from_slot(1)), simulated=True))

    assert shown(session, own)[-1] == 300
    assert shown(session, sample)[-1] == 0


def test_a_print_keeps_its_kind(session: Session, own: UUID) -> None:
    label = running(from_slot(1))
    tell(session, label)

    with pytest.raises(ConflictError) as told:
        tell(session, replace(label, simulated=True))
    with pytest.raises(ConflictError) as confirmed:
        settle(session, label.attempt_id, [used(own, 9)], simulated=True)

    assert told.value.code == confirmed.value.code == "simulation_mismatch"


def test_a_chosen_spool_must_exist(session: Session) -> None:
    chosen = replace(from_slot(1), chosen_spool_id=uuid4())

    with pytest.raises(NotFoundError) as refused:
        tell(session, running(chosen))

    assert refused.value.code == "spool_not_found"


@pytest.mark.parametrize("simulated", [True, False])
@pytest.mark.parametrize("is_reported", [True, False])
def test_a_plate_linked_too_early_is_never_closed_by_the_other_kind(
    session: Session, sample: UUID, own: UUID, simulated: bool, is_reported: bool
) -> None:
    """The link came before anybody knew that it is, or isn't, a demo print."""
    right, wrong = (sample, own) if simulated else (own, sample)
    run_id = uuid4()
    reserve(session, replace(planned(wrong, "Plate", "100", "90", run_id), simulated=not simulated))
    label = replace(running(from_slot(1)), simulated=simulated)
    spools.link_run(session, label.attempt_id, run_id)

    with pytest.raises(ConflictError) as refused:
        if is_reported:
            tell(session, label)
        else:
            settle(session, label.attempt_id, [used(right, 9)], simulated=simulated)

    assert refused.value.code == "other_kind_of_plate"
    assert states(session, run_id) == [ReservationState.HELD]
    assert free(session, wrong).reserved_g == 100


# --- The clock of the recording -------------------------------------------------------------------


def test_a_weighing_of_a_sample_goes_by_the_clock_of_the_recording(
    session: Session, sample: UUID, own: UUID
) -> None:
    """It is saved months later, and still counts as during the print (D9, "The order")."""
    load(session, sample, 1, at("08:05"))
    label = replace(running(from_slot(1)), simulated=True)
    tell(session, label)
    result = spools.record_reading(
        session, OWNER, sample, NewReading(gross_g=Decimal(389), place_at=WEIGHED_DURING)
    )

    assert result.net_g == 188
    assert free(session, sample).is_upper_bound

    done = over(label)
    tell(session, done)
    confirm(session, done, used(sample, 9, 1, after_weigh_in_g=5))

    assert free(session, sample).net_g == 183

    with pytest.raises(InvalidInputError):
        spools.record_reading(
            session, OWNER, own, NewReading(gross_g=Decimal(389), place_at=WEIGHED_DURING)
        )


def test_the_age_of_a_sample_weighing_follows_the_recording(session: Session, sample: UUID) -> None:
    def state(days: int | None) -> AmountState:
        now = None if days is None else WEIGHED_AT + timedelta(days=days)
        [stock] = spools.list_stock(session, [sample], demo_now=now)

        return stock.amount_state

    assert state(2) is AmountState.MEASURED
    assert state(31) is AmountState.OLD_READING
    # With another source there is no age.
    assert state(None) is AmountState.MEASURED

    # What the owner weighs has the real time.
    spools.record_reading(
        session, OWNER, sample, NewReading(gross_g=Decimal(389), place_at=WEIGHED_DURING)
    )

    assert state(300) is AmountState.MEASURED
    assert stock_of(session, sample).measured_at is not None
