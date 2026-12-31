"""The module's own settings."""

from collections.abc import Collection
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.core.listeners import announce
from filamentry.spools.administration import DEFAULT_WEIGHT_OLD_AFTER_DAYS, SpoolPreferences
from filamentry.spools.inputs import exact_grams
from filamentry.spools.margin import SpareWanted
from filamentry.spools.models import SpoolSettings

# ASSUMPTION(low-stock-threshold): the handover names no number, so the owner starts at 100 g.
DEFAULT_LOW_STOCK_G = Decimal(100)
_SETTINGS_ID = 1
_LONGEST_WEIGHT_AGE_DAYS = 365


@dataclass
class SpareAsked:
    """A question: how much spare does the owner want now, and with how much were these planned
    prints accepted? The planner knows both, and the spools may not call it. It listens
    (``core/listeners.py``) and puts the answer in ``spare``."""

    planned_run_ids: Collection[UUID] = ()
    spare: SpareWanted = field(default_factory=SpareWanted)


def spare_wanted(session: Session, planned_run_ids: Collection[UUID]) -> SpareWanted:
    """An accepted plan keeps the values it was made with, on whatever spool its plates print."""
    asked = SpareAsked(planned_run_ids)
    announce(session, asked)

    return asked.spare


def get_preferences(session: Session) -> SpoolPreferences:
    row = session.get(SpoolSettings, _SETTINGS_ID, populate_existing=True)

    if row is None:
        return SpoolPreferences(low_stock_g=DEFAULT_LOW_STOCK_G, version=1)

    return SpoolPreferences(row.low_stock_g, row.version, row.weight_old_after_days)


def update_preferences(session: Session, actor: Actor, wanted: SpoolPreferences) -> None:
    """``wanted.version`` is the version that was read. ``actor`` is not recorded."""
    if wanted.low_stock_g is not None and exact_grams(wanted.low_stock_g, "low-stock limit") < 0:
        raise InvalidInputError("The low-stock limit cannot be less than 0 g.")

    if not 1 <= wanted.weight_old_after_days <= _LONGEST_WEIGHT_AGE_DAYS:
        raise InvalidInputError(f"Enter 1 to {_LONGEST_WEIGHT_AGE_DAYS} days.")

    # Creates the defaults first, so a simultaneous first change also meets the version check.
    now = utc_now()
    session.execute(
        insert(SpoolSettings)
        .values(
            id=_SETTINGS_ID,
            low_stock_g=DEFAULT_LOW_STOCK_G,
            weight_old_after_days=DEFAULT_WEIGHT_OLD_AFTER_DAYS,
            version=1,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing()
    )
    row = session.scalars(
        select(SpoolSettings).with_for_update().execution_options(populate_existing=True)
    ).one()
    row.check_version(wanted.version)

    # No entry in the history: no screen has these settings yet (D9).
    row.low_stock_g = wanted.low_stock_g
    row.weight_old_after_days = wanted.weight_old_after_days
    session.flush()
