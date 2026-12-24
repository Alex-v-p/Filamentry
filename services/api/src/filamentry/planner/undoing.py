"""Undoing a save of the hours, settings or dates, and putting it back (D9, "Undo").

A preview works out the same change as the undo and stores nothing.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    ActivityEntry,
    ActivityEvent,
    Actor,
    Wording,
)
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.planner import history_text, preferences
from filamentry.planner.contracts import (
    DateKind,
    DateValues,
    HourLine,
    HoursOwner,
    PlannerUndo,
    PlannerValues,
)
from filamentry.planner.models import DateRow, SettingsRow


@dataclass(frozen=True)
class _Step:
    entry: ActivityEntry  # the one the chain of undos started with
    is_undo: bool  # False: putting back


@dataclass(frozen=True)
class _Plan:
    """What an undo would do. ``apply`` does it."""

    apply: Callable[[Actor], None]
    detail: Wording
    changes: dict[str, Any]
    sample_hours_removed: bool = False


def preview_undo(session: Session, event_id: UUID) -> PlannerUndo:
    """What undoing this entry would do, or the refusal. Writes nothing."""
    _, plan = _plan(session, event_id)

    return PlannerUndo(event_id=None, sample_hours_removed=plan.sample_hours_removed)


def undo(session: Session, actor: Actor, event_id: UUID) -> PlannerUndo:
    """Undoes an entry of the planner. Undoing an undo puts it back.

    Raises ConflictError: ``already_undone``, ``cannot_be_undone`` with the reason, or
    ``not_undone_here`` for an entry of another module.
    """
    step, plan = _plan(session, event_id)
    plan.apply(actor)
    words = activity.undo_text(session, event_id, change=plan.detail)
    entry = step.entry
    subject = "dates" if entry.target_type == preferences.DATE_TARGET else "settings"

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
            undoes_event_id=event_id,
        ),
    )

    return PlannerUndo(event_id=recorded, sample_hours_removed=plan.sample_hours_removed)


def _plan(session: Session, event_id: UUID) -> tuple[_Step, _Plan]:
    # The same lock order as a save: the settings row first.
    row = preferences.lock_settings(session)
    entry = activity.require_undoable(session, event_id)
    is_undo = True

    while entry.undoes_event_id is not None:
        entry = activity.get_event(session, entry.undoes_event_id)
        is_undo = not is_undo

    step = _Step(entry, is_undo)

    if entry.action == "settings.changed":
        return step, _settings_plan(session, row, step)

    if entry.action in ("dates.added", "dates.changed", "dates.removed"):
        return step, _dates_plan(session, row, step)

    raise ConflictError("This can't be undone here.", code="not_undone_here")


def _refusal(reason: str = CHANGED_SINCE) -> ConflictError:
    return ConflictError(
        "This can't be undone any more, because it was changed since.",
        code="cannot_be_undone",
        context={"reason": reason},
    )


# --- Settings -------------------------------------------------------------------------------------


def _settings_plan(session: Session, row: SettingsRow, step: _Step) -> _Plan:
    facts = step.entry.facts
    current = preferences.settings_of(session, row)
    before = facts["before"]
    after = facts["after"]
    source, target = (after, before) if step.is_undo else (before, after)
    was_sample = facts["owner_before"] == HoursOwner.DEMO
    sample_is_gone = was_sample and row.sample_removals != facts["removals"]

    for field, expected in source.items():
        now = preferences.stored_value(getattr(current, field))
        # Sample hours that the removal took away count as still there.
        removed = sample_is_gone and now is None and expected == facts["hours_before"].get(field)

        if now != expected and not removed:
            raise _refusal()

    wanted: PlannerValues = replace(
        current,
        **{field: preferences.read_value(field, value) for field, value in target.items()},
    )
    owner = current.hours_owner
    changes_hours = any(field in preferences.HOUR_FIELDS for field in target)

    if changes_hours and not step.is_undo:
        owner = HoursOwner.OWNER

    if changes_hours and step.is_undo:
        wanted, owner = _hours_before(wanted, facts, sample_is_gone)

    wanted = preferences.normalised(wanted)

    try:
        preferences.check_values(session, wanted, before=None)
    except InvalidInputError as error:
        # For example hours that now lie in other sleep hours.
        raise _refusal() from error

    changed = [
        field
        for field in preferences.VALUE_FIELDS
        if getattr(wanted, field) != getattr(current, field)
    ]

    return _Plan(
        apply=lambda actor: preferences.write_values(session, row, actor, wanted, owner),
        detail=history_text.settings_detail(current, wanted, changed) if changed else "No change.",
        changes={
            field: change(
                preferences.stored_value(getattr(current, field)),
                preferences.stored_value(getattr(wanted, field)),
                history_text.unit_of(field),
            )
            for field in changed
        },
        sample_hours_removed=step.is_undo and changes_hours and sample_is_gone,
    )


def _hours_before(
    wanted: PlannerValues, facts: dict[str, Any], sample_is_gone: bool
) -> tuple[PlannerValues, HoursOwner | None]:
    """The hours and their owner after undoing a save of hours.

    The earlier owner comes back only when all hours are as they were then: hours the owner saved
    later stay the owner's. Sample hours of a removed demo become "not set".
    """
    earlier = {
        field: preferences.read_value(field, value) if value is not None else None
        for field, value in facts["hours_before"].items()
    }
    owner_before = facts["owner_before"] and HoursOwner(facts["owner_before"])

    if sample_is_gone:
        removed: dict[str, Any] = {
            field: None
            for field in history_text.SWAP_HOURS
            if getattr(wanted, field) == earlier[field]
        }
        wanted = replace(wanted, **removed)
        earlier.update(dict.fromkeys(history_text.SWAP_HOURS))
        owner_before = None

    wanted = preferences.normalised(wanted)
    is_as_before = all(getattr(wanted, field) == value for field, value in earlier.items())

    return wanted, owner_before if is_as_before else HoursOwner.OWNER


# --- Dates ----------------------------------------------------------------------------------------


def _read_date(stored: dict[str, Any]) -> DateValues:
    return DateValues(
        kind=DateKind(stored["kind"]),
        first_day=date.fromisoformat(stored["first_day"]),
        from_time=stored["from_time"],
        last_day=date.fromisoformat(stored["last_day"]),
        until_time=stored["until_time"],
    )


def _dates_plan(session: Session, settings: SettingsRow, step: _Step) -> _Plan:
    facts = step.entry.facts
    date_id = step.entry.target_id
    assert date_id is not None  # noqa: S101 - an entry about dates names them
    before, after = facts["before"], facts["after"]
    source, target = (after, before) if step.is_undo else (before, after)
    row = session.get(DateRow, date_id, populate_existing=True)
    now = None if row is None else preferences.stored_date(preferences.date_of(row))
    removed_since = settings.sample_removals != facts["removals"]
    # Sample dates that the removal took away count as still there.
    removed = removed_since and now is None and source is not None and source["is_demo"]

    if now != source and not removed:
        raise _refusal()

    if removed_since and target is not None and target["is_demo"]:
        target = None

    wanted = None if target is None else _read_date(target)

    if wanted is not None:
        sleep = HourLine(settings.sleep_from, settings.sleep_until)

        try:
            preferences.check_date_shape(sleep, wanted)
            preferences.check_free_days(session, wanted, date_id)
        except InvalidInputError as error:
            raise _refusal() from error

    def apply(_: Actor) -> None:
        if wanted is None:
            if row is not None:
                session.delete(row)
        else:
            assert target is not None  # noqa: S101 - wanted was read from it
            kept = row or DateRow(id=date_id)
            preferences.write_date(kept, wanted, is_demo=target["is_demo"])
            session.add(kept)

        session.flush()

    return _Plan(
        apply=apply,
        detail="Removed." if wanted is None else history_text.dates_detail(wanted),
        changes={"dates": change(now, target)},
    )
