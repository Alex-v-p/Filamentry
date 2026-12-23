"""What other modules may know about filament on hand."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from filamentry.core.signals import Provenance


@dataclass(frozen=True)
class SpoolStock:
    """One physical spool. ``available_g = net_g - reserved_g``; None while net is unknown."""

    spool_id: UUID
    label: str
    material: str
    colour_name: str | None
    colour_hex: str | None
    brand: str | None
    finish: str | None
    net_g: Decimal | None
    reserved_g: Decimal
    available_g: Decimal | None
    net_provenance: Provenance | None
    measured_at: datetime | None


class HolderType(StrEnum):
    """What a reservation is for. A what-if plan never holds stock."""

    PLAN_ITEM = "plan_item"
    ATTEMPT = "attempt"


@dataclass(frozen=True)
class ReservationRequest:
    holder_type: HolderType
    holder_id: UUID
    spool_id: UUID
    channel: int | None
    grams: Decimal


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
class Usage:
    """Filament spent by one attempt from one spool.

    ``event_key`` identifies the report: the same key twice changes nothing. A later report with
    a new key for the same attempt, spool and channel replaces the earlier amount by a recorded
    correction instead of adding to it.
    """

    attempt_id: UUID
    spool_id: UUID
    channel: int | None
    grams: Decimal
    provenance: Provenance
    event_key: str


@dataclass(frozen=True)
class SettlementResult:
    applied: bool  # False when this exact report was already processed
    net_g: Decimal | None
