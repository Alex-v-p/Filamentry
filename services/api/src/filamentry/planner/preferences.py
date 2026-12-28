"""The one record of hours, planning and filament values: reading, saving, and whose hours it has.

Every writer locks the settings row first, so hours and dates are always checked against each
other as they are stored. The rules are in ``setting_rules``. Services never commit.
"""

from collections.abc import Collection, Mapping
from dataclasses import asdict, fields, replace
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    ActivityEvent,
    Actor,
    ActorType,
    UndoRule,
)
from filamentry.activity.sentences import change
from filamentry.core.errors import ChangedElsewhereError
from filamentry.core.quantities import format_decimal
from filamentry.planner import history_text
from filamentry.planner.contracts import HourLine, HoursOwner, PlannerSettings, PlannerValues
from filamentry.planner.models import SETTINGS_ID, SettingsRow
from filamentry.planner.plan_contracts import PlanState
from filamentry.planner.plan_models import PlanRow, PlanRunRow
from filamentry.planner.setting_rules import check_values
from filamentry.planner.stored_dates import current_dates, today
from filamentry.spools import service as spools
from filamentry.spools.margin import SpareFilament, SpareWanted
from filamentry.spools.preferences import SpareAsked

HOUR_FIELDS = (*history_text.SWAP_HOURS, history_text.SLEEP_HOURS)
VALUE_FIELDS = tuple(field.name for field in fields(PlannerValues))
SETTINGS_TARGET = "planner_settings"


def setting_value_name(field: str) -> str:
    """The name of this value for the undo rule of the history."""
    return f"planner.setting:{field}"


# --- Reading --------------------------------------------------------------------------------------


def answer_spare(session: Session, asked: SpareAsked) -> None:
    """The spools hold prints outside the plan by the present setting, and a planned print by the
    one of its plan."""
    settings = read_settings(session)
    asked.spare = SpareWanted(
        now=_spare(settings.extra_percent, settings.extra_g),
        of_plan=_spare_of_plans(session, asked.planned_run_ids),
    )


def _spare_of_plans(
    session: Session, planned_run_ids: Collection[UUID]
) -> dict[UUID, SpareFilament]:
    """By the last accepted plan in which each of these prints still had to start: that one made its
    reservation. A later plan only lists it as started."""
    if not planned_run_ids:
        return {}

    rows = session.execute(
        select(PlanRunRow.run_id, PlanRow.settings)
        .join(PlanRow, PlanRow.id == PlanRunRow.plan_id)
        .where(
            PlanRunRow.run_id.in_(planned_run_ids),
            PlanRunRow.place.is_not(None),
            PlanRunRow.had_started.is_(False),
            PlanRow.number.is_not(None),
            PlanRow.state != PlanState.UNDONE,
        )
        .order_by(PlanRow.number)
    )

    # The last one of each print counts.
    return {
        run_id: _spare(Decimal(stored["extra_percent"]), Decimal(stored["extra_g"]))
        for run_id, stored in rows
    }


def _spare(extra_percent: Decimal, extra_g: Decimal) -> SpareFilament:
    return SpareFilament(1 + extra_percent / 100, extra_g)


def get_preferences(session: Session) -> PlannerSettings:
    return settings_of(session, read_settings(session))


def read_settings(session: Session) -> SettingsRow:
    """For reading only: without a lock, and with the defaults when nothing is stored yet."""
    row = session.get(SettingsRow, SETTINGS_ID, populate_existing=True)

    # Not added to the session: only the defaults are wanted.
    return row or SettingsRow(**_column_defaults(), hour_sources={})


def lock_settings(session: Session) -> SettingsRow:
    """The row, made with its defaults when missing, and locked until the transaction ends."""
    session.execute(insert(SettingsRow).values(id=SETTINGS_ID).on_conflict_do_nothing())

    return session.scalars(
        select(SettingsRow).with_for_update().execution_options(populate_existing=True)
    ).one()


