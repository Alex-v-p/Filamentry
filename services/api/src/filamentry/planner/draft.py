"""The one draft: what the owner changed since the accepted plan.

It holds a value per field, and only values that differ from the projects and the accepted plan.
What a plan stores in the projects when it is accepted is written by ``builds.applying``.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    ActivityEvent,
    Actor,
    LinkedItem,
    UndoRule,
)
from filamentry.activity.sentences import change as value_change
from filamentry.activity.sentences import counted
from filamentry.planner import plan_store
from filamentry.planner.builds import draft_rows, snapshots
from filamentry.planner.builds.applying import apply_changes, projects_of
from filamentry.planner.builds.changes_together import with_other_side
from filamentry.planner.builds.draft_checks import DraftChecks
from filamentry.planner.builds.draft_rows import READ, StoredChange
from filamentry.planner.builds.draft_words import DraftWords
from filamentry.planner.builds.links import Links
from filamentry.planner.builds.stored import find_project, item_of
from filamentry.planner.schemas_builds import DraftDiscarded, DraftEntryView, DraftView
from filamentry.planner.schemas_draft import (
    AfterChange,
    CopiesChange,
    DraftChange,
    FitCheckChange,
    PartsChange,
    RemovedChange,
    field_of,
)

DISCARDED = "draft.discarded"
# The name of the whole draft in the history, for Undo.
DRAFT_VALUE = "planner.draft"
# In what ``store_in_projects`` keeps for Undo: the fields that it took out of the draft.
_TAKEN = "taken_from_draft"


def read_draft(session: Session) -> DraftView:
    """The oldest change first. What is about a plate that started meanwhile isn't there."""
    changes = _present(session)
    words = DraftWords(session)

    return DraftView(
        version=draft_rows.version_of(session),
        count=sum(one.is_used for one in changes),
        changes=[
            DraftEntryView(
                field=one.field,
                kind=one.change.kind,
                change=one.change,
                sentence=words.sentence(one.change),
                changed_at=one.changed_at,
                is_used=one.is_used,
            )
            for one in changes
        ],
    )


def change_draft(session: Session, changes: Sequence[DraftChange]) -> DraftView:
    """Per field the last change counts. One about a plate that started meanwhile is dropped."""
    # Whoever accepts compares the version of the draft under this lock.
    plan_store.lock_planner(session)
    before = {one.field: one.change for one in draft_rows.read_all(session)}
    now = dict(before)
    checks = DraftChecks(session)

    for asked in changes:
        if checks.is_dropped(asked):
            continue

        for change in with_other_side(asked, _links_with(checks, asked, now)):
            name = field_of(change)
            wanted = {**now, name: change}
            checks.check(change, _links_with(checks, change, wanted))

            if isinstance(change, PartsChange):
                wanted = _without_removals(checks, change, wanted)
                now = {other: one for other, one in now.items() if other in wanted}

            if checks.is_as_stored(change) and not _is_on_top_of_parts(change, now):
                now.pop(name, None)
            else:
                now = wanted

    changed = [one for name, one in now.items() if before.get(name) != one]
    gone = before.keys() - now.keys()

    if changed or gone:
        draft_rows.remove(session, gone)
        draft_rows.write(session, changed)
        draft_rows.bump(session)

    return read_draft(session)


def _without_removals(
    checks: DraftChecks, change: PartsChange, draft: Mapping[str, DraftChange]
) -> dict[str, DraftChange]:
    """Choosing a part again brings back its plate (D5, "Remove from this plan")."""
    asked_for = checks.chosen_plates(change).asked_for

    return {
        name: one
        for name, one in draft.items()
        if not (
            isinstance(one, RemovedChange)
            and one.project_id == change.project_id
            and one.is_removed
            and one.plate_id in asked_for
        )
    }


def _is_on_top_of_parts(change: DraftChange, draft: Mapping[str, DraftChange]) -> bool:
    """Other parts in the draft can give this plate other copies than are stored, or bring it back.
    What is said about the plate afterwards is then a change, also when it is the stored value."""
    if not isinstance(change, CopiesChange | RemovedChange):
        return False

    has_parts = any(
        isinstance(one, PartsChange) and one.project_id == change.project_id
        for one in draft.values()
    )

    return has_parts and not (isinstance(change, RemovedChange) and not change.is_removed)


