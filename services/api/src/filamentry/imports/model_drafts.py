"""Files that are added on the page of a model: the same rules, with the model chosen already.

The form there is the confirmation. Each of its files is filed by the same functions as an import;
only the draft around them differs. It is no row in "All imports", and goes when the form closes.
"""

from collections.abc import Sequence
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.imports import (
    adding,
    applying,
    belonging,
    discarding,
    drafts,
    filing,
    incoming_list,
    locks,
    new_plate,
    pairing,
    receiving,
    review,
    settling,
)
from filamentry.imports.applied import Applied, Subject
from filamentry.imports.contracts import FilamentChoice, ImportStatus
from filamentry.imports.contracts_adding import (
    Belongs,
    DraftPurpose,
    QuestionCode,
    ShapeMatch,
    ShownStatus,
    WaitingFor,
)
from filamentry.imports.models import ImportRecord, ModelDraft, Plate
from filamentry.imports.receiving import HandedIn, LookedAt
from filamentry.imports.schemas_adding import (
    BelongsTo,
    DraftChangeIn,
    DraftFileOut,
    ModelDraftOut,
    NewModelDraftIn,
    PlateOutcomeOut,
    QuestionOut,
    ReviewOut,
    RevisionWords,
    SavedDraftOut,
    SaveModelDraftIn,
)
from filamentry.library import service as library
from filamentry.library.contracts import FileRole


def create(session: Session, new: NewModelDraftIn) -> UUID:
    if not library.parts_of(session, new.model_id):
        raise NotFoundError("This model does not exist.")

    if new.revision_id is not None:
        ref = library.revision_refs(session, [new.revision_id]).get(new.revision_id)

        if ref is None or ref.model_id != new.model_id or ref.is_deleted:
            raise NotFoundError("This revision does not belong to the model.")

    if new.plate_id is not None:
        new_plate.find_plate(session, new.model_id, new.plate_id)

    draft = ModelDraft(
        model_id=new.model_id,
        purpose=new.purpose,
        revision_id=new.revision_id,
        plate_id=new.plate_id,
        for_filaments=[one.model_dump() for one in new.for_filament] if new.for_filament else None,
        draft={},
    )
    session.add(draft)
    session.flush()

    return draft.id


def _load(session: Session, draft_id: UUID, *, lock: bool = False) -> ModelDraft:
    session.flush()
    draft = session.get(ModelDraft, draft_id, with_for_update=lock, populate_existing=lock)

    if draft is None:
        raise NotFoundError("This form was closed. Add the files again.")

    return draft


def _open(session: Session, draft_id: UUID) -> ModelDraft:
    draft = _load(session, draft_id, lock=True)

    if draft.saved_at is not None:
        raise ConflictError("These files were added already.", code="already_added")

    return draft


def _records(session: Session, draft: ModelDraft) -> list[ImportRecord]:
    return list(
        session.scalars(
            select(ImportRecord)
            .where(ImportRecord.model_draft_id == draft.id)
            .order_by(ImportRecord.id)
        )
    )


def add_file(session: Session, draft_id: UUID, stream: BinaryIO, found: LookedAt) -> HandedIn:
    draft = _open(session, draft_id)
    role = receiving.role_of(stream, found)
    stored = receiving.store(session, stream)

    # The same file twice in one form is one file.
    for record in _records(session, draft):
        if record.stored_file_id == stored.id:
            _take_back_in(draft, record)
            return HandedIn(id=record.id)

    record = receiving.new_record(
        session, stored, found, role, drop_id=draft.id, model_draft_id=draft.id
    )
    draft.updated_at = utc_now()

    return HandedIn(id=record.id)


def _take_back_in(draft: ModelDraft, record: ImportRecord) -> None:
    """A file that was taken out of the form and is chosen again counts again."""
    left_out = draft.draft.get("left_out_files", [])

    if str(record.id) not in left_out:
        return

    others = [one for one in left_out if one != str(record.id)]
    draft.draft = {**draft.draft, "left_out_files": others}
    draft.updated_at = utc_now()


