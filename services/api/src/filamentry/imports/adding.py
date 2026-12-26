"""Adding a file that was read to the library, and taking that back."""

from datetime import timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.imports import drafts, receiving, removal, review, settling
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.models import ImportRecord
from filamentry.imports.review import Filed
from filamentry.imports.schemas_adding import AddedOut, ReviewOut
from filamentry.library import service as library

# The page offers it for 10 seconds; an answer can be a while under way.
UNDO_S = 10
_UNDO_MARGIN_S = 20


def add(
    session: Session, actor: Actor, import_id: UUID, *, version: int, outcome_key: str
) -> AddedOut:
    record = receiving.load_waiting(session, import_id)
    record.check_version(version)

    if record.status in receiving.BEING_READ:
        raise ConflictError("This file is still being read.", code="being_read")

    subject = drafts.subject_of(session, record)
    belongs = subject.draft.belongs_to
    before = settling.model_before(session, belongs.model_id if belongs else None)
    filed = review.file_subject(session, actor, subject, drafts.basis_in(record.draft))
    check_outcome(filed, outcome_key)
    model_id = filed.applied.model_id

    if model_id is None:
        raise ConflictError("There is nothing to add.", code="nothing_to_add")

    for partner in subject.partners:
        # Left out, or without a plate: an import of its own from now on.
        if partner not in filed.applied.filed:
            partner.goes_with_id = None
            partner.kept_apart = True

    session.flush()
    is_new = filed.applied.is_new_model

    if is_new:
        library_state = library.state_of_new_model(session, model_id)
        record.added_state = f"{library_state}.{removal.plates_state(session, model_id)}"

    return AddedOut(
        model_id=model_id,
        revision_ids=review.revision_ids_since(session, model_id, before.revision_ids),
        undo_until=utc_now() + timedelta(seconds=UNDO_S) if is_new else None,
    )


def check_outcome(filed: Filed, outcome_key: str) -> None:
    """Another outcome than the page showed saves nothing: the whole transaction is taken back."""
    if filed.review.outcome_key != outcome_key:
        raise ConflictError(
            "This changed while you were looking. Check the choices again.", code="outcome_changed"
        )

    require_savable(filed.review)


def require_savable(shown: ReviewOut) -> None:
    if not shown.can_save:
        raise ConflictError(
            "Answer the open question first.",
            code="answer_needed",
            context={"waiting_for": [one.value for one in shown.waiting_for]},
        )


def take_back(session: Session, actor: Actor, import_id: UUID) -> None:
    """The import waits again with its draft, and the model that was made for it goes."""
    session.flush()
    record = session.get(ImportRecord, import_id, with_for_update=True, populate_existing=True)

    if record is None or not record.waits_for_owner:
        raise NotFoundError("This import does not exist.")

    # A second press.
    if record.status in receiving.WAITING:
        return

    limit = timedelta(seconds=UNDO_S + _UNDO_MARGIN_S)

    if (
        record.status != ImportStatus.DONE
        or record.model_id is None
        or record.added_state is None
        or record.added_at is None
        or utc_now() - record.added_at > limit
    ):
        raise ConflictError("This can't be undone any more.", code="cannot_be_undone")

    model_id = record.model_id
    known_model, _, known_plates = record.added_state.partition(".")

    if removal.plates_state(session, model_id) != known_plates:
        raise ConflictError(
            "This model was changed after it was added, so adding it can't be undone.",
            code="changed_since_added",
        )

    records = removal.release_imports(session, model_id)

    for one in records:
        # Before the model goes, so that the bytes stay.
        library.hold_file(session, one.stored_file_id, receiving.HOLDER, one.id)

    revisions = settling.model_before(session, model_id).revision_ids
    removal.remove_model(session, model_id, sorted(revisions))
    library.take_back_new_model(session, actor, model_id, known_state=known_model)
