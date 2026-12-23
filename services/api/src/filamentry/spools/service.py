"""Public functions of the spools module. Other modules call these, never the tables."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.spools.contracts import (
    HolderType,
    ReservationRequest,
    SettlementResult,
    SlotAssignment,
    SpoolStock,
    Usage,
)


def list_stock(session: Session, spool_ids: Sequence[UUID] | None = None) -> list[SpoolStock]:
    """Current balances of the spools in use (not archived), or of the given spools."""
    raise NotImplementedError("B5")


def replace_reservations(
    session: Session,
    actor: Actor,
    *,
    release_holders: Sequence[tuple[HolderType, UUID]],
    reserve: Sequence[ReservationRequest],
) -> None:
    """Releases and reserves in one step: everything succeeds, or nothing changes.

    Raises ConflictError (code ``not_enough_filament``) naming the spool and the shortfall when a
    spool would be over-allocated.
    """
    raise NotImplementedError("B5")


def settle_usage(
    session: Session, actor: Actor, attempt_id: UUID, usages: Sequence[Usage]
) -> dict[UUID, SettlementResult]:
    """Releases the attempt's reservations and deducts what was really used, once per report."""
    raise NotImplementedError("B5")


def slots_at(session: Session, printer_id: UUID, at: datetime) -> list[SlotAssignment]:
    """The manual slot mapping that was valid at an instant."""
    raise NotImplementedError("B5")
