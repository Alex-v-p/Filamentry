"""Synthetic facts for the tests of the free filament rule. Holds no tests itself.

The spools are those of D4: Black A, B, C, D and White with the plan of the enclosure, and
"Two-tone label", which prints from Black A and White and started at 18:01 without an estimate.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from filamentry.spools.free_filament import what_is_free, with_print
from filamentry.spools.free_filament_types import (
    Anchor,
    AnchorKind,
    FreeFilament,
    HeldAs,
    LinkedEstimate,
    PlannedHold,
    PrintOnSpool,
    SpoolFacts,
    UsedStretch,
)

LABEL = UUID(int=1)
PLATE_PRINT = UUID(int=2)
OTHER_PRINT = UUID(int=3)


def g(grams: str) -> Decimal:
    return Decimal(grams)


def at(clock: str, *, days: int = 0) -> datetime:
    hours, minutes = clock.split(":")

    return datetime(2026, 1, 15, int(hours), int(minutes), tzinfo=UTC) + timedelta(days=days)


MORNING = at("08:00")
STARTED = at("18:01")
WEIGHED_DURING = at("18:12")
ENDED = at("18:40")
WEIGHED_AFTER = at("19:00")
NOW = at("20:00")


def weighed(net_g: str, when: datetime = MORNING) -> Anchor:
    return Anchor(g(net_g), placed_at=when, read_at=when)


def typed(net_g: str, when: datetime = MORNING) -> Anchor:
    return Anchor(g(net_g), placed_at=when, read_at=when, kind=AnchorKind.ROUGH)


def plate(
    label: str, reserved_g: str, estimate_g: str, *, print_id: UUID | None = None
) -> PlannedHold:
    # The same plate always has the same ID, whatever test names it.
    run_id = UUID(int=int.from_bytes(label.encode()[:15]))

    return PlannedHold(run_id, 1, label, g(reserved_g), g(estimate_g), print_id)


PLATE_01 = plate("Plate 01", "27", "21.54")
REAR_SLEEVE = plate("Rear sleeve", "147", "133.14")
PLATE_06 = plate("Plate 06", "150", "135.23")
LOWER_PANEL = plate("Lower panel", "162", "147")
SIDE_PANEL = plate("Side panel", "158", "143.5")
WHITE_PLATES = plate("White plates", "565", "520")

BLACK_A = SpoolFacts(weighed("192"), planned=(PLATE_01, REAR_SLEEVE))
BLACK_B = SpoolFacts(weighed("158"), planned=(PLATE_06,))
BLACK_C = SpoolFacts(weighed("176"), planned=(LOWER_PANEL,))
BLACK_D = SpoolFacts(weighed("164"), planned=(SIDE_PANEL,))
BLACK_E = SpoolFacts(weighed("500"))
WHITE = SpoolFacts(weighed("584"), planned=(WHITE_PLATES,))


def running(print_id: UUID = LABEL, **facts: object) -> PrintOnSpool:
    return _print(print_id, ended_by=None, **facts)


def ended(print_id: UUID = LABEL, **facts: object) -> PrintOnSpool:
    return _print(print_id, **{"seen_running_until": ENDED, "ended_by": ENDED, **facts})


def _print(print_id: UUID, **facts: object) -> PrintOnSpool:
    values = {
        "label": "Two-tone label",
        "began_at": STARTED,
        "seen_running_until": None,
        **facts,
    }

    return PrintOnSpool(print_id=print_id, **values)  # type: ignore[arg-type]


def confirmed(*used: UsedStretch, print_id: UUID = LABEL, **facts: object) -> PrintOnSpool:
    return ended(print_id, used=used, **facts)


def total(
    grams: str | None, *, is_estimate: bool = False, channel: int | None = None
) -> UsedStretch:
    """The use of the whole print, or of one colour of it. None: "Don't know yet"."""
    used_g = None if grams is None else g(grams)

    return UsedStretch(used_g, STARTED, ENDED, is_estimate, channel=channel)


def split(
    before_g: str | None, after_g: str, *, when: datetime = WEIGHED_DURING
) -> tuple[UsedStretch, UsedStretch]:
    """The use before and after a weighing during the print."""
    before = None if before_g is None else g(before_g)

    return UsedStretch(before, STARTED, when), UsedStretch(g(after_g), when, ENDED)


def estimate(reserved_g: str, estimate_g: str, channel: int = 1) -> LinkedEstimate:
    return LinkedEstimate(channel, g(reserved_g), g(estimate_g))


def reweighed(spool: SpoolFacts, net_g: str, when: datetime) -> SpoolFacts:
    return SpoolFacts(weighed(net_g, when), spool.changes, spool.planned, spool.prints)


def printing_plate(spool: SpoolFacts, label: str, print_id: UUID = PLATE_PRINT) -> SpoolFacts:
    """The spool while this plate of the plan prints from it."""
    planned = tuple(
        plate(known.label, str(known.reserved_g), str(known.estimate_g), print_id=print_id)
        if known.label == label
        else known
        for known in spool.planned
    )

    return SpoolFacts(spool.anchor, spool.changes, planned, spool.prints)


def free(spool: SpoolFacts, *prints: PrintOnSpool, now: datetime = NOW) -> FreeFilament:
    for on_spool in prints:
        spool = with_print(spool, on_spool)

    return what_is_free(spool, now=now)


def holds_whole_spool(answer: FreeFilament) -> bool:
    return any(hold.held_as == HeldAs.WHOLE_SPOOL for hold in answer.holds)


def figures(*expected: object) -> tuple[object, ...]:
    """Expected values written as plain whole numbers; they are compared with exact decimals."""
    return expected
