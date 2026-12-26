"""Moving a reference to stored bytes: to another model, or to another place in its model."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import NotFoundError
from filamentry.library import history_text
from filamentry.library.indexing import reindex
from filamentry.library.records import (
    file_item,
    get_model,
    get_model_file,
    get_revision,
    log,
    model_item,
    revision_owner,
)


def move_file_to_model(
    session: Session,
    actor: Actor,
    model_file_id: UUID,
    model_id: UUID,
    *,
    record_event: bool = True,
) -> bool:
    """Takes a file over to another model, with that model as a whole. The reference keeps its ID.

    False: it was with this model already, and nothing changed.

    ``record_event`` False: the model was made from this file, and its own entry says so.
    """
    reference = get_model_file(session, model_file_id)

    if reference.model_id == model_id:
        return False

    # Always in ID order, so that two moves cannot wait for each other.
    for locked_id in sorted([reference.model_id, model_id]):
        get_model(session, locked_id, lock=True)

    # As the lock holder before us left it.
    session.refresh(reference)
    left_model_id = reference.model_id

    if left_model_id == model_id:
        return False

    reference.model_id = model_id
    reference.revision_id = None

    if record_event:
        item = model_item(get_model(session, model_id))
        words = history_text.file_added(item, reference.display_name)
        log(
            session,
            actor,
            "file.attached",
            item,
            words.sentence,
            words.detail,
            models=[item],
            items=[file_item(reference)],
            can_undo=False,
        )

    reindex(session, left_model_id)
    reindex(session, model_id)

    return True


def move_file_to_revision(
    session: Session, actor: Actor, model_file_id: UUID, revision_id: UUID | None
) -> None:
    """Puts a file of the model under one of its revisions, or (None) with the model as a whole.

    The reference keeps its ID. No history entry is written: this completes an act that has its
    own. A repeat changes nothing.
    """
    # ASSUMPTION(retry-double-listing): a reference to the same bytes under the same name that the
    # new place got meanwhile stays beside this one. Dropping one of the two would break the links
    # that its history and its project have to it.
    reference = get_model_file(session, model_file_id)
    model = get_model(session, reference.model_id, lock=True)
    # As the lock holder before us left it.
    session.refresh(reference)

    if revision_id is not None:
        owner, _ = revision_owner(session, get_revision(session, revision_id))

        if owner.id != model.id:
            raise NotFoundError("This revision does not belong to the model.")

    if reference.revision_id == revision_id:
        return

    reference.revision_id = revision_id
    reindex(session, model.id)