def change(session: Session, draft_id: UUID, change: DraftChangeIn) -> None:
    draft = _open(session, draft_id)
    draft.check_version(change.version)
    draft.draft = drafts.changed(draft.draft, change)
    draft.updated_at = utc_now()

    if "ticks" in change.changes.model_fields_set and not _being_read(_records(session, draft)):
        _, basis = _look_ahead(session, draft, None)
        draft.draft = {**draft.draft, drafts.TICK_BASIS: basis}


def drop(session: Session, draft_id: UUID) -> None:
    session.flush()
    draft = session.get(ModelDraft, draft_id, with_for_update=True)

    # Closed already, or gone after a day.
    if draft is not None:
        discarding.drop_model_draft(session, draft)


# --- Reading --------------------------------------------------------------------------------------


def show(session: Session, draft_id: UUID) -> ModelDraftOut:
    draft = _load(session, draft_id)
    records = _records(session, draft)

    if draft.saved_at is not None or not records or _being_read(records):
        waiting = [WaitingFor.READING] if _being_read(records) else [WaitingFor.NOTHING_TO_ADD]
        shown = _empty(waiting)
    else:
        shown, _ = _look_ahead(session, draft, None)

    return ModelDraftOut(
        id=draft.id,
        model_id=draft.model_id,
        version=draft.version,
        draft=drafts.draft_in(draft.draft),
        files=[_file_out(session, draft, record) for record in records],
        questions=shown.questions,
        outcomes=shown.plates,
        revisions=shown.revisions,
        can_save=shown.can_save,
        waiting_for=shown.waiting_for,
        outcome_key=shown.outcome_key,
        ticks_cleared=shown.ticks_cleared,
    )


def _being_read(records: Sequence[ImportRecord]) -> bool:
    return any(record.status in receiving.BEING_READ for record in records)


def _file_out(session: Session, draft: ModelDraft, record: ImportRecord) -> DraftFileOut:
    known = belonging.models_with_bytes(session, record)

    return DraftFileOut(
        id=record.id,
        name=record.file_name,
        state=(
            ShownStatus.ADDED
            if record.status == ImportStatus.DONE
            else incoming_list.shown_status(record, None)
        ),
        problem_code=record.reason_code,
        type=(record.found or {}).get("container") or record.role,
        is_printable=record.role == FileRole.MODEL,
        same_as=known[0] if known else None,
    )


def _empty(waiting_for: list[WaitingFor]) -> ReviewOut:
    return review.with_key(
        ReviewOut(
            questions=[],
            parts=[],
            plates=[],
            revisions=[],
            can_save=False,
            waiting_for=waiting_for,
            outcome_key="",
        )
    )


# --- Filing ---------------------------------------------------------------------------------------


def _other_shape_question(
    session: Session, draft: ModelDraft, record: ImportRecord
) -> QuestionOut | None:
    """A shape that is neither equal nor close to one of the model: the owner says what it is."""
    parsed = pairing.parsed_of(record)

    if record.role != FileRole.MODEL or parsed is None or filing.is_slice_only(parsed):
        return None

    if draft.purpose == DraftPurpose.REVISION:
        return None

    place = belonging.question_about_place(session, record, only_model_id=draft.model_id)

    if place is not None and any(choice.match for choice in place.choices):
        return None

    return belonging.question_about_other_shape(session, record, draft.model_id, draft.revision_id)


def _asked_shapes(
    session: Session, draft: ModelDraft, records: Sequence[ImportRecord]
) -> set[UUID]:
    """The files that the answer about another shape is about. The form holds one answer, and it
    names the revision from before, so the other files must not simply follow it."""
    answers = drafts.draft_in(draft.draft)
    chosen = answers.belongs_to

    if chosen is None or chosen.kind not in (Belongs.REVISION, Belongs.NEW_REVISION):
        return set()

    return {
        record.id
        for record in records
        if record.id not in answers.left_out_files
        and _other_shape_question(session, draft, record) is not None
    }


