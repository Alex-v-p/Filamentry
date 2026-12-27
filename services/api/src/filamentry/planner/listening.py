"""How the planner hears that something changed: it puts a job in the queue.

Whoever announces a change can hold the locks of prints and spools, and the planner's own lock goes
before those. So nothing is worked out here (docs/architecture/README.md).

The job isn't put in the queue at once either. All transactions share one waiting job, so whoever
adds it makes the others wait until it commits. Somebody who still has to lock a spool then could
wait for one of those in a circle. Right before the commit there is nothing left to lock.
"""

from uuid import UUID

from sqlalchemy import event, exists, or_, select
from sqlalchemy.orm import Session

from filamentry.core.jobs import enqueue
from filamentry.library.in_use import RevisionInUse
from filamentry.library.part_edits import PartsEdited
from filamentry.planner.models import ProjectPartRow, ProjectRow
from filamentry.planner.plan_contracts import PlanState
from filamentry.planner.plan_models import PlanRow, ReminderRow

FOLLOW_JOB = "planner.follow"
REVISION_JOB = "planner.revision_in_use"
PARTS_JOB = "planner.parts_edited"

_IS_ASKED = "planner.follow.is_asked"
_LISTENS = "planner.follow.listens"


def follow_later(session: Session, _: object) -> None:
    """A listener for every change that can matter to a plan."""
    session.info[_IS_ASKED] = True

    if not session.info.get(_LISTENS):
        session.info[_LISTENS] = True
        event.listen(session, "before_commit", _queue_if_asked)


def queue_follow(session: Session) -> None:
    """One job for everything that changed. Without a plan, a project or a reminder there is
    nothing to follow."""
    has_something = or_(
        exists().where(PlanRow.state.in_(_FOLLOWED)),
        exists().where(ProjectRow.state.in_(_CAN_CHANGE)),
        exists().where(ReminderRow.done_at.is_(None)),
    )

    if session.scalar(select(has_something)):
        enqueue(session, FOLLOW_JOB, {}, dedupe_key=FOLLOW_JOB)


_FOLLOWED = (PlanState.PROPOSAL, PlanState.ACCEPTED)
# A finished project opens again when a piece turns out not to be good.
_CAN_CHANGE = ("open", "finished")


def _queue_if_asked(session: Session) -> None:
    # SQLAlchemy calls this for every savepoint too.
    if session.in_nested_transaction() or not session.info.pop(_IS_ASKED, False):
        return

    queue_follow(session)


# --- Parts and revisions --------------------------------------------------------------------------
#
# These have a job of their own for each change, without a shared key, so nobody waits for another.


def follow_revision(session: Session, event: RevisionInUse) -> None:
    """Announced with every print, so only when an open project goes by another revision."""
    differs = select(
        exists().where(
            ProjectPartRow.project_id == ProjectRow.id,
            ProjectRow.state == "open",
            ProjectPartRow.part_id == event.part_id,
            ProjectPartRow.revision_id != event.revision_id,
        )
    )

    if session.scalar(differs):
        enqueue(session, REVISION_JOB, {"part_id": str(event.part_id)})


def follow_parts(session: Session, edited: PartsEdited) -> None:
    if session.scalar(select(exists().where(ProjectRow.model_id == edited.model_id))):
        enqueue(session, PARTS_JOB, parts_payload(edited))


def parts_payload(edited: PartsEdited) -> dict[str, object]:
    return {
        "model_id": str(edited.model_id),
        "part_ids": [str(one) for one in edited.part_ids],
        "edit_id": str(edited.edit_id),
        "undoes_id": None if edited.undoes_id is None else str(edited.undoes_id),
    }


def read_parts_payload(payload: dict[str, object]) -> PartsEdited:
    part_ids = payload["part_ids"]
    undoes_id = payload["undoes_id"]
    assert isinstance(part_ids, list)  # noqa: S101 - written by ``parts_payload``

    return PartsEdited(
        model_id=UUID(str(payload["model_id"])),
        part_ids=tuple(UUID(one) for one in part_ids),
        edit_id=UUID(str(payload["edit_id"])),
        undoes_id=None if undoes_id is None else UUID(str(undoes_id)),
    )
