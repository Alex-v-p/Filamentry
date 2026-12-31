"""Before a plate that has no spool for a second try."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.quantities import ceil_grams
from filamentry.planner.follow.facts import PlanNow, read_plan_now
from filamentry.planner.follow.filament import PlanFilament
from filamentry.planner.follow.forecast import forecast_of
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.rows import PlanRows
from filamentry.planner.plan_contracts import Forecast, PlanLine, PlanRun, SeenNote
from filamentry.planner.plan_models import SeenNoteRow
from filamentry.planner.schemas_calculate import PlateShortageView
from filamentry.planner.schemas_follow import RiskView

# A plate that takes less is printed again without a second thought (D5, "Risk warning").
WORTH_WARNING_G = Decimal(50)


def read_risk(session: Session, plate_id: UUID | None) -> RiskView:
    now = read_plan_now(session)

    if now is None or not now.is_followed or now.needs_new_plan:
        return _NO_RISK

    forecast = forecast_of(now)
    run = next_run(now, forecast)

    # The address can name a plate that isn't the next one any more.
    if run is None or (plate_id is not None and run.plate_id != plate_id):
        return _NO_RISK

    names = Names(now)
    filament = PlanFilament(now)
    shortages = shortages_of_second_try(run, names, filament)

    if not shortages:
        return _NO_RISK

    rows = PlanRows(now, forecast, names, filament)
    times = next(one for one in forecast.runs if one.run_id == run.run_id)

    return RiskView(
        plate=names.plate(run.run_id),
        lines=rows.lines(run),
        starts_at=times.starts_at,
        shortages=shortages,
        # ASSUMPTION(risk-choices): each choice is calculated for real, which only ``calculating``
        # can do. Until it offers that, the page has the shortage and "Keep the plan".
        choices=[],
        is_kept=is_noted(session, SeenNote.RETRY_RISK, str(run.run_id)),
    )


_NO_RISK = RiskView(plate=None, lines=[], starts_at=None, shortages=[], choices=[], is_kept=False)


def next_run(now: PlanNow, forecast: Forecast) -> PlanRun | None:
    """The plate that is the next to start. None: everything has started."""
    run_id = next((one.run_id for one in forecast.runs if not one.has_started), None)

    return next((run for run in now.plan.runs if run.run_id == run_id), None)


def shortages_of_second_try(
    run: PlanRun, names: Names, filament: PlanFilament
) -> list[PlateShortageView]:
    """Per colour the spool that comes closest, when after a complete failure no spool can hold it
    again with everything else still reserved. Empty: there is no such colour."""
    if sum((line.reserved_g or Decimal(0) for line in run.lines), Decimal(0)) < WORTH_WARNING_G:
        return []

    found = []

    for line in run.lines:
        shortage = _shortage(run, line, names, filament)

        if shortage is not None:
            found.append(shortage)

    return found


def _shortage(
    run: PlanRun, line: PlanLine, names: Names, filament: PlanFilament
) -> PlateShortageView | None:
    needed_g = line.reserved_g
    plate = filament.plate(run)
    channels = () if plate is None else plate.channels
    channel = next((one for one in channels if one.channel == line.channel), None)

    if needed_g is None or line.estimate_g is None or channel is None or line.spool_id is None:
        return None

    left: dict[UUID, Decimal] = {}

    for stock in filament.alike(run, channel):
        room = filament.free[stock.spool_id].new_plates_g

        if room is None:
            continue

        # The failed print gives its reservation back, and what it used is gone.
        if stock.spool_id == line.spool_id:
            room += needed_g - line.estimate_g

        left[stock.spool_id] = room

    if not left or max(left.values()) >= needed_g:
        return None

    best = max(left, key=lambda spool_id: (left[spool_id], spool_id))

    return PlateShortageView(
        spool=names.spool(best),
        available_g=max(left[best], Decimal(0)),
        needed_g=needed_g,
        short_g=ceil_grams(needed_g - left[best]),
        at_least=filament.used_by(best) is not None,
        plates=[names.plate(run.run_id)],
    )


def is_noted(session: Session, note: SeenNote, key: str) -> bool:
    return (
        session.scalar(
            select(SeenNoteRow.id).where(SeenNoteRow.note == note, SeenNoteRow.key == key)
        )
        is not None
    )
