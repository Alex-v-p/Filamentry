"""Pieces that were printed before the first build of a model (docs/design/D10.md, "Before the first
plan", criterion 54).

Only a model with several parts is asked about them, once, and nothing is assumed. The owner's
answer also goes for older prints that are confirmed, or whose contents are filled in, later.
"""

from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from filamentry.library import service as library
from filamentry.library.contracts import PartKind
from filamentry.planner.builds.answers import began_at
from filamentry.planner.builds.counted import CountedPieces, PieceKey
from filamentry.planner.builds.progress import ProjectStanding
from filamentry.planner.builds.stored import FINISHED, OPEN, is_demo_project, model_names
from filamentry.planner.models import ProjectPartRow, ProjectRow
from filamentry.planner.plan_models import ProjectRevisionRow
from filamentry.planner.schemas_calculate import PrintedBeforeQuestion
from filamentry.printer import service as printer


@dataclass(frozen=True)
class PiecesBefore:
    """Free pieces of one revision, at most as many as the project still needs of that part. Those
    of a revision that became one with it are among them, under their own ID."""

    part: ProjectPartRow
    revision_id: UUID
    pieces: tuple[PieceKey, ...]


def questions(session: Session, project_ids: Collection[UUID]) -> list[PrintedBeforeQuestion]:
    rows = session.scalars(
        select(ProjectRow)
        .where(ProjectRow.id.in_(project_ids), ProjectRow.state == OPEN)
        .order_by(ProjectRow.created_at, ProjectRow.id)
        .execution_options(populate_existing=True)
    ).all()
    names = model_names(session, {row.model_id for row in rows})
    found: list[PrintedBeforeQuestion] = []

    for project in rows:
        standing = ProjectStanding(session, project, CountedPieces.read(session, project.model_id))

        if not is_first_build(session, standing):
            continue

        offered = [
            one
            for one in pieces_before(session, standing)
            if _is_unanswered(standing, one.revision_id)
        ]
        refs = library.revision_refs(session, [one.revision_id for one in offered])
        found += [
            PrintedBeforeQuestion(
                project_id=project.id,
                project_name=names.get(project.model_id),
                revision_id=one.revision_id,
                part_name=refs[one.revision_id].part_name,
                revision_label=refs[one.revision_id].revision_label,
                is_in_use=standing.kept(one.part.revision_id) == one.revision_id,
                pieces=len(one.pieces),
            )
            for one in offered
        ]

    return found


def _is_unanswered(standing: ProjectStanding, revision_id: UUID) -> bool:
    answer = standing.answers.get(revision_id)

    return answer is None or answer.uses_printed_before is None


def is_first_build(session: Session, standing: ProjectStanding) -> bool:
    """ASSUMPTION(first-build): another project of the model was the first one when it is finished,
    has a print, or was answered. One that was stopped before anything happened doesn't count, and
    of two that are both new each is asked: the first answer takes the pieces."""
    if not standing.has_several_parts:
        return False

    project = standing.project
    others = select(ProjectRow.id).where(
        ProjectRow.model_id == project.model_id, ProjectRow.id != project.id
    )
    was_answered = session.scalar(
        select(
            exists().where(
                ProjectRevisionRow.project_id.in_(others),
                ProjectRevisionRow.uses_printed_before.is_not(None),
            )
        )
    )
    has_finished = session.scalar(
        select(exists().where(ProjectRow.id.in_(others), ProjectRow.state == FINISHED))
    )
    has_prints = any(
        project_id != project.id
        for run_id, project_id in standing.counted.project_of_run.items()
        if run_id in standing.counted.attempts
    )

    return not (was_answered or has_finished or has_prints)


def pieces_before(session: Session, standing: ProjectStanding) -> list[PiecesBefore]:
    """What was printed before this project and counts nowhere: the revision in use first, then
    newer prints before older ones."""
    started = _starts(session, standing)
    begin = began_at(session, standing.project)
    missing = standing.missing()
    by_revision: defaultdict[UUID, list[PieceKey]] = defaultdict(list)

    for key in standing.counted.free():
        kept = standing.kept(key.revision_id)
        own_answer = standing.answers.get(key.revision_id)

        # The owner said no to these before their revision became one with another.
        if (
            kept != key.revision_id
            and own_answer is not None
            and own_answer.uses_printed_before is False
        ):
            continue

        started_at = started.get(key.attempt_id)

        # When nobody knows when it was printed, nobody can say that it was before.
        if started_at is not None and started_at < begin:
            by_revision[kept].append(key)

    found = []

    for revision_id, keys in by_revision.items():
        part = standing.part_of(revision_id)

        if part is None or part.kind == PartKind.TEST or missing[part.part_id] == 0:
            continue

        if part.kind == PartKind.OPTIONAL and not part.is_included:
            continue

        keys.sort(key=lambda one: (-started[one.attempt_id].timestamp(), one.number))
        found.append(PiecesBefore(part, revision_id, tuple(keys[: missing[part.part_id]])))

    found.sort(
        key=lambda one: (
            standing.kept(one.part.revision_id) != one.revision_id,
            str(one.part.part_id),
            str(one.revision_id),
        )
    )

    return found


def _starts(session: Session, standing: ProjectStanding) -> dict[UUID, datetime]:
    """When the loose prints of the same kind as this project began, or else ended."""
    is_demo = is_demo_project(session, standing.project.id)
    loose = {
        attempt_id: one
        for attempt_id, one in standing.counted.loose.items()
        if one.simulated == is_demo
    }
    known = printer.print_answers(session, loose.keys())
    found: dict[UUID, datetime] = {}

    for attempt_id, one in loose.items():
        answers = known.get(attempt_id)
        started_at = None if answers is None else answers.started_at
        moment = started_at or one.ended_at

        if moment is not None:
            found[attempt_id] = moment

    return found


def is_given_elsewhere(standing: ProjectStanding, revision_id: UUID) -> bool:
    """Older pieces of this revision count for another project."""
    return any(
        standing.kept(key.revision_id) == standing.kept(revision_id)
        and key.attempt_id in standing.counted.loose
        and standing.counted.project_of(key) not in (None, standing.project.id)
        for key in standing.counted.pieces()
    )


def answered_yes(session: Session) -> Sequence[UUID]:
    """Open projects that take older pieces, the oldest first."""
    return session.scalars(
        select(ProjectRow.id)
        .where(
            ProjectRow.state == OPEN,
            exists().where(
                ProjectRevisionRow.project_id == ProjectRow.id,
                ProjectRevisionRow.uses_printed_before.is_(True),
            ),
        )
        .order_by(ProjectRow.created_at, ProjectRow.id)
    ).all()
