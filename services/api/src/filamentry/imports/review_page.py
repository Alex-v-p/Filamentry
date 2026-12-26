"""What the page of one file on its way in shows."""

from dataclasses import replace
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.errors import NotFoundError
from filamentry.imports import belonging, drafts, filled_in, incoming_list, pairing, receiving
from filamentry.imports import review as reviews
from filamentry.imports.applied import Subject
from filamentry.imports.contracts_adding import WaitingFor
from filamentry.imports.models import ImportRecord
from filamentry.imports.schemas_adding import ImportDetailOut, QuestionOut, ReviewOut


def detail(session: Session, import_id: UUID) -> ImportDetailOut:
    record = session.get(ImportRecord, import_id)

    if record is not None and record.goes_with_id is not None:
        record = session.get(ImportRecord, record.goes_with_id)

    if record is None or record.model_draft_id is not None:
        raise NotFoundError("This import does not exist.")

    draft = drafts.draft_in(record.draft)
    review, next_question = _review(session, record)
    row = incoming_list.record_row(session, record, next_question.code if next_question else None)

    return ImportDetailOut(
        **row.model_dump(exclude={"goes_with", "found"}),
        goes_with=row.goes_with,
        found=row.found,
        draft=draft,
        filled_in=filled_in.fill_in(record, pairing.parsed_of(record), draft),
        stored_file_id=record.stored_file_id,
        review=review,
        next_question=next_question,
    )


def _review(session: Session, record: ImportRecord) -> tuple[ReviewOut | None, QuestionOut | None]:
    """One question at a time: first where the file belongs, then what comes up there."""
    is_open = record.waits_for_owner and record.gone_at is None

    if not is_open or record.status not in receiving.WAITING:
        return None, None

    subject = drafts.subject_of(session, record)
    place = question_about_place(session, subject)

    if place is not None:
        return review_with_question(session, subject, place), place

    review, _ = reviews.look_ahead(session, subject, drafts.basis_in(record.draft))

    return review, incoming_list.first_open(review, subject.draft)


def question_about_place(session: Session, subject: Subject) -> QuestionOut | None:
    """None: the owner said where the file belongs, or nothing in the library looks like it."""
    if subject.draft.belongs_to is not None:
        return None

    return belonging.question_about_place(session, subject.record)


def review_with_question(session: Session, subject: Subject, place: QuestionOut) -> ReviewOut:
    """The page shows what the suggested answer does, before it is given."""
    if place.suggested is not None:
        draft = subject.draft.model_copy(update={"belongs_to": place.suggested})
        subject = replace(subject, draft=draft)

    review, _ = reviews.look_ahead(session, subject, drafts.basis_in(subject.record.draft))
    waiting_for = sorted({*review.waiting_for, WaitingFor.ANSWER})
    review = review.model_copy(
        update={
            "questions": [place, *review.questions],
            "can_save": False,
            "waiting_for": waiting_for,
        }
    )

    return reviews.with_key(review)
