"""What a new plan may use of every spool, as if the prints it plans again gave back what they hold.

PL4 builds it, in the only module that knows what is held. The planner never works out free grams
itself.
"""

from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.core.quantities import Grams
from filamentry.spools.books import ACTIVE_STATES, SpoolBook, load_books
from filamentry.spools.contracts import ReservationState
from filamentry.spools.free_filament_holds import RESERVED
from filamentry.spools.free_filament_order import judge, total_grams
from filamentry.spools.free_filament_types import HeldAs
from filamentry.spools.models import ReservationRow, Spool


class WhyNotNew(StrEnum):
    """Why nothing new may be planned on a spool, however much is on it."""

    IN_USE = "in_use"  # by a print outside the plan, without a current estimate
    NOT_WEIGHED = "not_weighed"
    USED_UP = "used_up"
    MATERIAL_UNKNOWN = "material_unknown"


@dataclass(frozen=True)
class HeldForRun:
    planned_run_id: UUID
    channel: int | None
    grams: Grams


@dataclass(frozen=True)
class PlanningStock:
    # For everything in the new plan together. None: nobody knows how much is on it.
    available_g: Grams | None
    # At most this for lines that weren't held here. None: no extra limit. A print outside the plan
    # that uses this spool sets it. It never grows because a print leaves the spool: what that
    # leaves behind isn't sure until the print outside the plan is settled.
    new_g: Grams | None
    # What each of the prints that are planned again holds here now.
    held: tuple[HeldForRun, ...]
    # ``SpoolStock.stock_revision``, for ``replace_reservations``. Also of a spool the plan doesn't
    # use: more on it could have given another plan.
    revision: int
    why_not_new: WhyNotNew | None


def stock_for_plan(
    session: Session, *, planned_runs: Collection[UUID]
) -> dict[UUID, PlanningStock]:
    """Every spool that isn't used up, sample spools too. ``planned_runs``: the prints that are
    planned again, so those that haven't started.

    A used up spool is only there when one of these prints still holds filament on it.
    """
    replanned = set(planned_runs)
    held_on = select(ReservationRow.spool_id).where(
        ReservationRow.planned_run_id.in_(replanned), ReservationRow.state.in_(ACTIVE_STATES)
    )
    spool_ids = session.scalars(
        select(Spool.id).where(or_(Spool.retired_at.is_(None), Spool.id.in_(held_on)))
    ).all()

    return {
        spool_id: _stock_of(book, replanned)
        for spool_id, book in load_books(session, spool_ids).items()
    }


def limit_for_new(book: SpoolBook) -> Decimal | None:
    """What lines that aren't held on this spool yet can get at most, whatever leaves it.

    None: no such limit. There is one while nobody knows exactly what a print takes from the spool
    besides what its plate reserved. ``replace_reservations`` goes by this too, so that a plan the
    planner made can be accepted.
    """
    is_exact = book.free.free_unknown_until is None and all(
        hold.held_as is HeldAs.RESERVATION for hold in book.free.holds
    )

    return None if is_exact else book.free.new_plates_g or Decimal(0)


def _stock_of(book: SpoolBook, replanned: set[UUID]) -> PlanningStock:
    why_not_new = _why_not_new(book)

    return PlanningStock(
        available_g=_available_g(book, replanned),
        new_g=limit_for_new(book) if why_not_new is None else Decimal(0),
        held=tuple(
            HeldForRun(row.planned_run_id, row.channel, row.reserved_g)
            for row in book.holds
            if row.planned_run_id in replanned and row.state == ReservationState.HELD
        ),
        revision=book.spool.stock_revision,
        why_not_new=why_not_new,
    )


def _why_not_new(book: SpoolBook) -> WhyNotNew | None:
    if book.spool.retired_at is not None:
        return WhyNotNew.USED_UP

    if book.spool.material is None:
        return WhyNotNew.MATERIAL_UNKNOWN

    if book.free.net_g is None:
        return WhyNotNew.NOT_WEIGHED

    if any(hold.held_as is HeldAs.WHOLE_SPOOL for hold in book.free.holds):
        return WhyNotNew.IN_USE

    return None


def _available_g(book: SpoolBook, replanned: set[UUID]) -> Decimal | None:
    """What is on the spool, less what everything else holds there.

    A print that was weighed halfway, or whose grams are unknown, isn't counted against the lines
    that stay: the scale already saw a part of what it reserved (D4, "Weighed during a print that
    has a reservation"). New lines have ``new_g`` for that.
    """
    if book.spool.retired_at is not None:
        return Decimal(0)

    if book.free.net_g is None:
        return None

    judged = [judge(on_spool, book.facts.anchor) for on_spool in book.facts.prints]
    partly_used = {
        one.on_spool.print_id for one in judged if one.weighed_during or one.grams_unknown
    }
    others_g = total_grams(
        hold.grams
        for hold in book.free.holds
        if hold.held_as in RESERVED
        and hold.counts
        and hold.planned_run_id not in replanned
        and hold.print_id not in partly_used
    )

    return max(book.free.net_g - others_g, Decimal(0))
