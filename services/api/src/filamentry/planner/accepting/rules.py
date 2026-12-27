"""The rules that go with a plan of "Fastest or quieter nights": accepting it saves them."""

from dataclasses import replace
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner import preferences
from filamentry.planner.models import ProjectPlateRow
from filamentry.planner.plan_contracts import NewPlan, NightSwitches

_SWITCHES = ("prints_may_run_overnight", "avoid_night_ends")
_ALWAYS = "always"


def save(session: Session, actor: Actor, plan: NewPlan) -> dict[str, Any]:
    """Saves the switches of this plan as rules, and returns what was there before.

    It has no entry of its own: it is a part of accepting, and undone with that.
    """
    switches = plan.night_switches

    if switches is None:
        return {}

    row = preferences.lock_settings(session)
    before = preferences.settings_of(session, row)
    wanted = replace(before, **{name: getattr(switches, name) for name in _SWITCHES})
    changed = [name for name in _SWITCHES if getattr(before, name) != getattr(wanted, name)]

    if changed:
        preferences.write_values(session, row, actor, wanted, row.hour_sources)

    return {
        "switches": {name: getattr(before, name) for name in changed},
        "overnight": _allow_always(session, plan, switches),
    }


def _allow_always(session: Session, plan: NewPlan, switches: NightSwitches) -> list[dict[str, str]]:
    project_ids = {run.project_id for run in plan.runs if run.project_id is not None}
    plates = session.scalars(
        select(ProjectPlateRow)
        .where(
            ProjectPlateRow.project_id.in_(project_ids),
            ProjectPlateRow.plate_id.in_(switches.exception_plate_ids),
            ProjectPlateRow.overnight != _ALWAYS,
        )
        .order_by(ProjectPlateRow.id)
    ).all()
    before = [{"project_plate_id": str(one.id), "overnight": one.overnight} for one in plates]

    for one in plates:
        one.overnight = _ALWAYS

    session.flush()

    return before


def put_back(session: Session, actor: Actor, plan: NewPlan, before: dict[str, Any]) -> None:
    """A rule that was changed after accepting keeps the later change."""
    switches = plan.night_switches

    if switches is None or not before:
        return

    row = preferences.lock_settings(session)
    current = preferences.settings_of(session, row)
    back = {
        name: value
        for name, value in before["switches"].items()
        if getattr(current, name) == getattr(switches, name)
    }

    if back:
        preferences.write_values(session, row, actor, replace(current, **back), row.hour_sources)

    for one in before["overnight"]:
        plate = session.get(ProjectPlateRow, UUID(one["project_plate_id"]), populate_existing=True)

        if plate is not None and plate.overnight == _ALWAYS:
            plate.overnight = one["overnight"]

    session.flush()


def changed_switches(before: dict[str, Any]) -> list[str]:
    return list(before.get("switches", {}))
