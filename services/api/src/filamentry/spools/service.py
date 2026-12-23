"""Public functions of the spools module. Other modules call these, never the tables."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.spools.contracts import (
    AttemptTimes,
    Reservation,
    ReservationLine,
    Settlement,
    SettlementResult,
    SlotAssignment,
    SpoolStock,
)


def list_stock(session: Session, spool_ids: Sequence[UUID] | None = None) -> list[SpoolStock]:
    """Current balances of the spools in use (not retired), or of the given spools."""
    raise NotImplementedError("B5")


def replace_reservations(
    session: Session,
    actor: Actor,
    *,
    release_runs: Sequence[UUID],
    reserve: Sequence[ReservationLine],
) -> None:
    """Releases and reserves in one step: everything succeeds, or nothing changes.

    Raises ConflictError (code ``not_enough_filament``) naming the spool and the shortfall when a
    spool would be over-allocated. Only ``held`` reservations can be released here.
    """
    raise NotImplementedError("B5")


def reservations_for_runs(
    session: Session, planned_run_ids: Sequence[UUID]
) -> dict[UUID, list[Reservation]]:
    """Every reservation of these runs, with its state and the estimate without margin."""
    raise NotImplementedError("B5")


def await_settlement(session: Session, planned_run_id: UUID, times: AttemptTimes) -> None:
    """The run ended in any way: keep its reservation in full until the usage is confirmed.

    A hold whose print certainly ended before the spool's latest weigh-in no longer lowers the
    available grams: the scale has already seen that usage. The hold itself stays.
    """
    raise NotImplementedError("B5")


def link_run(session: Session, attempt_id: UUID, planned_run_id: UUID) -> None:
    """The attempt turned out to be this planned run. Repeating it changes nothing.

    When the attempt is already settled, the run's reservation is closed in the same transaction.
    """
    raise NotImplementedError("B5")


def unlink_run(session: Session, attempt_id: UUID, planned_run_id: UUID) -> None:
    """The link was wrong: restore the run's reservation and keep the attempt's settlement.

    Raises ConflictError (``not_enough_filament``) when the filament has been promised elsewhere.
    """
    raise NotImplementedError("B5")


def settle_attempt(session: Session, actor: Actor, settlement: Settlement) -> SettlementResult:
    """Records the usage, updates balances and closes the run's reservation, in one step.

    Raises ConflictError with code ``already_settled`` (different lines without ``corrects``) or
    ``weigh_in_during_print`` (the order of a weigh-in and the usage is unclear: ask the owner).
    """
    raise NotImplementedError("B5")


def slots_at(session: Session, printer_id: UUID, at: datetime) -> list[SlotAssignment]:
    """The manual slot mapping that was valid at an instant."""
    raise NotImplementedError("B5")
