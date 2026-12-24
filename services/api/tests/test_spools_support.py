"""Synthetic spools and short helpers for the spools tests. Holds no tests itself.

The numbers are those of the handover's enclosure: Black B weighs 359 g with its 201 g empty
spool, so 158 g is left, and plate 06 reserves 150 g for an estimate of 135.23 g.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.core.signals import Provenance
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, NewSpool, SpoolDescription
from filamentry.spools.contracts import (
    AttemptTimes,
    DemoSpool,
    ReservationLine,
    ReservationState,
    Settlement,
    SettlementResult,
    SpoolStock,
    UsageLine,
)

WEIGHED_AT = datetime(2026, 1, 15, 8, tzinfo=UTC)
STARTED_AT = WEIGHED_AT + timedelta(hours=2)
ENDED_AT = STARTED_AT + timedelta(hours=6)
AFTER_PRINT = ENDED_AT + timedelta(hours=1)
DURING_PRINT = STARTED_AT + timedelta(hours=1)

PRINT_TIMES = AttemptTimes(started_at=STARTED_AT, ended_after=ENDED_AT, ended_by=ENDED_AT)

TARE_G = Decimal(201)


def grams(value: str | int) -> Decimal:
    return Decimal(value)


def add_spool(
    session: Session,
    label: str = "Black B",
    net_g: str | int | None = 158,
    *,
    colour: str | None = "Black",
    material: str = "PETG",
    price: str | None = None,
    bought_net_g: str | None = None,
    sample_code: str | None = None,
) -> UUID:
    """A spool weighed before the print, or one of unknown amount. ``sample_code``: a sample."""
    reading = None

    if net_g is not None:
        reading = NewReading(gross_g=TARE_G + grams(net_g), tare_g=TARE_G, measured_at=WEIGHED_AT)

    return spools.add_spool(
        session,
        OWNER,
        NewSpool(
            description=SpoolDescription(
                label=label,
                material=material,
                colour_name=colour,
                price=None if price is None else Decimal(price),
                bought_net_g=None if bought_net_g is None else Decimal(bought_net_g),
            ),
            reading=reading,
        ),
        demo=None if sample_code is None else DemoSpool(sample_code, WEIGHED_AT),
    )


def weigh(session: Session, spool_id: UUID, gross_g: str | int, at: datetime) -> None:
    spools.record_reading(
        session, OWNER, spool_id, NewReading(gross_g=grams(gross_g), measured_at=at)
    )


def correct_amount(
    session: Session,
    spool_id: UUID,
    left_g: str | int | Decimal,
    at: datetime | None = None,
    note: str | None = None,
) -> None:
    """ "The number was wrong": what is typed is what is on the spool."""
    reading = NewReading(
        rough_net_g=Decimal(left_g), measured_at=at, corrects_amount=True, note=note
    )
    spools.record_reading(session, OWNER, spool_id, reading)


def hold(
    spool_id: UUID,
    run_id: UUID,
    reserved_g: str | int = 150,
    estimate_g: str | int = "135.23",
    channel: int | None = 1,
) -> ReservationLine:
    return ReservationLine(
        planned_run_id=run_id,
        spool_id=spool_id,
        channel=channel,
        reserved_g=grams(reserved_g),
        estimate_g=grams(estimate_g),
        estimate_provenance=Provenance.SLICER,
        label="Plate 06",
    )


def reserve(session: Session, *lines: ReservationLine) -> None:
    spools.replace_reservations(session, OWNER, release_runs=[], reserve=lines)


def used(
    spool_id: UUID | None,
    amount_g: str | int | None,
    channel: int | None = 1,
    *,
    after_weigh_in_g: str | int | None = None,
    provenance: Provenance = Provenance.MANUAL,
) -> UsageLine:
    return UsageLine(
        spool_id=spool_id,
        channel=channel,
        grams=None if amount_g is None else grams(amount_g),
        provenance=provenance,
        after_weigh_in_g=None if after_weigh_in_g is None else grams(after_weigh_in_g),
    )


def settle(
    session: Session,
    attempt_id: UUID,
    lines: Sequence[UsageLine],
    *,
    run_id: UUID | None = None,
    key: str | None = None,
    corrects: int | None = None,
    times: AttemptTimes = PRINT_TIMES,
    simulated: bool = False,
) -> SettlementResult:
    return spools.settle_attempt(
        session,
        OWNER,
        Settlement(
            attempt_id=attempt_id,
            planned_run_id=run_id,
            times=times,
            lines=tuple(lines),
            request_key=key or f"key-{uuid4()}",
            corrects=corrects,
            simulated=simulated,
        ),
    )


def stock_of(session: Session, spool_id: UUID) -> SpoolStock:
    [stock] = spools.list_stock(session, [spool_id])

    return stock


def balance(session: Session, spool_id: UUID) -> tuple[object, ...]:
    """Left, reserved and free, to compare with plain numbers."""
    stock = stock_of(session, spool_id)

    return stock.net_g, stock.reserved_g, stock.available_g


def states(session: Session, run_id: UUID) -> list[ReservationState]:
    return [item.state for item in spools.reservations_for_runs(session, [run_id])[run_id]]


def count_events(session: Session, action: str) -> int:
    query = select(func.count()).where(ActivityRecord.action == action)

    return session.scalar(query) or 0