def settings_of(session: Session, row: SettingsRow) -> PlannerSettings:
    old_after_days = spools.get_preferences(session).weight_old_after_days

    return PlannerSettings(
        weekday_hours=read_lines(row.weekday_hours),
        weekend_hours=read_lines(row.weekend_hours),
        sleep_hours=HourLine(row.sleep_from, row.sleep_until),
        prints_may_run_overnight=row.prints_may_run_overnight,
        avoid_night_ends=row.avoid_night_ends,
        fewer_loads=row.fewer_loads,
        avoid_leftovers=row.avoid_leftovers,
        finish_later_s=row.finish_later_s,
        swap_time_s=row.swap_time_s,
        extra_percent=row.extra_percent,
        extra_g=row.extra_g,
        weigh_old_after_days=old_after_days,
        version=row.version,
        hours_owner=owner_of(row.hour_sources),
        updated_at=row.updated_at if row.updated_by else None,
        updated_by=ActorType(row.updated_by) if row.updated_by else None,
    )


def leftovers_go_first(session: Session, made_with_version: int | None) -> bool:
    """Whether "Avoid small leftovers" goes before the order and spools of the accepted plan
    (D5, "Order of what counts"). It is the engine's ``Rules.leftovers_first``.

    Only when the owner switched it on after that plan was made. ``made_with_version`` is the
    ``PlannerSettings.version`` that the accepted plan was made with; None: there is no such plan.
    """
    switched_on_in = read_settings(session).avoid_leftovers_since_version

    if switched_on_in is None or made_with_version is None:
        return False

    return switched_on_in > made_with_version


def _column_defaults() -> dict[str, Any]:
    return {
        column.name: column.default.arg
        for column in SettingsRow.__table__.columns
        if column.default is not None and column.default.is_scalar
    }


def read_lines(stored: list[dict[str, str]] | None) -> tuple[HourLine, ...] | None:
    return None if stored is None else tuple(HourLine(**line) for line in stored)


def stored_value(value: Any) -> Any:
    """A setting as JSON, as the history keeps it."""
    if isinstance(value, HourLine):
        return asdict(value)

    if isinstance(value, tuple):
        return [asdict(line) for line in value]

    if isinstance(value, Decimal):
        return format_decimal(value)

    return value


def read_value(field: str, stored: Any) -> Any:
    if field == history_text.SLEEP_HOURS:
        return HourLine(**stored)

    if field in history_text.SWAP_HOURS:
        return read_lines(stored)

    if field in ("extra_percent", "extra_g"):
        return Decimal(stored)

    return stored


def normalised(values: PlannerValues) -> PlannerValues:
    """Once any swap hours exist, the whole week is set: the other days have none, not unknown."""
    if not values.weekday_hours and not values.weekend_hours:
        return replace(values, weekday_hours=None, weekend_hours=None)

    return replace(
        values,
        weekday_hours=values.weekday_hours or (),
        weekend_hours=values.weekend_hours or (),
    )


# --- Where the hours came from --------------------------------------------------------------------

OWN_HOURS = "owner"


def sample_source(removals: int) -> str:
    """Sample hours that were loaded after the demo data had been removed this many times."""
    return f"sample:{removals}"


def is_removed_sample(source: str | None, row: SettingsRow) -> bool:
    """Whether these were sample hours of demo data that is gone, also when it was loaded again."""
    return source not in (None, OWN_HOURS, sample_source(row.sample_removals))


def owner_of(hour_sources: Mapping[str, str]) -> HoursOwner | None:
    """One group that the owner saved makes all hours the owner's."""
    if OWN_HOURS in hour_sources.values():
        return HoursOwner.OWNER

    return HoursOwner.DEMO if hour_sources else None


def count_removal(session: Session, row: SettingsRow) -> None:
    """Notes that the demo data was removed.

    Not a new version: no value of the record differs, so an open page can still save.
    """
    session.execute(
        update(SettingsRow)
        .values(
            sample_removals=SettingsRow.sample_removals + 1,
            updated_at=SettingsRow.updated_at,
        )
        .execution_options(synchronize_session=False)
    )
    session.refresh(row)


# --- Saving the settings --------------------------------------------------------------------------


