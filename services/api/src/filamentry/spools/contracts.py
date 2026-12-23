"""What other modules may know about filament on hand."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from filamentry.core.signals import Provenance


class AmountState(StrEnum):
    """How the remaining amount is known. ``unknown`` spools stay out of plans and are named."""

    UNKNOWN = "unknown"
    ROUGH = "rough"  # typed in by the owner
    MEASURED = "measured"  # weighed; later prints are deducted from this anchor


@dataclass(frozen=True)
class SpoolStock:
    """One physical spool.

    ``net_g`` is the book balance: the latest weigh-in plus every entry that took effect after it.
    It can be slightly negative after estimates ("probably empty, weigh this spool") and is then
    never clamped. ``available_g`` is what a plan may use: ``net_g - reserved_g``, at least 0, or
    None while the amount is unknown.
    """

    spool_id: UUID
    label: str
    material: str
    colour_name: str | None
    colour_hex: str | None
    brand: str | None
    finish: str | None
    amount_state: AmountState
    net_g: Decimal | None
    reserved_g: Decimal
    available_g: Decimal | None
    measured_at: datetime | None
    # Grams deducted from estimates since the last weigh-in: the uncertain part of the balance.
    estimated_since_g: Decimal


class ReservationState(StrEnum):
    """``held -> awaiting_settlement -> consumed | released``, or ``held -> released``.

    A run that ended keeps its full reservation until the owner confirms the usage, so filament
    that may be gone is never shown as free. What-if plans hold nothing.
    """

    HELD = "held"
    AWAITING_SETTLEMENT = "awaiting_settlement"
    CONSUMED = "consumed"
    RELEASED = "released"


@dataclass(frozen=True)
class ReservationLine:
    """One planned run, one spool, one channel.

    ``reserved_g`` includes the safety margin. ``estimate_g`` does not: it feeds the expected
    leftover and the suggested usage after the print.
    """

    planned_run_id: UUID
    spool_id: UUID
    channel: int | None
    reserved_g: Decimal
    estimate_g: Decimal
    estimate_provenance: Provenance
    label: str  # what the owner sees, for example "Plate 06 · Front hood and grille"


class SlotKind(StrEnum):
    """An external spool holder and an unknown slot are different facts."""

    FEEDER = "feeder"
    EXTERNAL = "external"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SlotAssignment:
    """Which spool was loaded where, and when. ``spool_id`` None means the slot was empty."""

    id: UUID
    printer_id: UUID
    slot_kind: SlotKind
    channel: int | None
    spool_id: UUID | None
    loaded_from: datetime
    loaded_until: datetime | None


@dataclass(frozen=True)
class Reservation:
    line: ReservationLine
    state: ReservationState


@dataclass(frozen=True)
class AttemptTimes:
    """When an attempt ran. After a telemetry gap the end is a range, never a guess."""

    started_at: datetime | None
    ended_after: datetime | None
    ended_by: datetime | None


@dataclass(frozen=True)
class UsageLine:
    """Filament one attempt took from one spool.

    ``grams`` None: the amount is unknown and its hold stays. ``spool_id`` None: the amount is
    known but not the spool; it is kept as history and a later correction can name the spool.
    Either way the settlement is incomplete.
    """

    spool_id: UUID | None
    channel: int | None
    grams: Decimal | None
    provenance: Provenance
    # Only when a weigh-in fell during the print: how much was used after that weigh-in.
    after_weigh_in_g: Decimal | None = None


@dataclass(frozen=True)
class Settlement:
    """The complete usage of one attempt, as confirmed by the owner.

    Settlements are numbered per attempt and the latest one counts. The same lines again change
    nothing, with the same or a new ``request_key``. The same key with other lines is a conflict
    (``idempotency_key_reused``). Other lines with a new key need ``corrects``, the number being
    corrected; without it they conflict (``already_settled``). A correction keeps the original
    effective time.
    """

    attempt_id: UUID
    planned_run_id: UUID | None
    times: AttemptTimes
    lines: tuple[UsageLine, ...]
    request_key: str
    corrects: int | None = None
    simulated: bool = False  # kept as history only: a simulated print never changes a spool


class LineEffect(StrEnum):
    DEDUCTED = "deducted"
    # The attempt ended before the latest weigh-in, which already contains this usage.
    ALREADY_WEIGHED = "already_weighed"
    UNKNOWN_GRAMS = "unknown_grams"
    HISTORY_ONLY = "history_only"


@dataclass(frozen=True)
class SettledLine:
    spool_id: UUID | None
    channel: int | None
    grams: Decimal | None
    effect: LineEffect
    net_g: Decimal | None


@dataclass(frozen=True)
class SettlementResult:
    number: int
    changed: bool  # False when this was a repeat
    complete: bool  # False while a line has unknown grams or an unknown spool
    lines: tuple[SettledLine, ...]
