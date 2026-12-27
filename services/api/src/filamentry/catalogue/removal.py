"""Archiving models, also by an undo, deleting an archived one for good, and taking an added file
back out.

The library and the imports do all of it, but they can't know whether a model is in an open project,
in the accepted plan or printing now. That is refused here.
"""

from collections.abc import Callable, Collection, Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.catalogue.prints import printing_now, running_prints
from filamentry.catalogue.schemas import DeletionOut
from filamentry.core.errors import ConflictError
from filamentry.imports import service as imports
from filamentry.imports.contracts import AddedItems
from filamentry.library import service as library
from filamentry.library.contracts import BulkItem, BulkResult, Refusal
from filamentry.planner import service as planner
from filamentry.printer import service as printer

PRINTING_NOW = "printing_now"
PLANNED = "planned"
OPEN_PROJECT = "open_project"
_NOT_ARCHIVED_NOW = Refusal(PRINTING_NOW, "It's printing now. Archive it when the print is done.")
_NOT_WHILE_PLANNED = Refusal(PLANNED, "It's in your plan. Take it out first.")
_NOT_DELETED_NOW = Refusal(PRINTING_NOW, "It's printing now. Delete it when the print is done.")
_NOT_WHILE_OPEN = Refusal(
    OPEN_PROJECT, "It's in an open project. Stop the project first, then delete it."
)
_BEING_READ = Refusal(
    "being_added", "A file of this model is still being read. Delete it when that is done."
)


def archive(
    session: Session, actor: Actor, model_ids: Sequence[UUID], *, archived: bool
) -> BulkResult:
    """Refuses the models that can't be archived now, one by one. The others go through."""
    model_ids = list(dict.fromkeys(model_ids))
    refused = _not_archived_now(session, model_ids) if archived else {}
    allowed = [one for one in model_ids if one not in refused]
    done = BulkResult(())

    if allowed:
        done = library.bulk_archive(session, actor, allowed, archived)

    items = {item.model_id: item for item in done.items}

    if refused:
        names = _names_of(session, refused)
        items |= {
            one: BulkItem(one, names.get(one), refusal=refusal) for one, refusal in refused.items()
        }

    return BulkResult(
        items=tuple(items[one] for one in model_ids if one in items), event_id=done.event_id
    )


def undo(session: Session, actor: Actor, event_id: UUID) -> UUID:
    """Undoes an entry of the library. One that archives models has the same rule as archiving.

    An undo is done completely or not at all, so one model that can't be archived refuses it.
    """
    check = _archive_check(session)

    return library.undo(session, actor, event_id, check_archiving=check)


def undo_several(session: Session, actor: Actor, event_ids: Sequence[UUID]) -> list[UUID]:
    """``undo`` for every try of one action at once, all or nothing."""
    check = _archive_check(session)

    return library.undo_several(session, actor, event_ids, check_archiving=check)


def _archive_check(session: Session) -> Callable[[Sequence[UUID]], None]:
    def check_archiving(model_ids: Sequence[UUID]) -> None:
        refused = _not_archived_now(session, model_ids)

        if refused:
            model_id, refusal = next(iter(refused.items()))
            name = _names_of(session, [model_id])[model_id]

            raise ConflictError(
                f"Undoing this would archive {name}. {refusal.detail}", code=refusal.code
            )

    return check_archiving


def _not_archived_now(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, Refusal]:
    """Those in the accepted plan or printing now. An open project never stands in the way (D5)."""
    _let_no_print_start(session, model_ids)
    planned = planner.plan_facts(session, model_ids)
    printing = printing_now(session, model_ids)

    return {
        one: _NOT_ARCHIVED_NOW if one in printing else _NOT_WHILE_PLANNED
        for one in model_ids
        if one in printing or one in planned
    }


def _names_of(session: Session, model_ids: Collection[UUID]) -> dict[UUID, str]:
    return {one.id: one.name for one in library.model_summaries(session, sorted(model_ids))}


def deletion_of(session: Session, model_id: UUID) -> DeletionOut:
    still_used = imports.files_still_used(session, model_id)

    return DeletionOut(
        preview=library.deletion_preview(session, model_id, still_used=still_used),
        refusal=_refusal(session, model_id),
    )


def delete_model(session: Session, actor: Actor, model_id: UUID) -> None:
    """Everything in one transaction. Its prints stay in the history, with their names."""
    # In the order of ``imports/locks.py``: an undo of adding a file holds that file already.
    imports.lock_files_of_model(session, model_id)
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


def take_back_file(session: Session, actor: Actor, import_id: UUID) -> None:
    """ "Undo" right after a file was added. The locks are taken in the order of
    ``imports/locks.py``."""
    added = imports.lock_to_take_back(session, import_id)

    # A second press.
    if added is None:
        return

    _let_no_print_start(session, [added.model_id])
    reason = _why_not_taken_back(session, added)

    if reason is not None:
        raise ConflictError(
            "This model was planned or printed after it was added, so adding it can't be undone.",
            code="changed_since_added",
            context={"reason": reason},
        )

    printer.keep_names(session, added.revision_ids)
    imports.take_back(session, actor, import_id)


def _why_not_taken_back(session: Session, added: AddedItems) -> str | None:
    """Only the plates and revisions of the file count: a print or an open project of a model that
    was there already goes on with the plates that it had. Unless the project got its prints after
    the file changed the plate: those were chosen by the figures of the file."""
    if _is_any_printing(session, added) or (
        added.is_new_model and printing_now(session, [added.model_id])
    ):
        return PRINTING_NOW

    if planner.are_planned(session, plate_ids=added.plate_ids, revision_ids=added.revision_ids) or (
        added.is_new_model and _is_in_a_plan(session, added.model_id)
    ):
        return PLANNED

    if planner.were_planned_since(session, added.changed_plate_ids, added.added_at):
        return PLANNED

    return None


def _is_any_printing(session: Session, added: AddedItems) -> bool:
    return any(
        one.plate_id in added.plate_ids or not set(one.revision_ids).isdisjoint(added.revision_ids)
        for one in running_prints(session)
    )


def _is_in_a_plan(session: Session, model_id: UUID) -> bool:
    uses = planner.uses_of(session, [model_id])[model_id]

    return bool(uses.open_project_ids) or uses.is_planned


def _let_no_print_start(session: Session, model_ids: Sequence[UUID]) -> None:
    """A print that is linked to one of these models in between waits until this is done."""
    library.lock_models_of_prints(session, model_ids=model_ids)
    printer.hold_running_contents(session)


def _refusal(session: Session, model_id: UUID) -> Refusal | None:
    """The first that applies, in the order of D1: printing, an open project, the plan."""
    if printing_now(session, [model_id]):
        return _NOT_DELETED_NOW

    if planner.uses_of(session, [model_id])[model_id].open_project_ids:
        return _NOT_WHILE_OPEN

    if model_id in planner.plan_facts(session, [model_id]):
        return _NOT_WHILE_PLANNED

    # Said before the owner chooses "Delete"; the imports would refuse it then.
    is_being_read = imports.model_facts(session, [model_id])[model_id].is_being_added

    return _BEING_READ if is_being_read else None


def _revisions_of(session: Session, model_id: UUID) -> list[UUID]:
    context = library.model_context(session, model_id)

    return [
        ref.revision_id
        for part in context.parts
        for revision in part.revisions
        for ref in revision.refs
    ]
