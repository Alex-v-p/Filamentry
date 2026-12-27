"""Adding a file that was read to the library, and taking that back."""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter, ActivityTopic, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.imports import (
    added_rows,
    applying,
    drafts,
    history,
    history_text,
    locks,
    receiving,
    removal,
    review,
    review_page,
    settling,
)
from filamentry.imports.contracts import AddedItems, ImportStatus
from filamentry.imports.contracts_adding import Belongs
from filamentry.imports.models import ImportRecord, Plate
from filamentry.imports.schemas_adding import AddedOut, ReviewOut
from filamentry.library import service as library

# The page offers it for 10 seconds; an answer can be a while under way.
UNDO_S = 10
_UNDO_MARGIN_S = 20


def one_at_a_time(session: Session) -> None:
    """Until this transaction ends, nothing else is added to the library.

    Where a file belongs follows from what the library has. Without this, two devices that each add
    a file of one design would both find nothing that looks like it. The first lock of all: see
    ``locks.py``.
    """
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended("imports:adding", 0))))


def add(
    session: Session, actor: Actor, import_id: UUID, *, version: int, outcome_key: str
) -> AddedOut:
    one_at_a_time(session)
    locks.lock_files(session, import_id)
    record = receiving.load_waiting(session, import_id)
    record.check_version(version)
    subject = drafts.subject_of(session, record)
    is_awaited = any(applying.is_awaited(one, subject.draft) for one in subject.partners)

    if record.status in receiving.BEING_READ or is_awaited:
        raise ConflictError("This file is still being read.", code="being_read")

    belongs = subject.draft.belongs_to
    known_model_id = belongs.model_id if belongs else None
    file_ids = [record.id, *(one.id for one in subject.partners)]
    joins_model_id = (
        known_model_id if belongs is not None and belongs.kind is not Belongs.NEW_MODEL else None
    )
    rows_before = None

    if joins_model_id is not None:
        # Nothing else may change the model until the rows are read again below: the undo would
        # take that for something that this file did.
        locked = locks.lock_model(session, joins_model_id)
        rows_before = added_rows.read(session, joins_model_id, locked)

    # Worked out again: a file that was added since can look like this one.
    place = review_page.question_about_place(session, subject)

    if place is not None:
        check_outcome(review_page.review_with_question(session, subject, place), outcome_key)

    before = settling.model_before(session, known_model_id)
    filed = review.file_subject(session, actor, subject, drafts.basis_in(record.draft))
    check_outcome(filed.review, outcome_key)
    model_id = filed.applied.model_id

    if model_id is None:
        raise ConflictError("There is nothing to add.", code="nothing_to_add")

    # Left out, or without a plate: an import of its own from now on.
    apart = [one for one in subject.partners if one not in filed.applied.filed]

    for partner in apart:
        partner.goes_with_id = None
        partner.kept_apart = True

    session.flush()
    before_undo = {
        "files": [str(one) for one in file_ids],
        "apart": [str(one.id) for one in apart],
    }

    if rows_before is None:
        library_state = library.state_of_new_model(session, model_id)
        record.added_state = f"{library_state}.{removal.plates_state(session, model_id)}"
        record.added_before = before_undo
    else:
        rows_after = added_rows.read(session, model_id, locked)
        record.added_state = rows_after.state
        record.added_before = {
            **added_rows.difference(rows_before, rows_after),
            **before_undo,
            "asking": [str(one) for one in sorted(locked.asking_ids)],
        }

    return AddedOut(
        model_id=model_id,
        revision_ids=review.revision_ids_since(session, model_id, before.revision_ids),
        undo_until=utc_now() + timedelta(seconds=UNDO_S),
    )


def check_outcome(shown: ReviewOut, outcome_key: str) -> None:
    """Another outcome than the page showed saves nothing: the whole transaction is taken back."""
    if shown.outcome_key != outcome_key:
        raise ConflictError(
            "This changed while you were looking. Check the choices again.", code="outcome_changed"
        )

    require_savable(shown)


def require_savable(shown: ReviewOut) -> None:
    if not shown.can_save:
        raise ConflictError(
            "Answer the open question first.",
            code="answer_needed",
            context={"waiting_for": [one.value for one in shown.waiting_for]},
        )


# --- Taking it back -------------------------------------------------------------------------------


def lock_to_take_back(session: Session, import_id: UUID) -> AddedItems | None:
    """The first two steps of ``locks.py``, for ``catalogue``: it takes the next two and looks
    whether anything of this is planned or printing. None: a second press, nothing is left to do."""
    record = _locked_to_take_back(session, import_id)

    if record is None:
        return None

    added_at = record.added_at

    if added_at is None:
        raise _too_late()

    model_id, before = _what_was_added(record)
    changed_plate_ids: list[UUID] = []
    locks.lock_asking(session, model_id, _asking_ids(before))

    if _is_new_model(before):
        plate_ids = session.scalars(select(Plate.id).where(Plate.model_id == model_id)).all()
        revision_ids = locks.revisions_of(session, model_id)
    else:
        plate_ids, revision_ids = added_rows.new_plates(before), added_rows.new_revisions(before)
        changed_plate_ids = added_rows.changed_plates(before)

    return AddedItems(
        model_id=model_id,
        is_new_model=_is_new_model(before),
        plate_ids=tuple(sorted(plate_ids)),
        revision_ids=tuple(sorted(revision_ids)),
        changed_plate_ids=tuple(changed_plate_ids),
        added_at=added_at,
    )


