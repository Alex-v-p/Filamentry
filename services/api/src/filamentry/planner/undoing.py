"""Undoing a save of the hours, settings or dates, or a removed plate, and putting it back
(D9, "Undo").

A preview works out the same change as the undo and stores nothing.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    OWNER,
    ActivityEntry,
    ActivityEvent,
    Actor,
)
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry
from filamentry.planner import (
    history_text,
    marks,
    plan_store,
    plan_undoing,
    preferences,
    stored_dates,
)
from filamentry.planner.builds import undoing as builds_undoing
from filamentry.planner.contracts import (
    DateKind,
    HoursOwner,
    PlannerUndo,
    PlannerValues,
    UndoObstacle,
)
from filamentry.planner.history_text import SWAP_HOURS
from filamentry.planner.models import DateRow, SettingsRow
from filamentry.planner.plate_removal import (
    check_removable,
    find_plate,
    plate_changes,
    plate_detail,
    write_removed,
)
from filamentry.planner.projects import PROJECT, find_project, lock_project
from filamentry.planner.setting_rules import check_values, has_swap_hours

_ABOUT_SETTINGS = ("settings.changed",)
_ABOUT_DATES = ("dates.added", "dates.changed", "dates.removed")
_ABOUT_PLATES = ("project.plate_removed",)


def register(registry: UndoRegistry) -> None:
    """The entries of this module that the history can undo (``core/undo.py``)."""
    registry.add(
        (*_ABOUT_SETTINGS, *_ABOUT_DATES),
        UndoHandler(
            preview=lambda session, event_id: _effect(preview_undo(session, event_id)),
            undo=lambda session, actor, event_id: _effect(undo(session, actor, event_id)),
            newer_detail=_newer_detail,
        ),
    )
    registry.add(
        _ABOUT_PLATES,
        UndoHandler(
            preview=lambda session, event_id: _effect(preview_undo(session, event_id)),
            undo=lambda session, actor, event_id: _effect(undo(session, actor, event_id)),
        ),
    )
    registry.add(
        (*builds_undoing.ACTIONS, *marks.MARKS),
        UndoHandler(
            preview=lambda session, event_id: _short_effect(preview_undo(session, event_id)),
            undo=lambda session, actor, event_id: _short_effect(undo(session, actor, event_id)),
        ),
    )


def _short_effect(done: PlannerUndo) -> UndoEffect:
    return UndoEffect(done.event_id, done.changes, {"detail": done.detail} if done.detail else {})


def _newer_detail(newer_changes: Mapping[str, Any]) -> str:
    """The values that were changed since, as they are now. They are kept as JSON."""
    if "dates" in newer_changes:
        return _dates_line(newer_changes["dates"]["to"])

    return " ".join(
        history_text.setting_line(
            name,
            preferences.read_value(name, values["from"]),
            preferences.read_value(name, values["to"]),
            is_named=True,
        )
        for name, values in newer_changes.items()
    )


def _dates_line(stored: dict[str, Any] | None) -> str:
    if stored is None:
        return "Removed."

    return history_text.dates_detail(stored_dates.read_date(stored))


def _effect(done: PlannerUndo) -> UndoEffect:
    return UndoEffect(
        event_id=done.event_id,
        changes=done.changes,
        facts={
            "detail": done.detail,
            "sample_hours_removed": done.sample_hours_removed,
            "sample_dates_removed": done.sample_dates_removed,
        },
    )


@dataclass(frozen=True)
class _Step:
    root: ActivityEntry  # the save that the chain of undos started with
    undone: ActivityEntry  # the entry that is undone now: the save itself, or an undo
    is_undo: bool  # False: putting back


@dataclass(frozen=True)
class _Plan:
    """What an undo would do. ``apply`` does it."""

    apply: Callable[[Actor], None]
    detail: str
    changes: dict[str, Any]
    # For undoing this undo.
    facts: dict[str, Any] = field(default_factory=dict)
    sample_hours_removed: bool = False
    sample_dates_removed: bool = False

    def result(self, event_id: UUID | None) -> PlannerUndo:
        return PlannerUndo(
            event_id=event_id,
            changes=self.changes,
            detail=self.detail,
            sample_hours_removed=self.sample_hours_removed,
            sample_dates_removed=self.sample_dates_removed,
        )


def preview_undo(session: Session, event_id: UUID) -> PlannerUndo:
    """What undoing this entry would do, or the refusal.

    Writes nothing, and leaves the settings unlocked: a save never waits for it.
    """
    if plan_undoing.is_about_a_plan(session, event_id):
        return plan_undoing.preview_undo_accepting(session, event_id)

    action = _first_action(session, event_id)

    if action in builds_undoing.ACTIONS:
        return builds_undoing.preview_undo(session, OWNER, event_id)

    if not _is_undone_here(action):
        return _preview_mark(session, event_id)

    _, plan = _plan(session, preferences.read_settings(session), event_id, will_apply=False)

    return plan.result(None)


def undo(session: Session, actor: Actor, event_id: UUID) -> PlannerUndo:
    """Undoes an entry of the planner. Undoing an undo puts it back.

    Raises ConflictError: ``already_undone``, ``cannot_be_undone`` with the reason, or
    ``not_undone_here`` for an entry of another module.
    """
    if plan_undoing.is_about_a_plan(session, event_id):
        return plan_undoing.undo_accepting(session, actor, event_id)

    action = _first_action(session, event_id)

    if action in builds_undoing.ACTIONS:
        return builds_undoing.undo(session, actor, event_id)

    if not _is_undone_here(action):
        return _undo_mark(session, actor, event_id)

    # The planner's own lock before the settings row, as accepting takes them. A save only takes
    # the settings row.
    plan_store.lock_planner(session)
    step, plan = _plan(session, preferences.lock_settings(session), event_id, will_apply=True)
    plan.apply(actor)
    words = activity.undo_text(session, event_id, change=plan.detail)
    entry = step.root

    if entry.target_type == PROJECT:
        subject = "project.plate_removal"
    else:
        subject = "dates" if entry.target_type == stored_dates.DATE_TARGET else "settings"

    recorded = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=f"{subject}.{'undone' if step.is_undo else 'put_back'}",
            target_type=entry.target_type,
            target_id=entry.target_id,
            sentence=words.sentence,
            detail=words.detail,
            changes=plan.changes,
            facts=plan.facts,
            undoes_event_id=event_id,
        ),
    )

    return plan.result(recorded)


def _first_action(session: Session, event_id: UUID) -> str:
    """The kind of entry that a chain of undos started with."""
    entry = activity.get_event(session, event_id)

    while entry.undoes_event_id is not None:
        entry = activity.get_event(session, entry.undoes_event_id)

    return entry.action


def _is_undone_here(action: str) -> bool:
    return action in (*_ABOUT_SETTINGS, *_ABOUT_DATES, *_ABOUT_PLATES)


def _undo_mark(session: Session, actor: Actor, event_id: UUID) -> PlannerUndo:
    recorded = marks.undo_mark(session, actor, event_id)

    if recorded is None:
        raise ConflictError("This can't be undone here.", code="not_undone_here")

    return PlannerUndo(event_id=recorded, changes={}, detail="")


def _preview_mark(session: Session, event_id: UUID) -> PlannerUndo:
    """The undo itself, taken back again."""
    tried = session.begin_nested()

    try:
        _undo_mark(session, OWNER, event_id)
    finally:
        tried.rollback()

    return PlannerUndo(event_id=None, changes={}, detail="")


def _plan(
    session: Session, row: SettingsRow, event_id: UUID, *, will_apply: bool
) -> tuple[_Step, _Plan]:
    undone = entry = activity.require_undoable(session, event_id)
    is_undo = True

    while entry.undoes_event_id is not None:
        entry = activity.get_event(session, entry.undoes_event_id)
        is_undo = not is_undo

    step = _Step(entry, undone, is_undo)

    if entry.action in _ABOUT_SETTINGS:
        return step, _settings_plan(session, row, step)

    if entry.action in _ABOUT_DATES:
        return step, _dates_plan(session, row, step)

    if entry.action == "project.plate_removed":
        return step, _plate_plan(session, step, will_apply=will_apply)

    raise ConflictError("This can't be undone here.", code="not_undone_here")


def _changed_refusal() -> ConflictError:
    return ConflictError(
        "This can't be undone any more, because it was changed since.",
        code="cannot_be_undone",
        context={"reason": CHANGED_SINCE},
    )


def _obstacle_refusal(error: InvalidInputError) -> ConflictError:
    """The hours would break a rule of the settings: says which one, with what the page names."""
    broken = error.context
    facts: dict[str, Any] = {}
    shares_day_at_home = error.code == "dates_overlap" and broken["kind"] == DateKind.HOME

    if error.code == "last_hours_removed":
        obstacle = UndoObstacle.NO_SWAP_TIME_LEFT
    elif error.code in ("asleep_at_start", "asleep_at_end"):
        obstacle = UndoObstacle.IN_SLEEP_HOURS
    elif error.code == "sleep_over_hours":
        obstacle = UndoObstacle.SWAP_HOURS_IN_SLEEP
        facts["day"] = broken["day"]
    elif error.code == "sleep_over_dates" or shares_day_at_home:
        obstacle = UndoObstacle.OVERLAPS_DAY_AT_HOME
        facts["date"] = broken["first_day"]
    elif error.code == "hours_overlap" and broken["other"] == "dates":
        obstacle = UndoObstacle.OVERLAPS_DAY_AT_HOME
        facts["date"] = broken["date"]
    elif error.code in ("hours_overlap", "dates_overlap"):
        obstacle = UndoObstacle.OVERLAPS_OTHER_HOURS
    else:
        # Stored values passed these rules once, so D9 has no words for any other one.
        raise error

    return ConflictError(
        "This can't be undone.",
        code="cannot_be_undone",
        context={"reason": obstacle, **facts},
    )


# --- Settings -------------------------------------------------------------------------------------


@dataclass
class _Hours:
    """The hour fields that an undo works out: their values and where these came from."""

    values: dict[str, Any]
    sources: dict[str, str]
    # Sample hours that the entry itself never touched, but that go too because the demo is gone.
    # Putting back needs them: {"field": {"value": ..., "source": ...}}.
    cleared: dict[str, dict[str, Any]] = field(default_factory=dict)
    sample_removed: bool = False


def _settings_plan(session: Session, row: SettingsRow, step: _Step) -> _Plan:
    facts = step.root.facts
    current = preferences.settings_of(session, row)
    before, after = facts["before"], facts["after"]
    source, target = (after, before) if step.is_undo else (before, after)

    for name, expected in source.items():
        if not _is_still(
            row, step, name, preferences.stored_value(getattr(current, name)), expected
        ):
            raise _changed_refusal()

    if not any(name in preferences.HOUR_FIELDS for name in target):
        hours = _Hours({}, dict(row.hour_sources))
    elif step.is_undo:
        hours = _undone_hours(row, current, facts)
    else:
        hours = _put_back_hours(row, current, step, target)

    others = {name: preferences.read_value(name, value) for name, value in target.items()}
    wanted = preferences.normalised(replace(current, **{**others, **hours.values}))

    # Removed demo ranges cannot return. With part of that week still in use, those
    # days have no availability. Once the whole sample week is gone, forget only
    # these derived empty ranges. An owner's explicit [] has its own source.
    derived: dict[str, Any] = {}
    for name in SWAP_HOURS:
        if name in hours.sources:
            if getattr(wanted, name) is None:
                hours.sources.pop(name)
            continue

        origin = facts["hour_sources_before"].get(name)
        if has_swap_hours(wanted) and preferences.is_removed_sample(origin, row):
            derived[name] = ()
        elif not has_swap_hours(wanted) and getattr(wanted, name) == ():
            derived[name] = None

    if derived:
        wanted = replace(wanted, **derived)

    were_never_set = step.is_undo and all(
        name in before and before[name] is None for name in SWAP_HOURS
    )

    try:
        check_values(
            wanted,
            before=current,
            dates=stored_dates.current_dates(session),
            today=stored_dates.today(session),
            may_become_unset=were_never_set or hours.sample_removed,
            sleep_before_overlaps=True,
        )
    except InvalidInputError as error:
        raise _obstacle_refusal(error) from error

    changed = [
        name for name in preferences.VALUE_FIELDS if getattr(wanted, name) != getattr(current, name)
    ]

    return _Plan(
        apply=lambda actor: preferences.write_values(
            session,
            row,
            actor,
            wanted,
            hours.sources,
            leftovers_since=facts["avoid_leftovers_since_version"],
        ),
        detail=history_text.settings_detail(current, wanted, changed) if changed else "No change.",
        changes={
            name: change(
                preferences.stored_value(getattr(current, name)),
                preferences.stored_value(getattr(wanted, name)),
                history_text.unit_of(name),
            )
            for name in changed
        },
        facts={"cleared": hours.cleared},
        sample_hours_removed=hours.sample_removed,
    )


def _is_still(row: SettingsRow, step: _Step, name: str, now: Any, expected: Any) -> bool:
    """Whether a value is the one that this step takes away."""
    if now == expected:
        return True

    if name not in SWAP_HOURS or now:
        return False

    # A missing sample range can appear as empty while the other days remain in use.
    if not expected and name not in row.hour_sources:
        return True

    # Putting back: sample hours that left with the demo count as still there.
    return not step.is_undo and preferences.is_removed_sample(
        step.root.facts["hour_sources_before"].get(name), row
    )


def _undone_hours(row: SettingsRow, current: PlannerValues, facts: dict[str, Any]) -> _Hours:
    """The hours before the save, each with its earlier owner. Sample hours never come back after
    the demo was removed, and don't stay when none of the hours are the owner's any more."""
    hours = _Hours({}, dict(row.hour_sources))
    live_sample_then = preferences.sample_source(facts["removals"])

    for name, stored in facts["before"].items():
        if name not in preferences.HOUR_FIELDS:
            continue

        earlier = facts["hour_sources_before"].get(name)
        hours.values[name] = preferences.read_value(name, stored)
        hours.sources.pop(name, None)

        # Sample hours that were kept as the owner's when the demo left are just earlier hours.
        if earlier == live_sample_then and preferences.is_removed_sample(earlier, row):
            hours.values[name] = None
            hours.sample_removed = True
        elif earlier is not None:
            hours.sources[name] = earlier

    if preferences.owner_of(hours.sources) == HoursOwner.OWNER:
        return hours

    for name in SWAP_HOURS:
        origin = hours.sources.get(name)

        if origin is None or not preferences.is_removed_sample(origin, row):
            continue

        if name not in hours.values:
            value = preferences.stored_value(getattr(current, name))
            hours.cleared[name] = {"value": value, "source": origin}

        hours.values[name] = None
        hours.sources.pop(name)
        hours.sample_removed = True

    return hours


def _put_back_hours(
    row: SettingsRow, current: PlannerValues, step: _Step, target: dict[str, Any]
) -> _Hours:
    """The hours after the save, and those that the undo cleared besides, while still not set."""
    hours = _Hours({}, dict(row.hour_sources))

    for name, kept in step.undone.facts["cleared"].items():
        if not getattr(current, name) and name not in hours.sources:
            hours.values[name] = preferences.read_value(name, kept["value"])
            hours.sources[name] = kept["source"]

    for name, stored in target.items():
        if name in preferences.HOUR_FIELDS:
            hours.values[name] = preferences.read_value(name, stored)
            hours.sources[name] = preferences.OWN_HOURS

    return hours


# --- Dates ----------------------------------------------------------------------------------------


def _dates_plan(session: Session, settings: SettingsRow, step: _Step) -> _Plan:
    facts = step.root.facts
    date_id = step.root.target_id
    assert date_id is not None  # noqa: S101 - an entry about dates names them
    before, after = facts["before"], facts["after"]
    source, target = (after, before) if step.is_undo else (before, after)
    row = session.get(DateRow, date_id, populate_existing=True)
    now = None if row is None else stored_dates.stored_date(stored_dates.date_of(row))
    removed_since = settings.sample_removals != facts["removals"]
    # Sample dates that the removal took away count as still there.
    removed = removed_since and now is None and source is not None and source["is_demo"]

    if now != source and not removed:
        raise _changed_refusal()

    sample_is_gone = removed_since and target is not None and target["is_demo"]

    if sample_is_gone:
        target = None

    wanted = None if target is None else stored_dates.read_date(target)

    if wanted is not None:
        values = preferences.settings_of(session, settings)

        try:
            stored_dates.check_fits(session, values, wanted, date_id)
        except InvalidInputError as error:
            raise _obstacle_refusal(error) from error

    def apply(_: Actor) -> None:
        if wanted is None:
            if row is not None:
                session.delete(row)
        else:
            assert target is not None  # noqa: S101 - wanted was read from it
            kept = row or DateRow(id=date_id)
            stored_dates.write_date(kept, wanted, is_demo=target["is_demo"])
            session.add(kept)

        session.flush()

    return _Plan(
        apply=apply,
        detail=_dates_line(target),
        changes={"dates": change(now, target)},
        sample_dates_removed=sample_is_gone,
    )


# --- A removed plate ------------------------------------------------------------------------------


def _plate_plan(session: Session, step: _Step, *, will_apply: bool) -> _Plan:
    """Also while the project is stopped: the plate is back once that is opened again."""
    project_id = step.root.target_id
    assert project_id is not None  # noqa: S101 - an entry about a project names it
    plate_id = UUID(step.root.facts["plate_id"])
    project = (lock_project if will_apply else find_project)(session, project_id)
    row = find_plate(session, project_id, plate_id)

    if (
        row is None
        or row.is_removed != step.is_undo
        or row.copies != step.root.facts.get("copies", row.copies)
    ):
        raise _changed_refusal()

    if not step.is_undo:
        check_removable(session, project, plate_id)

    is_removed = not step.is_undo

    return _Plan(
        apply=lambda _: write_removed(session, project, row, is_removed=is_removed),
        detail=plate_detail(row, is_removed=is_removed),
        changes=plate_changes(row, is_removed=is_removed),
    )
