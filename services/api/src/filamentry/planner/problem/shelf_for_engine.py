"""The spools as the engine sees them. What may be used of each is the answer of ``spools``."""

from collections.abc import Collection
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.planner.engine.types import HeldLine, Spool
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock
from filamentry.spools.planning_stock import PlanningStock, WhyNotNew

# D5, "Smallest changes": a weight of today isn't worth doing again.
_WEIGHT_IS_FRESH_FOR = timedelta(days=1)
_ZERO = Decimal(0)


def spools_in_use(session: Session) -> dict[UUID, SpoolStock]:
    return {stock.spool_id: stock for stock in spools.list_stock(session)}


def material_for_engine(material: str | None, *, is_demo: bool) -> str | None:
    """Sample plates use sample spools and own plates own ones (D0). The engine knows no kinds, so
    a sample material is another material to it."""
    if material is None:
        return None

    return f"{material} (sample)" if is_demo else material


def engine_spool(
    stock: SpoolStock, planning: PlanningStock, *, planned: Collection[UUID], now: datetime
) -> Spool:
    is_in_use = planning.why_not_new is WhyNotNew.IN_USE
    is_old = stock.measured_at is None or now - stock.measured_at > _WEIGHT_IS_FRESH_FOR
    is_unknown = planning.available_g is None or planning.why_not_new is WhyNotNew.NOT_WEIGHED

    return Spool(
        id=str(stock.spool_id),
        label=stock.label,
        material=material_for_engine(stock.material, is_demo=stock.simulated),
        colour=imports.colour_name(stock.colour_name, stock.colour_hex),
        available_g=None if is_unknown else planning.available_g,
        brand=stock.brand,
        finish=stock.finish,
        family=stock.family,
        new_g=_ZERO if is_in_use and planning.new_g is None else planning.new_g,
        held=tuple(
            HeldLine(str(line.planned_run_id), line.channel or 1, line.grams)
            for line in planning.held
            if line.planned_run_id in planned
        ),
        weigh_may_help=is_in_use or is_old,
    )