def _place_beside(
    session: Session, draft: ModelDraft, record: ImportRecord, revision_id: UUID | None
) -> BelongsTo | None:
    """A file that comes along with the asked one. None: the answer counts for it too.

    ``revision_id``: the revision that the asked file went to.
    """
    parsed = pairing.parsed_of(record)

    if record.role != FileRole.MODEL or parsed is None:
        return None

    if filing.is_slice_only(parsed):
        if revision_id is None:
            return None

        whole_model = BelongsTo(
            kind=Belongs.WHOLE_MODEL, model_id=draft.model_id, revision_id=revision_id
        )

        if draft.plate_id is not None and len(parsed.plates) == 1:
            on_plate = {"kind": Belongs.PLATE, "plate_id": draft.plate_id}

            return whole_model.model_copy(update=on_plate)

        return whole_model

    # A shape that the model has is still recognised as the revision it is.
    known = belonging.question_about_place(session, record, only_model_id=draft.model_id)

    if known is None or not any(choice.match is ShapeMatch.SAME for choice in known.choices):
        return None

    return known.suggested if known.code in _SETTLED else None


def _place(
    session: Session, draft: ModelDraft, record: ImportRecord
) -> tuple[BelongsTo, QuestionOut | None]:
    """Where this file goes on the model, and the question when the form can't say it."""
    chosen = drafts.draft_in(draft.draft).belongs_to
    revision_id = draft.revision_id
    whole_model = BelongsTo(kind=Belongs.WHOLE_MODEL, model_id=draft.model_id)

    if record.role != FileRole.MODEL:
        return whole_model, None

    if chosen is not None:
        return chosen.model_copy(update={"model_id": draft.model_id}), None

    parsed = pairing.parsed_of(record)

    if parsed is None:
        return whole_model.model_copy(update={"revision_id": revision_id}), None

    if filing.is_slice_only(parsed):
        if draft.plate_id is not None and len(parsed.plates) == 1:
            on_plate = {"kind": Belongs.PLATE, "plate_id": draft.plate_id}

            return whole_model.model_copy(update=on_plate), None

        if len(parsed.plates) > 1:
            return whole_model.model_copy(update={"kind": Belongs.PROJECT}), None
    elif draft.purpose == DraftPurpose.REVISION:
        return whole_model.model_copy(update={"kind": Belongs.NEW_REVISION}), None

    question = belonging.question_about_place(session, record, only_model_id=draft.model_id)

    # A shape that is neither equal nor close to one of the model: the owner says what it is.
    if question is None or not any(choice.match for choice in question.choices):
        other = belonging.question_about_other_shape(session, record, draft.model_id, revision_id)

        if other is not None:
            return whole_model, other

    if question is None:
        # A shape that looks like nothing here: a new revision or part, asked per shape.
        kind = Belongs.WHOLE_MODEL if filing.is_slice_only(parsed) else Belongs.NEW_REVISION

        return whole_model.model_copy(update={"kind": kind}), None

    is_certain = question.suggested is not None and question.code in _SETTLED

    return question.suggested or whole_model, None if is_certain else question


# The form names the model, so an equal shape or the same project needs no question there.
_SETTLED = frozenset(
    {
        QuestionCode.SAME_SHAPE,
        QuestionCode.SAME_PROJECT,
        QuestionCode.SHAPE_FOR_MODEL,
    }
)


def _in_order(records: Sequence[ImportRecord]) -> list[ImportRecord]:
    """Shapes and projects first: a sliced file is compared with the plates they bring."""

    def rank(record: ImportRecord) -> tuple[int, UUID]:
        parsed = pairing.parsed_of(record)

        if record.role != FileRole.MODEL:
            return 2, record.id

        return int(parsed is not None and filing.is_slice_only(parsed)), record.id

    return sorted((one for one in records if one.gone_at is None), key=rank)


