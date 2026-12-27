"""What the present hours and rules mean for the accepted plan, for the settings (D9, F17.12 and
F17.16). The plan itself keeps the settings it was made with; nothing here changes it.
"""

from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.planner.contracts import PlateRef
from filamentry.planner.follow.facts import PlanNow, read_plan_now
from filamentry.planner.follow.filament import PlanFilament
from filamentry.planner.follow.forecast import calendar_of, forecast_of
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.panels import PanelSource, first_against_rules
from filamentry.planner.nights import too_long_for_a_day
from filamentry.planner.preferences import get_preferences
from filamentry.planner.problem.build import ask, planner_now
from filamentry.planner.schemas import SettingsPlanEffect, SettingsPlanReason


def plan_effect(session: Session) -> SettingsPlanEffect | None:
    """The first swap or plate that no longer fits. None: there is no plan, or it still fits. A
    sample plan beside another source asks nothing."""
    now = read_plan_now(session)

    return None if now is None or not now.is_followed else _effect_on(now)


def _effect_on(now: PlanNow) -> SettingsPlanEffect | None:
    names = Names(now)
    forecast = forecast_of(now)
    found = first_against_rules(
        PanelSource(now, forecast, calendar_of(now), names, PlanFilament(now))
    )

    if found is None:
        return None

    reason = SettingsPlanReason.SWAP_HOURS

    if found.is_at_night:
        reason = SettingsPlanReason.PRINTS_AT_NIGHT
    elif found.is_away:
        reason = SettingsPlanReason.AWAY

    return SettingsPlanEffect(
        reason=reason,
        plate=names.plate(found.run.run_id),
        swap_at=found.run.swap_from,
        starts_at=found.run.starts_at,
        ends_at=found.run.ends_at,
        is_tentative=found.run.starts_tentative,
    )


def never_fit(session: Session) -> list[PlateRef]:
    """The plates that are longer than the time between two nights, while no print may run
    overnight: no plan is possible with them. Also without an accepted plan."""
    if get_preferences(session).prints_may_run_overnight:
        return []

    plate_ids = too_long_for_a_day(ask(session, planner_now(session)))
    plates = imports.plate_requirements(session, plate_ids)

    return [
        PlateRef(plate_id, plates[plate_id].name, plates[plate_id].slicer_plate_id)
        for plate_id in plate_ids
        if plate_id in plates
    ]