def _links_with(
    checks: DraftChecks, change: DraftChange, draft: Mapping[str, DraftChange]
) -> Links:
    """The order of the plates of this project with the draft. Empty: it isn't about an order."""
    if not isinstance(change, AfterChange | FitCheckChange):
        return Links()

    of_project = [
        one for one in draft.values() if getattr(one, "project_id", None) == change.project_id
    ]
    links = checks.links(change.project_id).with_changes(of_project)

    for one in of_project:
        if isinstance(one, RemovedChange) and one.is_removed:
            links = links.without(one.plate_id)

    return links


def discard_draft(session: Session, actor: Actor) -> DraftDiscarded:
    """Empties it. Choices for a stopped project stay: opening that brings them back."""
    plan_store.lock_planner(session)
    changes = [one for one in draft_rows.read_all(session) if one.is_used]

    if not changes:
        return DraftDiscarded(version=draft_rows.version_of(session), event_id=None)

    project_ids = projects_of(session, [one.change for one in changes])
    models = [item_of(session, find_project(session, one)) for one in sorted(project_ids)]
    draft_rows.remove(session, [one.field for one in changes])
    version = draft_rows.bump(session)
    number = len(changes)
    what = counted(number, "change")
    event_id = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="draft.discarded",
            target_type="plan",
            target_id=None,
            sentence=t"Discarded {what} to your plan",
            # So that the history of each model has it too.
            items=tuple(one for one in models if isinstance(one, LinkedItem)),
            changes={"changes": value_change(number, 0)},
            facts={"draft": _stored(changes)},
            undo=UndoRule(possible=True, depends_on=(DRAFT_VALUE,)),
            ends_undo={DRAFT_VALUE: CHANGED_SINCE},
        ),
    )

    return DraftDiscarded(version=version, event_id=event_id)


def used_changes(session: Session) -> dict[str, Any]:
    """The stored value per field, without those of stopped projects: what a plan is made with
    (``NewPlan.draft``)."""
    return _stored([one for one in _present(session) if one.is_used])


def _present(session: Session) -> list[StoredChange]:
    checks = DraftChecks(session)

    return [one for one in draft_rows.read_all(session) if not checks.is_dropped(one.change)]


def _stored(changes: Sequence[StoredChange]) -> dict[str, Any]:
    return {one.field: one.change.model_dump(mode="json") for one in changes}


# --- Accepting ------------------------------------------------------------------------------------


def store_in_projects(session: Session, draft: dict[str, Any]) -> dict[str, Any]:
    """For accepting: writes these values into the projects and takes them out of the draft.
    Returns what was there before, for Undo. Requires ``lock_planner``.

    A pin has no place in a project: it stays in the plan (``NewPlan.draft``), and which project
    goes first in ``NewPlan.first_project_id``."""
    changes = [READ.validate_python(value) for value in draft.values()]
    project_ids = projects_of(session, changes)
    before = snapshots.take(session, project_ids)
    apply_changes(session, changes)
    kept = snapshots.difference(before, snapshots.take(session, project_ids))

    stored = {one.field: one.change.model_dump(mode="json") for one in draft_rows.read_all(session)}
    # A field that changed since the plan was made keeps the later change.
    used = [name for name, value in draft.items() if stored.get(name) == value]

    if used:
        draft_rows.remove(session, used)
        draft_rows.bump(session)

    return {**kept, _TAKEN: used}


def put_back(session: Session, before: dict[str, Any], draft: dict[str, Any]) -> None:
    """For undoing that. A field that changed since keeps the later change.

    ``draft`` is that of the plan. It also has the pins that the plan took over from the one before
    it. Those were never in the draft, and go on with that plan.
    """
    snapshots.put_back(session, before)
    add_to_draft(session, {name: draft[name] for name in before[_TAKEN] if name in draft})


def add_to_draft(session: Session, draft: Mapping[str, Any]) -> None:
    """Values that were in the draft before. Requires ``lock_planner``."""
    present = {one.field for one in draft_rows.read_all(session)}
    changes = [READ.validate_python(value) for name, value in draft.items() if name not in present]

    if changes:
        draft_rows.write(session, changes)
        draft_rows.bump(session)