def _file_all(
    session: Session, actor: Actor, draft: ModelDraft, words: RevisionWords | None
) -> review.Filed:
    """Every file of the form, one after the other, and then their figures together."""
    answers = drafts.draft_in(draft.draft)
    answers = answers.model_copy(update={"revision": words or answers.revision})
    records = _records(session, draft)
    _lock(session, draft, records)
    before = settling.model_before(session, draft.model_id)
    total = Applied(model_id=draft.model_id)
    asked = _asked_shapes(session, draft, records)
    asked_went_to: UUID | None = None

    for record in _in_order(records):
        if record.id in answers.left_out_files:
            continue

        place, question = _place(session, draft, record)

        if asked and record.id not in asked:
            place = _place_beside(session, draft, record, asked_went_to) or place

        if question is not None:
            total.questions.append(question)
            total.waiting_for.add(WaitingFor.ANSWER)

        if question is not None and question.suggested is None:
            continue

        subject = Subject(
            record,
            answers.model_copy(update={"belongs_to": place}),
            for_filaments=_filaments_of(draft),
        )
        total.add(applying.apply(session, actor, subject))

        if record.id in asked:
            asked_went_to = record.revision_id

    return review.outcome(
        session, actor, answers, total, before, tick_basis=drafts.basis_in(draft.draft)
    )


def _lock(session: Session, draft: ModelDraft, records: Sequence[ImportRecord]) -> None:
    """All of the files are filed in one transaction, so every lock comes before the first one."""
    for record in records:
        locks.lock_files(session, record.id)

    locks.lock_model(session, draft.model_id)


def _filaments_of(draft: ModelDraft) -> tuple[FilamentChoice, ...] | None:
    """The form was opened for another filament than the plate has."""
    if draft.for_filaments is None:
        return None

    return tuple(FilamentChoice(**one) for one in draft.for_filaments)


def _look_ahead(
    session: Session, draft: ModelDraft, words: RevisionWords | None
) -> tuple[ReviewOut, str]:
    return review.taken_back(session, lambda: _file_all(session, OWNER, draft, words))


def save(session: Session, actor: Actor, draft_id: UUID, choice: SaveModelDraftIn) -> SavedDraftOut:
    adding.one_at_a_time(session)
    draft = _open(session, draft_id)
    draft.check_version(choice.version)
    records = _records(session, draft)
    _lock(session, draft, records)

    if _being_read(records):
        raise ConflictError("These files are still being read.", code="being_read")

    # The label, the note and "Use this one from now on" stand in the form itself. They change no
    # figures, except that a revision which isn't used now makes nothing old.
    shown, _ = _look_ahead(session, draft, None)

    if shown.outcome_key != choice.outcome_key:
        raise ConflictError(
            "This changed while you were looking. Check the choices again.", code="outcome_changed"
        )

    before = settling.model_before(session, draft.model_id)
    filed = _file_all(session, actor, draft, choice.revision)
    adding.require_savable(filed.review)
    draft.saved_at = utc_now()
    session.flush()

    return SavedDraftOut(
        model_id=draft.model_id,
        revision_ids=review.revision_ids_since(session, draft.model_id, before.revision_ids),
        files=[one.model_file_id for one in filed.applied.filed if one.model_file_id],
        plates=[
            plate_id
            for plate in filed.review.plates
            if plate.is_in_file
            and (plate_id := plate.plate_id or _plate_with(session, draft.model_id, plate))
        ],
    )


def _plate_with(session: Session, model_id: UUID, outcome: PlateOutcomeOut) -> UUID | None:
    return session.scalar(
        select(Plate.id).where(
            Plate.model_id == model_id,
            Plate.slicer_plate_id == outcome.number,
            Plate.archived_at.is_(None),
        )
    )