def take_back(session: Session, actor: Actor, import_id: UUID) -> None:
    """The import waits again with its draft. The model that was made for it goes; one that was
    there is again as it was.

    ``catalogue`` leads this: it called ``lock_to_take_back`` and looked at plans and prints.
    """
    record = _locked_to_take_back(session, import_id)

    if record is None:
        return

    model_id, before = _what_was_added(record)
    # Held from before the check until the end, so nothing that is saved in between gets lost.
    locked = locks.lock_model(session, model_id, _asking_ids(before))

    if _is_new_model(before):
        _remove_new_model(session, actor, model_id, record.added_state or "", locked)
    else:
        _put_model_back(session, actor, record, model_id, before, locked)

    _join_again(session, record, [UUID(one) for one in before["apart"]])


def _locked_to_take_back(session: Session, import_id: UUID) -> ImportRecord | None:
    """None: it waits for the owner again already."""
    one_at_a_time(session)
    before = session.scalar(select(ImportRecord.added_before).where(ImportRecord.id == import_id))
    apart = [UUID(one) for one in before["apart"]] if before else []
    locks.lock_files(session, import_id, also=apart)
    record = session.get(ImportRecord, import_id, with_for_update=True, populate_existing=True)

    if record is None or not record.waits_for_owner:
        raise NotFoundError("This import does not exist.")

    if record.status in receiving.WAITING:
        return None

    limit = timedelta(seconds=UNDO_S + _UNDO_MARGIN_S)

    if (
        record.status != ImportStatus.DONE
        or record.added_at is None
        or utc_now() - record.added_at > limit
    ):
        raise _too_late()

    return record


def _what_was_added(record: ImportRecord) -> tuple[UUID, dict[str, Any]]:
    if record.model_id is None or record.added_state is None or record.added_before is None:
        raise _too_late()

    return record.model_id, record.added_before


def _is_new_model(before: dict[str, Any]) -> bool:
    """Only a model that was there has rows to put back."""
    return "library" not in before


def _asking_ids(before: dict[str, Any]) -> list[UUID]:
    return [UUID(one) for one in before.get("asking", ())]


def _join_again(session: Session, record: ImportRecord, apart: Sequence[UUID]) -> None:
    """The files that stayed behind are beside this one again, unless the owner did something else
    with them since."""
    for one in session.scalars(select(ImportRecord).where(ImportRecord.id.in_(apart))):
        is_waiting = one.status in (*receiving.WAITING, *receiving.BEING_READ)

        if is_waiting and one.kept_apart and one.goes_with_id is None and one.gone_at is None:
            one.goes_with_id = record.id
            one.kept_apart = False

    session.flush()


def _too_late() -> ConflictError:
    return ConflictError("This can't be undone any more.", code="cannot_be_undone")


def _remove_new_model(
    session: Session, actor: Actor, model_id: UUID, added_state: str, locked: locks.Locked
) -> None:
    known_model, _, known_plates = added_state.partition(".")
    _require_unused(session, [model_id])

    # A plate of another model got a part of this one since, and would lose it.
    if locked.other_plate_ids:
        raise _changed()

    if removal.plates_state(session, model_id) != known_plates:
        raise _changed()

    # Somebody added another file to it since. Whoever does that locks the model first.
    if removal.has_files_on_their_way(session, model_id):
        raise _changed()

    _let_wait_again(session, removal.release_imports(session, model_id))
    revisions = settling.model_before(session, model_id).revision_ids
    removal.remove_model(session, model_id, sorted(revisions))
    library.take_back_new_model(session, actor, model_id, known_state=known_model)


def _put_model_back(
    session: Session,
    actor: Actor,
    record: ImportRecord,
    model_id: UUID,
    before: dict[str, Any],
    locked: locks.Locked,
) -> None:
    new_items = [*added_rows.new_plates(before), *added_rows.new_revisions(before)]

    if new_items:
        _require_unused(session, new_items)

    if added_rows.read(session, model_id, locked).state != record.added_state:
        raise _changed()

    file_ids = [UUID(one) for one in before["files"]]
    words = history_text.file_taken_back(history.model_item(session, model_id), record.file_name)
    _let_wait_again(session, removal.release_imports(session, model_id, only=file_ids))
    added_rows.put_back(session, model_id, locked, before)
    history.log(
        session,
        actor,
        "import.taken_back",
        words.sentence,
        words.detail,
        target=history.import_item(record),
        items=words.items,
        changed_values=added_rows.changed_values(model_id, before),
    )


def _let_wait_again(session: Session, records: Sequence[ImportRecord]) -> None:
    for one in records:
        # Before the model lets go of its file, so that the bytes stay.
        library.hold_file(session, one.stored_file_id, receiving.HOLDER, one.id)


def _require_unused(session: Session, item_ids: Sequence[UUID]) -> None:
    """Not once a print or a plan was about them, also one that is over. What is planned or printing
    now is up to ``catalogue``, which can ask the planner and the printer."""
    used = ActivityFilter(
        item_ids=tuple(item_ids), topics=(ActivityTopic.PRINTS, ActivityTopic.PLANS)
    )
    _, total = activity.list_events(session, used, limit=1)

    if total:
        raise _changed()


def _changed() -> ConflictError:
    return ConflictError(
        "This model was changed after it was added, so adding it can't be undone.",
        code="changed_since_added",
    )


def forget_undo(session: Session) -> None:
    """What was kept for an undo that has passed."""
    limit = timedelta(seconds=UNDO_S + _UNDO_MARGIN_S)
    session.execute(
        update(ImportRecord)
        .where(ImportRecord.added_before.is_not(None), ImportRecord.added_at < utc_now() - limit)
        .values(
            added_before=None,
            added_state=None,
            version=ImportRecord.version,
            updated_at=ImportRecord.updated_at,
        )
    )
