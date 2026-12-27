"""How the planner hears that something changed: it puts one job in the queue.

Whoever announces a change can hold the locks of prints and spools, and the planner's own lock goes
before those. So nothing is worked out here (docs/architecture/README.md).

The job isn't put in the queue at once either. All transactions share one waiting job, so whoever
adds it makes the others wait until it commits. Somebody who still has to lock a spool then could
wait for one of those in a circle. Right before the commit there is nothing left to lock.
"""

from sqlalchemy import event, exists, select
from sqlalchemy.orm import Session

from filamentry.core.jobs import enqueue
from filamentry.planner.plan_contracts import PlanState
from filamentry.planner.plan_models import PlanRow

FOLLOW_JOB = "planner.follow"

_IS_ASKED = "planner.follow.is_asked"
_LISTENS = "planner.follow.listens"


def follow_later(session: Session, _: object) -> None:
    """A listener for every change that can matter to a plan."""
    session.info[_IS_ASKED] = True

    if not session.info.get(_LISTENS):
        session.info[_LISTENS] = True
        event.listen(session, "before_commit", _queue_if_asked)


def queue_follow(session: Session) -> None:
    """One job for everything that changed. Without a plan there is nothing to follow."""
    if session.scalar(select(exists().where(PlanRow.state.in_(_FOLLOWED)))):
        enqueue(session, FOLLOW_JOB, {}, dedupe_key=FOLLOW_JOB)


_FOLLOWED = (PlanState.PROPOSAL, PlanState.ACCEPTED)


def _queue_if_asked(session: Session) -> None:
    # SQLAlchemy calls this for every savepoint too.
    if session.in_nested_transaction() or not session.info.pop(_IS_ASKED, False):
        return

    queue_follow(session)
