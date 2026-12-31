"""Public functions of the planner module. Other modules call these, never the tables.

Without a schedule: what a model needs, and whether the spools there are can print one copy of it.
The rule itself is in ``material_check``; here is what it goes by, read once for all models.

The planning list (``items``, ``uses``, ``stopping``, ``plate_removal``) and the first moment a
print could start (``first_moment``): nothing is calculated or reserved yet.

Also the owner's hours, dates, planning and filament values (``preferences``), the sample hours
and plan of the demo data (``demo_removal``, ``demo_plan``) and undoing those (``undoing``).
"""

import time
from collections.abc import Sequence
from dataclasses import fields
from functools import cached_property
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    ActivityEvent,
    Actor,
    UndoRule,
    Wording,
)
from filamentry.activity.sentences import change
from filamentry.core.ids import new_id
from filamentry.planner import history_text, preferences, stored_dates
from filamentry.planner.contracts import (
    DateKind,
    DateValues,
    MaterialVerdict,
    ModelNeeds,
    PlannerDate,
)
from filamentry.planner.demo_plan import (
    count_plans,
    load_sample_plan,
    lock_for_removal,
    remove_demo_plans,
    remove_sample_plan,
)
from filamentry.planner.demo_removal import (
    count_demo,
    load_sample_hours,
    remove_sample_hours,
)
from filamentry.planner.engine.meter import Meter
from filamentry.planner.first_moment import first_moment
from filamentry.planner.in_plan import (
    own_reservations,
    piece_facts,
    plan_facts,
    planned_revisions,
)
from filamentry.planner.items import add_item
from filamentry.planner.material_check import HeldPlate, judge, ran_out
from filamentry.planner.models import DateRow, SettingsRow
from filamentry.planner.needs import model_needs
from filamentry.planner.plate_removal import remove_plate
from filamentry.planner.preferences import get_preferences, leftovers_go_first, save_preferences
from filamentry.planner.print_check import check_print, other_filament
from filamentry.planner.setting_rules import refusal
from filamentry.planner.shelf import Shelf
from filamentry.planner.stopping import open_project_again, preview_stop, stop_project
from filamentry.planner.stored_dates import today
from filamentry.planner.undoing import preview_undo, undo
from filamentry.planner.uses import (
    are_planned,
    list_items,
    uses_of,
    were_planned_since,
)

__all__ = [
    "CHECK_ALL_WITHIN_S",
    "SpoolCheck",
    "add_dates",
    "add_item",
    "are_planned",
    "change_dates",
    "check_models",
    "check_needs",
    "check_print",
    "count_demo",
    "count_plans",
    "first_moment",
    "get_dates",
    "get_preferences",
    "leftovers_go_first",
    "list_dates",
    "list_items",
    "load_sample_hours",
    "load_sample_plan",
    "lock_for_removal",
    "model_needs",
    "open_project_again",
    "other_filament",
    "piece_facts",
    "plan_facts",
    "planned_revisions",
    "preview_stop",
    "preview_undo",
    "remove_dates",
    "remove_demo",
    "remove_plate",
    "remove_sample_hours",
    "remove_sample_plan",
    "save_preferences",
    "stop_project",
    "today",
    "undo",
    "uses_of",
    "were_planned_since",
]

# The page waits 15 s for an answer (D0). The rest of that is for reading and writing it.
CHECK_ALL_WITHIN_S = 10.0
# One hard model may not take the time of all others.
_LEAST_PER_MODEL_S = 1.0
# Only the clock ends a check.
_STEPS = 10**9


# --- The demo data --------------------------------------------------------------------------------


def remove_demo(session: Session) -> None:
    """The plans with a sample model in them, the projects of those models, and the sample hours and
    dates. The lock of the planner goes before that of the settings."""
    remove_demo_plans(session)
    remove_sample_hours(session)


# --- The check ------------------------------------------------------------------------------------


def check_models(
    session: Session, model_ids: Sequence[UUID], *, loaded_only: bool
) -> dict[UUID, MaterialVerdict]:
    """Whether one copy of each model can be printed with what is free on the spools now. What the
    accepted plan reserved for a model counts as free for that model."""
    needs = list(model_needs(session, model_ids).values())
    check = SpoolCheck(session, keeps_reservations=True)

    return {verdict.model_id: verdict for verdict in check.verdicts(needs, loaded_only=loaded_only)}


def check_needs(
    session: Session, needs: Sequence[ModelNeeds], *, loaded_only: bool
) -> list[MaterialVerdict]:
    """For a request with one question. Others keep one ``SpoolCheck`` for all of them."""
    return SpoolCheck(session).verdicts(needs, loaded_only=loaded_only)


