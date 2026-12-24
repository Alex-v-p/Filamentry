"""Archiving models, and deleting an archived one for good.

The library does both, but it can't know whether a model is printing now. That is refused here.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.catalogue.prints import printing_now
from filamentry.catalogue.schemas import DeletionOut
from filamentry.core.errors import ConflictError
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library.contracts import BulkItem, BulkResult, Refusal
from filamentry.printer import service as printer

PRINTING_NOW = "printing_now"
_NOT_ARCHIVED_NOW = Refusal(PRINTING_NOW, "It's printing now. Archive it when the print is done.")
_NOT_DELETED_NOW = Refusal(PRINTING_NOW, "It's printing now. Delete it when the print is done.")


def archive(
    session: Session, actor: Actor, model_ids: Sequence[UUID], *, archived: bool
) -> BulkResult:
    """Refuses the models that are printing now, one by one. The others go through.

    The planned ones follow with the planner; an open project never stands in the way (D5).
    """
    model_ids = list(dict.fromkeys(model_ids))
    refused = set()

    if archived:
        _let_no_print_start(session, model_ids)
        refused = printing_now(session, model_ids)

    allowed = [one for one in model_ids if one not in refused]
    done = BulkResult(())

    if allowed:
        done = library.bulk_archive(session, actor, allowed, archived)

    items = {item.model_id: item for item in done.items}

    if refused:
        names = {one.id: one.name for one in library.model_summaries(session, sorted(refused))}
        items |= {one: BulkItem(one, names.get(one), refusal=_NOT_ARCHIVED_NOW) for one in refused}

    return BulkResult(
        items=tuple(items[one] for one in model_ids if one in items), event_id=done.event_id
    )


def deletion_of(session: Session, model_id: UUID) -> DeletionOut:
    still_used = imports.files_still_used(session, model_id)

    return DeletionOut(
        preview=library.deletion_preview(session, model_id, still_used=still_used),
        refusal=_refusal(session, model_id),
    )


def delete_model(session: Session, actor: Actor, model_id: UUID) -> None:
    """Everything in one transaction. Its prints stay in the history, with their names."""
    _let_no_print_start(session, [model_id])
    refusal = _refusal(session, model_id)

    if refusal is not None:
        raise ConflictError(refusal.detail, code=refusal.code)

    still_used = imports.files_still_used(session, model_id)
    revision_ids = _revisions_of(session, model_id)

    # The names and plates go while the library still knows the model.
    printer.keep_names(session, revision_ids)
    imports.remove_model(session, model_id, revision_ids)
    library.delete_model(session, actor, model_id, still_used=still_used)


def _let_no_print_start(session: Session, model_ids: Sequence[UUID]) -> None:
    """A print that is linked to one of these models in between waits until this is done."""
    library.lock_models_of_prints(session, model_ids=model_ids)
    printer.hold_running_contents(session)


def _refusal(session: Session, model_id: UUID) -> Refusal | None:
    return _NOT_DELETED_NOW if printing_now(session, [model_id]) else None


def _revisions_of(session: Session, model_id: UUID) -> list[UUID]:
    context = library.model_context(session, model_id)

    return [revision.ref.revision_id for part in context.parts for revision in part.revisions]
