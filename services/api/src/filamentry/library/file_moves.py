"""Moving a reference to stored bytes within its model."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import NotFoundError
from filamentry.library.indexing import reindex
from filamentry.library.records import get_model, get_model_file, get_revision, revision_owner


def move_file_to_revision(
    session: Session, actor: Actor, model_file_id: UUID, revision_id: UUID
) -> None:
    """Puts a file of the model under one of its revisions. The reference keeps its ID.

    Writes no history entry: it completes an act that has its own. A repeat changes nothing.
    """
    reference = get_model_file(session, model_file_id)
    model = get_model(session, reference.model_id, lock=True)
    # As the lock holder before us left it.
    session.refresh(reference)
    owner, _ = revision_owner(session, get_revision(session, revision_id))

    if owner.id != model.id:
        raise NotFoundError("This revision does not belong to the model.")

    if reference.revision_id == revision_id:
        return

    reference.revision_id = revision_id
    reindex(session, model.id)
