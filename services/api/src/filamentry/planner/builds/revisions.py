"""Whether pieces of a revision count in a project: "keep" or "print again"."""

from enum import Enum, auto
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import CHANGED_SINCE, ActivityEvent, Actor, UndoRule
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef
from filamentry.planner import plan_store
from filamentry.planner.builds import pieces
from filamentry.planner.builds.answers import answer_row
from filamentry.planner.builds.finishing import settle_projects
from filamentry.planner.builds.printed_before import is_given_elsewhere
from filamentry.planner.builds.progress import ProjectStanding, standing_of
from filamentry.planner.builds.stored import item_of, lock_projects, require_open
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_models import ProjectRevisionRow
from filamentry.planner.projects import PROJECT
from filamentry.planner.schemas_builds import ProgressChanged, ProgressView

REVISION_ANSWERED = "project.revision_answered"

type _Stored = dict[str, bool | None]


class _Answer(Enum):
    """What an answer is about."""

    OLDER_PIECES = auto()  # printed before the first build
    ALL_PIECES = auto()  # "Keep the one I have" or "Print it again"
    SAID_ALREADY = auto()  # the same, for example from another device


def set_counts(
    session: Session,
    actor: Actor,
    project_id: UUID,
    revision_id: UUID,
    *,
    counts: bool,
    may_be_printed: bool = False,
) -> ProgressChanged:
    """Once for all prints of it, also one that runs. ``may_be_printed``: plan it anyway.

    While the question about pieces from before the first build is open for this revision, this is
    its answer: the pieces are taken at once, so that a calculation leaves them out.
    """
    plan_store.lock_planner(session)
    project = lock_projects(session, [project_id])[project_id]
    require_open(project)
    standing = standing_of(session, project)
    ref = _revision_of(session, standing, revision_id)
    was_ready = _good_of(standing, revision_id)
    before = stored_answer(standing.answers.get(revision_id))
    is_question_open = any(
        one.revision_id == revision_id for one in pieces.printed_before(session, [project_id])
    )
    how = (
        _Answer.OLDER_PIECES
        if is_question_open
        else _how_to_read(
            session, standing, revision_id, counts=counts, may_be_printed=may_be_printed
        )
    )

    if how is _Answer.SAID_ALREADY:
        return ProgressChanged(progress=ProgressView.of(standing.progress()), event_id=None)

    if how is _Answer.OLDER_PIECES:
        pieces.answer_printed_before(session, project, revision_id, use_them=counts)
    else:
        answer_row(session, project, revision_id).counts = counts

    row = answer_row(session, project, revision_id)
    row.may_be_printed = may_be_printed
    session.flush()
    after = stored_answer(row)
    now = standing_of(session, project)
    event_id = None

    if before != after:
        # The question about older pieces is answered once, so that has no Undo.
        event_id = _record(
            session,
            actor,
            project,
            ref,
            before,
            after,
            pieces_change=(was_ready, _good_of(now, revision_id)),
            can_undo=how is not _Answer.OLDER_PIECES,
        )

    settle_projects(session, [project_id])

    return ProgressChanged(
        progress=ProgressView.of(standing_of(session, project).progress()), event_id=event_id
    )


def _how_to_read(
    session: Session,
    standing: ProjectStanding,
    revision_id: UUID,
    *,
    counts: bool,
    may_be_printed: bool,
) -> _Answer:
    """An answer without an open question about older pieces. It can come from a page that still
    shows that question, so it is only read as "keep" or "print again" when it can mean that."""
    row = standing.answers.get(revision_id)
    said = None if row is None else row.uses_printed_before
    counted = None if row is None else row.counts
    part = standing.part_of(revision_id)
    are_elsewhere = is_given_elsewhere(standing, revision_id)

    if part is None or part.revision_id != revision_id:
        is_keep = counts and not may_be_printed and not _is_printed_here(standing, revision_id)

        if is_keep and said is False and counted is False:
            raise _answered_already()

        if is_keep and said is None and are_elsewhere:
            raise pieces.pieces_taken(pieces.printed_before(session, [standing.project.id]))

        return _Answer.ALL_PIECES

    # The project prints this revision now, so what is printed from now on always counts. One that
    # was printed again before it came back into use can count again.
    if counts and counted is False:
        return _Answer.ALL_PIECES

    if said is not None:
        if said == counts:
            return _Answer.SAID_ALREADY

        raise _answered_already()

    if counts:
        raise pieces.pieces_taken(pieces.printed_before(session, [standing.project.id]))

    if are_elsewhere:
        return _Answer.OLDER_PIECES

    raise ConflictError(
        "The project prints this revision now, so its pieces count.", code="revision_in_use"
    )


def _is_printed_here(standing: ProjectStanding, revision_id: UUID) -> bool:
    """The project has pieces of it, or a print that may give some."""
    return any(
        standing.kept(one) == revision_id
        for one in standing.counted.per_revision(standing.project.id)
    ) or any(
        standing.kept(content.revision_id) == revision_id
        for attempt in standing.attempts.values()
        for content in attempt.contents
    )


def _answered_already() -> ConflictError:
    return ConflictError("You answered this already for this project.", code="already_answered")


def stored_answer(row: ProjectRevisionRow | None) -> _Stored:
    if row is None:
        return {"counts": None, "may_be_printed": False, "uses_printed_before": None}

    return {
        "counts": row.counts,
        "may_be_printed": row.may_be_printed,
        "uses_printed_before": row.uses_printed_before,
    }


def answer_value(project_id: UUID, revision_id: UUID) -> str:
    """The name of this answer in the history, for Undo."""
    return f"project.revision:{project_id}:{revision_id}"


def _revision_of(session: Session, standing: ProjectStanding, revision_id: UUID) -> RevisionRef:
    ref = library.revision_refs(session, [revision_id]).get(revision_id)

    if ref is None or all(part.part_id != ref.part_id for part in standing.parts):
        raise NotFoundError("This revision isn't part of the project.")

    return ref


def _good_of(standing: ProjectStanding, revision_id: UUID) -> int:
    part = standing.part_of(revision_id)

    return 0 if part is None else standing.ready().get(part.part_id, 0)


def _record(
    session: Session,
    actor: Actor,
    project: ProjectRow,
    ref: RevisionRef,
    before: _Stored,
    after: _Stored,
    *,
    pieces_change: tuple[int, int],
    can_undo: bool,
) -> UUID:
    what = item_of(session, project)
    part = f"{ref.part_name or ref.model_name} of revision {ref.revision_label}"
    is_kept = after["counts"] or after["uses_printed_before"]
    sentence = t"Counted {part} for {what}" if is_kept else t"Left {part} out of {what}"
    was, now = pieces_change
    name = answer_value(project.id, ref.revision_id)

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="project.revision_answered",
            target_type=PROJECT,
            target_id=project.id,
            sentence=sentence,
            detail=f"Good pieces {was} to {now}.",
            changes={"good_pieces": change(was, now)},
            facts={"revision_id": str(ref.revision_id), "before": before, "after": after},
            undo=UndoRule(
                possible=can_undo, reason=None if can_undo else "not_offered", depends_on=(name,)
            ),
            ends_undo={name: CHANGED_SINCE},
        ),
    )
