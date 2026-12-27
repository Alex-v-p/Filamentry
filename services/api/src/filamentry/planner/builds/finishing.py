"""A project is finished by itself once everything it needs is ready, and opens again when a piece
turns out not to be good (docs/design/D10.md, "An edit that makes a build complete")."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.planner.builds.progress import standing_of
from filamentry.planner.builds.stored import FINISHED, OPEN, item_of, lock_projects, model_names
from filamentry.planner.items import PROJECT
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import BuildProgress


def settle_projects(session: Session, project_ids: Collection[UUID]) -> list[UUID]:
    """Finishes or opens these projects, as their pieces say. A stopped one stays stopped.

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

        _write_state(session, project, now)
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


def _write_state(session: Session, project: ProjectRow, now: BuildProgress) -> None:
    before = project.state
    project.state = FINISHED if now.is_complete else OPEN
    project.finished_at = utc_now() if now.is_complete else None
    session.flush()

    what = item_of(session, project)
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
            facts={"model_id": str(project.model_id)},
        ),
    )
