"""The spools of D4 with the plan of the enclosure, and prints on them. Holds no tests itself.

"Two-tone label" started at 18:01 from slots 1 (Black A) and 2 (White), without an estimate.
"""

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.spools import service as spools
from filamentry.spools.administration import (
    NewReading,
    NewSpool,
    ReadingResult,
    SpoolDescription,
    WeighedWhen,
)
from filamentry.spools.contracts import (
    AttemptTimes,
    ReservationLine,
    SettlementResult,
    SlotChange,
    SlotChangeResult,
    SlotKind,
    UsageLine,
)
from filamentry.spools.free_filament_types import FreeFilament
from filamentry.spools.print_contracts import PrintReport, PrintUse
from tests.test_spools_support import settle

PRINTER = UUID(int=77)


def at(clock: str, day: int = 15) -> datetime:
    hours, minutes = clock.split(":")

    return datetime(2026, 1, day, int(hours), int(minutes), tzinfo=UTC)


STARTED = at("18:01")
WEIGHED_DURING = at("18:12")
ENDED = at("18:40")
WEIGHED_AFTER = at("19:00")


@dataclass(frozen=True)
class Shelf:
    black_a: UUID
    black_b: UUID
    black_c: UUID
    white: UUID
    plate_01: UUID
    rear_sleeve: UUID
    plate_06: UUID


def spool(
    session: Session,
    label: str,
    net_g: str | int | None,
    tare_g: int = 200,
    *,
    colour: str = "Black",
    material: str = "PETG",
) -> UUID:
    reading = None

    if net_g is not None:
        reading = NewReading(
            gross_g=Decimal(net_g) + tare_g, tare_g=Decimal(tare_g), measured_at=at("08:00")
        )

    return spools.add_spool(
        session,
        OWNER,
        NewSpool(SpoolDescription(label, material, colour_name=colour), reading),
    )


def fill_shelf(session: Session) -> Shelf:
    shelf = Shelf(
        black_a=spool(session, "Black A", 192, 200),
        black_b=spool(session, "Black B", 158, 201),
        black_c=spool(session, "Black C", 176, 203),
        white=spool(session, "White", 584, 202, colour="White"),
        plate_01=uuid4(),
        rear_sleeve=uuid4(),
        plate_06=uuid4(),
    )
    lines = [
        planned(shelf.black_a, "Plate 01", "27", "21.54", shelf.plate_01),
        planned(shelf.black_a, "Rear sleeve", "147", "133.14", shelf.rear_sleeve),
        planned(shelf.black_b, "Plate 06", "150", "135.23", shelf.plate_06),
        planned(shelf.black_c, "Lower panel", "162", "147"),
        planned(shelf.white, "White plates", "565", "520"),
    ]
    spools.replace_reservations(session, OWNER, release_runs=[], reserve=lines)

    for channel, spool_id in ((1, shelf.black_a), (2, shelf.white)):
        load(session, spool_id, channel, at("08:05"))

    return shelf


def planned(
    spool_id: UUID, label: str, reserved_g: str, estimate_g: str, run_id: UUID | None = None
) -> ReservationLine:
    return ReservationLine(
        planned_run_id=run_id or uuid4(),
        spool_id=spool_id,
        channel=1,
        reserved_g=Decimal(reserved_g),
        estimate_g=Decimal(estimate_g),
        estimate_provenance=Provenance.SLICER,
        label=label,
    )


def load(
    session: Session,
    spool_id: UUID | None,
    channel: int,
    since: datetime,
    *,
    move: bool = False,
) -> SlotChangeResult:
    return spools.assign_slot(
        session, OWNER, SlotChange(PRINTER, SlotKind.FEEDER, channel, spool_id, since, move)
    )


def name_now(
    session: Session, spool_id: UUID, channel: int, now: datetime, *, since_unknown: bool = False
) -> SlotChangeResult:
    """Names the spool in the slot with "Just now", or with "I don't know", saved at ``now``."""
    change = SlotChange(
        PRINTER, SlotKind.FEEDER, channel, spool_id, since_unknown=since_unknown, now=now
    )

    return spools.assign_slot(session, OWNER, change)


def from_slot(channel: int, estimate_g: str | None = None, *, colour: str = "Black") -> PrintUse:
    return PrintUse(
        material="PETG",
        colour_name=colour,
        slot_kind=SlotKind.FEEDER,
        channel=channel,
        estimate_g=None if estimate_g is None else Decimal(estimate_g),
    )


LABEL_USES = tuple(PrintUse(slot_kind=SlotKind.FEEDER, channel=channel) for channel in (1, 2))


def running(
    *uses: PrintUse,
    label: str = "Two-tone label",
    started_at: datetime | None = STARTED,
    run_id: UUID | None = None,
) -> PrintReport:
    return PrintReport(
        attempt_id=uuid4(),
        printer_id=PRINTER,
        label=label,
        simulated=False,
        planned_run_id=run_id,
        times=AttemptTimes(started_at, None, None),
        has_ended=False,
        uses=uses or LABEL_USES,
    )


def over(report: PrintReport, ended: datetime = ENDED, result: str | None = "good") -> PrintReport:
    """The same print, after the printer reported its end."""
    times = AttemptTimes(report.times.started_at, ended, ended)

    return replace(report, times=times, has_ended=True, result=result)


def tell(session: Session, report: PrintReport) -> UUID:
    spools.report_print(session, report)

    return report.attempt_id


def weigh_scale(
    session: Session,
    spool_id: UUID,
    gross_g: str | int,
    when: datetime,
    answer: WeighedWhen | None = None,
    print_id: UUID | None = None,
) -> ReadingResult:
    return spools.record_reading(
        session,
        OWNER,
        spool_id,
        NewReading(
            gross_g=Decimal(gross_g), measured_at=when, when=answer, during_attempt_id=print_id
        ),
    )


def confirm(
    session: Session,
    report: PrintReport,
    *lines: UsageLine,
    corrects: int | None = None,
    ended: datetime = ENDED,
) -> SettlementResult:
    return settle(
        session,
        report.attempt_id,
        lines,
        run_id=report.planned_run_id,
        corrects=corrects,
        times=AttemptTimes(report.times.started_at, ended, ended),
        simulated=report.simulated,
    )


def free(session: Session, spool_id: UUID) -> FreeFilament:
    return spools.free_filament(session, [spool_id])[spool_id]


def shown(session: Session, spool_id: UUID) -> tuple[object, ...]:
    """On the spool, whether that is "at most", reserved, free as shown, and for new plates."""
    now = free(session, spool_id)

    return now.net_g, now.is_upper_bound, now.reserved_g, now.free_g, now.new_plates_g
