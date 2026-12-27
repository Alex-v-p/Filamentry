"""Marking good pieces of a confirmed print as failed, in the record of that print.

``printer`` owns that record and has no public function for this yet. Until it has one, this file
is the only place of the planner that goes past ``printer.service``.
"""

from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError
from filamentry.printer import attempts, completion, contents, history
from filamentry.printer.saved_form import Confirmation, ContentResult


def mark_in_print(
    session: Session, actor: Actor, attempt_id: UUID, revision_id: UUID, count: int
) -> UUID:
    """Returns the entry in the history. The usage isn't touched: no grams move."""
    attempt = attempts.get_attempt(session, attempt_id, lock=True)

    if attempt.owner_result is None:
        raise ConflictError("This print isn't confirmed yet.", code="not_confirmed")

    # All parts, because the result of the print follows all of them.
    answers = tuple(
        ContentResult(
            row.revision_id,
            good=(row.good or 0) - count if row.revision_id == revision_id else row.good,
            failed=(row.failed or 0) + count if row.revision_id == revision_id else row.failed,
        )
        for row in contents.contents_of(session, attempt_id)
    )
    completion.confirm(
        session, actor, attempt, Confirmation(contents=answers), f"failed-later:{uuid4()}"
    )
    entry = history.newest_entry(session, attempt_id)
    assert entry is not None  # noqa: S101 - confirming writes one when the pieces change

    return entry.id