class SpoolCheck:
    """Checks models against the spools, for all questions of one request.

    The spools are read once, and the time limit is for everything together: it starts when this
    is made. When it is up, only the models that were not done yet can't be told.
    """

    def __init__(self, session: Session, *, keeps_reservations: bool = False) -> None:
        """``keeps_reservations``: a plate in the accepted plan uses its own. Not for a question
        about something new, such as another copy of the same plate."""
        self._session = session
        self._keeps_reservations = keeps_reservations
        self._stop_at = time.monotonic() + CHECK_ALL_WITHIN_S

    @cached_property
    def _shelf(self) -> Shelf:
        return Shelf(self._session)

    @cached_property
    def _held(self) -> dict[UUID, tuple[HeldPlate, ...]]:
        if not self._keeps_reservations:
            return {}

        return own_reservations(self._session, self._shelf.extra)

    def verdicts(self, needs: Sequence[ModelNeeds], *, loaded_only: bool) -> list[MaterialVerdict]:
        """One verdict per question, in the same order.

        Every question is about these spools alone: what one model takes isn't kept from the next.
        """
        if not needs:
            return []

        left_s = max(self._stop_at - time.monotonic(), 0)
        per_model_s = max(left_s / len(needs), _LEAST_PER_MODEL_S)
        verdicts: dict[int, MaterialVerdict] = {}

        # The small ones first, so that a hard one never keeps them waiting.
        for index in sorted(range(len(needs)), key=lambda one: len(needs[one].plates)):
            asked = needs[index]
            now = time.monotonic()

            if now >= self._stop_at:
                verdicts[index] = ran_out(asked)
                continue

            stop_at = min(now + per_model_s, self._stop_at)
            meter = Meter(_STEPS, clock=time.monotonic, stop_at=stop_at)
            held = self._held.get(asked.model_id, ())
            on_hand = self._shelf.on_hand(
                for_sample=asked.is_demo,
                loaded_only=loaded_only,
                own_runs=frozenset(
                    one.too_little_for for one in held if one.too_little_for is not None
                ),
            )
            verdicts[index] = judge(asked, on_hand, meter, held=held)

        return [verdicts[index] for index in range(len(needs))]


# --- Dates ----------------------------------------------------------------------------------------


def list_dates(session: Session) -> list[PlannerDate]:
    """Without the past ones, sorted by start."""
    return stored_dates.current_dates(session)


def get_dates(session: Session, date_id: UUID) -> PlannerDate:
    return stored_dates.date_of(stored_dates.date_row(session, date_id))


def add_dates(session: Session, actor: Actor, wanted: DateValues) -> tuple[UUID, UUID]:
    """The new dates and the history entry."""
    settings = preferences.lock_settings(session)
    _check_dates(session, settings, wanted, current=None)

    row = DateRow(id=new_id())
    stored_dates.write_date(row, wanted, is_demo=False)
    session.add(row)
    session.flush()
    added = stored_dates.date_of(row)

    event_id = _record_dates(
        session,
        actor,
        action="dates.added",
        date_id=row.id,
        sentence=history_text.dates_sentence(added),
        before=None,
        after=added,
        removals=settings.sample_removals,
    )

    return row.id, event_id


def change_dates(
    session: Session, actor: Actor, date_id: UUID, wanted: DateValues, *, version: int
) -> UUID | None:
    """None when nothing differs. Dates the owner changes are the owner's."""
    settings = preferences.lock_settings(session)
    row = stored_dates.date_row(session, date_id)
    row.check_version(version)
    before = stored_dates.date_of(row)

    if all(getattr(wanted, f.name) == getattr(before, f.name) for f in fields(DateValues)):
        return None

    _check_dates(session, settings, wanted, current=before)
    stored_dates.write_date(row, wanted, is_demo=False)
    session.flush()

    return _record_dates(
        session,
        actor,
        action="dates.changed",
        date_id=date_id,
        sentence=history_text.dates_changed_sentence("Changed"),
        before=before,
        after=stored_dates.date_of(row),
        removals=settings.sample_removals,
    )


def remove_dates(session: Session, actor: Actor, date_id: UUID) -> UUID:
    settings = preferences.lock_settings(session)
    row = stored_dates.date_row(session, date_id)
    before = stored_dates.date_of(row)
    session.delete(row)
    session.flush()

    return _record_dates(
        session,
        actor,
        action="dates.removed",
        date_id=date_id,
        sentence=history_text.dates_changed_sentence("Removed"),
        before=before,
        after=None,
        removals=settings.sample_removals,
    )


def _record_dates(
    session: Session,
    actor: Actor,
    *,
    action: str,
    date_id: UUID,
    sentence: Wording,
    before: PlannerDate | None,
    after: PlannerDate | None,
    removals: int,
) -> UUID:
    name = stored_dates.date_value_name(date_id)
    shown = after or before
    assert shown is not None  # noqa: S101 - dates are added, changed or removed

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type=stored_dates.DATE_TARGET,
            target_id=date_id,
            sentence=sentence,
            detail=history_text.dates_detail(shown),
            changes={
                "dates": change(
                    stored_dates.stored_date(before) if before else None,
                    stored_dates.stored_date(after) if after else None,
                )
            },
            facts={
                "before": stored_dates.stored_date(before) if before else None,
                "after": stored_dates.stored_date(after) if after else None,
                "removals": removals,
            },
            undo=UndoRule(possible=True, depends_on=(name,)),
            ends_undo={name: CHANGED_SINCE},
        ),
    )


def _check_dates(
    session: Session, settings: SettingsRow, wanted: DateValues, current: PlannerDate | None
) -> None:
    """``current`` is what is stored when these dates are changed."""
    values = preferences.settings_of(session, settings)
    stored_dates.check_fits(session, values, wanted, current.id if current else None)
    now_day = stored_dates.today(session)

    if current is not None and stored_dates.has_started(session, current):
        keeps_start = (wanted.kind, wanted.first_day) == (current.kind, current.first_day)

        # For days away the start has a time too; at home the time is the one of every day.
        if current.kind is DateKind.AWAY:
            keeps_start = keeps_start and wanted.from_time == current.from_time

        if not keeps_start:
            raise refusal(
                "start_cannot_change",
                "These dates have started: only the end changes.",
                "first_day",
            )
    elif wanted.first_day < now_day:
        raise refusal("date_in_past", "Start today at the earliest.", "first_day")

    if wanted.last_day < now_day:
        raise refusal("date_in_past", "End today at the earliest.", "last_day")

    # 29 February has no day a year later.
    day = 28 if (now_day.month, now_day.day) == (2, 29) else now_day.day

    if wanted.last_day > now_day.replace(year=now_day.year + 1, day=day):
        raise refusal("date_too_far", "Choose dates up to 1 year ahead.", "last_day")