def save_preferences(
    session: Session, actor: Actor, wanted: PlannerValues, *, version: int
) -> UUID | None:
    """One save, one history entry. None when nothing differs.

    ``version`` is the one that was read: an older one is refused with the present values.
    """
    row = lock_settings(session)
    current = settings_of(session, row)

    if version != row.version:
        raise _changed_elsewhere(current)

    wanted = normalised(wanted)
    check_values(wanted, before=current, dates=current_dates(session), today=today(session))
    changed = [f for f in VALUE_FIELDS if getattr(wanted, f) != getattr(current, f)]

    if not changed:
        return None

    sources_before = dict(row.hour_sources)
    own_now = {field: OWN_HOURS for field in changed if field in HOUR_FIELDS}
    leftovers_since = row.avoid_leftovers_since_version

    if wanted.avoid_leftovers and not current.avoid_leftovers:
        # The version that this save makes.
        leftovers_since = row.version + 1

    write_values(
        session,
        row,
        actor,
        wanted,
        {**sources_before, **own_now},
        leftovers_since=leftovers_since,
    )

    # A group without hours that becomes "set, none" reads the same, so it gets no line.
    visible = [
        field
        for field in changed
        if not (field in history_text.SWAP_HOURS and not getattr(current, field))
        or getattr(wanted, field)
    ]
    names = [setting_value_name(field) for field in changed]

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="settings.changed",
            target_type=SETTINGS_TARGET,
            target_id=None,
            sentence=history_text.settings_sentence(wanted, visible),
            detail=history_text.settings_detail(current, wanted, visible),
            changes={
                field: change(
                    stored_value(getattr(current, field)),
                    stored_value(getattr(wanted, field)),
                    history_text.unit_of(field),
                )
                for field in changed
            },
            facts={
                "before": {f: stored_value(getattr(current, f)) for f in changed},
                "after": {f: stored_value(getattr(wanted, f)) for f in changed},
                "hour_sources_before": sources_before,
                "removals": row.sample_removals,
                # Goes with "on", whether that was before this save or after it: an undo brings it
                # back, and never counts as switching it on.
                "avoid_leftovers_since_version": leftovers_since,
            },
            undo=UndoRule(possible=True, depends_on=tuple(names)),
            ends_undo=dict.fromkeys(names, CHANGED_SINCE),
        ),
    )


def write_values(
    session: Session,
    row: SettingsRow,
    actor: Actor,
    values: PlannerValues,
    hour_sources: Mapping[str, str],
    *,
    leftovers_since: int | None = None,
) -> None:
    """Stores checked values in the locked row, and the weighing age with the spools.

    ``leftovers_since`` is only used when this switches "Avoid small leftovers" on: the version in
    which the owner did that.
    """
    preferences = spools.get_preferences(session)

    if preferences.weight_old_after_days != values.weigh_old_after_days:
        wanted = replace(preferences, weight_old_after_days=values.weigh_old_after_days)
        spools.update_preferences(session, actor, wanted)

    row.weekday_hours = stored_value(values.weekday_hours)
    row.weekend_hours = stored_value(values.weekend_hours)
    row.sleep_from = values.sleep_hours.start
    row.sleep_until = values.sleep_hours.end
    row.prints_may_run_overnight = values.prints_may_run_overnight
    row.avoid_night_ends = values.avoid_night_ends
    row.fewer_loads = values.fewer_loads

    if not values.avoid_leftovers:
        row.avoid_leftovers_since_version = None
    elif not row.avoid_leftovers:
        row.avoid_leftovers_since_version = leftovers_since

    row.avoid_leftovers = values.avoid_leftovers
    row.finish_later_s = values.finish_later_s
    row.swap_time_s = values.swap_time_s
    row.extra_percent = values.extra_percent
    row.extra_g = values.extra_g
    row.hour_sources = dict(hour_sources)
    row.updated_by = actor.type
    # Also when only the weighing age changed, so that another device notices the new version.
    flag_modified(row, "updated_by")
    session.flush()


def _changed_elsewhere(current: PlannerSettings) -> ChangedElsewhereError:
    error = ChangedElsewhereError(current.version)
    error.context.update(
        changed_by=current.updated_by,
        changed_at=current.updated_at.isoformat() if current.updated_at else None,
        current={f: stored_value(getattr(current, f)) for f in VALUE_FIELDS},
    )

    return error
