"""A project is finished by itself once everything it needs is ready, and opens again when a piece
turns out not to be good (docs/design/D10.md, "An edit that makes a build complete")."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent, ActivityFilter
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.planner.builds.progress import standing_of
from filamentry.planner.builds.stored import FINISHED, OPEN, item_of, lock_projects, model_names
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import BuildProgress
from filamentry.planner.projects import PROJECT

_FINISHED = "project.finished"
_OPENED_AGAIN = "project.opened_again"
# In the facts of the first one, when an edit of a part finished the project.
_EDIT = "edit_id"
_BEFORE_EDIT = "before_edit"
_ENTRIES_AT_ONCE = 100


@dataclass(frozen=True)
class FinishingEdit:
    edit_id: UUID
    # What it changed in the rows of the project, as ``snapshots.difference``.
    before: dict[str, Any]


def settle_projects(
    session: Session,
    project_ids: Collection[UUID],
    *,
    edits: Mapping[UUID, FinishingEdit] | None = None,
) -> list[UUID]:
    """Finishes or opens these projects, as their pieces say. A stopped one stays stopped.

    ``edits``: what was changed in a project just now. When that finishes it, it stands in the
    history, for ``finished_by``.

    Returns those that changed. Doing it again changes nothing. It takes no lock of the planner,
    only the rows of the projects.
    """
    changed = []

    for project in lock_projects(session, project_ids).values():
        if project.state not in (OPEN, FINISHED):
            continue

        now = standing_of(session, project).progress()

        if now.is_complete == (project.state == FINISHED):
            continue

        _write_state(session, project, now, (edits or {}).get(project.id))
        changed.append(project.id)

    return changed


def settle_all(session: Session) -> list[UUID]:
    """For the round that follows prints: every project that isn't stopped."""
    rows = session.execute(
        select(ProjectRow.id, ProjectRow.model_id).where(ProjectRow.state.in_((OPEN, FINISHED)))
    ).all()
    # Of a model that was deleted nobody can tell any more which part a revision was.
    there = model_names(session, {model_id for _, model_id in rows})

    return settle_projects(session, [one for one, model_id in rows if model_id in there])


def finished_by(session: Session, model_id: UUID, edit_id: UUID) -> dict[UUID, FinishingEdit]:
    """The projects that this edit finished, and that weren't opened since."""
    newest: dict[UUID, dict[str, Any]] = {}
    offset = 0
    total = 1

    while offset < total:
        entries, total = activity.list_events(
            session,
            ActivityFilter(actions=(_FINISHED, _OPENED_AGAIN), item_ids=(model_id,)),
            limit=_ENTRIES_AT_ONCE,
            offset=offset,
        )
        offset += _ENTRIES_AT_ONCE

        for entry in entries:
            if entry.target_id is not None:
                newest.setdefault(entry.target_id, entry.facts)

    return {
        project_id: FinishingEdit(edit_id, facts[_BEFORE_EDIT])
        for project_id, facts in newest.items()
        if facts.get(_EDIT) == str(edit_id)
    }


def _write_state(
    session: Session, project: ProjectRow, now: BuildProgress, edit: FinishingEdit | None
) -> None:
    before = project.state
    project.state = FINISHED if now.is_complete else OPEN
    project.finished_at = utc_now() if now.is_complete else None
    session.flush()

    what = item_of(session, project)
    facts: dict[str, Any] = {"model_id": str(project.model_id)}

    if now.is_complete and edit is not None:
        facts |= {_EDIT: str(edit.edit_id), _BEFORE_EDIT: edit.before}

    sentence = t"Finished {what}" if now.is_complete else t"Opened {what} again"
    activity.record(
        session,
        ActivityEvent(
            actor=APP,
            action="project.finished" if now.is_complete else "project.opened_again",
            target_type=PROJECT,
            target_id=project.id,
            sentence=sentence,
            detail=f"{now.pieces_ready} of {now.pieces_needed} pieces good.",
            changes={"state": change(before, project.state)},
            facts=facts,
        ),
    )
