"""Whether pieces of a revision count in a project: "keep" or "print again"."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_builds import ProgressChanged


def set_counts(
    session: Session,
    actor: Actor,
    project_id: UUID,
    revision_id: UUID,
    *,
    counts: bool,
    may_be_printed: bool = False,
) -> ProgressChanged:
    """Once for all prints of it, also one that runs. ``may_be_printed``: plan it anyway."""
    not_built()
