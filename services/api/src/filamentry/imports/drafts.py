"""What the owner typed and chose for a file so far, saved after every change."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.imports import belonging, pairing, receiving, review
from filamentry.imports.applied import Subject
from filamentry.imports.models import ImportRecord
from filamentry.imports.schemas_adding import DraftChangeIn, ImportDraft, QuestionOut

# Kept beside the draft: what the plates looked like when the owner ticked them.
TICK_BASIS = "tick_basis"

# Another place for the file makes these answers say nothing.
_ABOUT_THE_PLACE = {
    "shapes",
    "files",
    "which_project",
    "shape_sliced",
    "use_new_figures",
    "keep_figures",
    "ticks",
}


def draft_in(data: Mapping[str, Any] | None) -> ImportDraft:
    return ImportDraft.model_validate(
        {field: value for field, value in (data or {}).items() if field != TICK_BASIS}
    )


def basis_in(data: Mapping[str, Any] | None) -> str | None:
    return (data or {}).get(TICK_BASIS)


def changed(data: Mapping[str, Any] | None, change: DraftChangeIn) -> dict[str, Any]:
    """The draft with the fields that were sent, and without the ones that are cleared."""
    if not set(change.clear) <= ImportDraft.model_fields.keys():
        raise InvalidInputError("This draft has no such field.")

    after = dict(data or {})
    sent = change.changes.model_dump(mode="json", exclude_unset=True)
    old_place = after.get("belongs_to")

    if "belongs_to" in sent and sent["belongs_to"] != old_place:
        for field in _ABOUT_THE_PLACE:
            after.pop(field, None)

    after |= sent

    for field in change.clear:
        after.pop(field, None)

    return after


def subject_of(session: Session, record: ImportRecord) -> Subject:
    return Subject(record, draft_in(record.draft), pairing.goes_with(session, record))


def at_suggested_place(subject: Subject, place: QuestionOut | None) -> Subject:
    """What the page shows while the question about the place is open: the proposed answer."""
    if place is None or place.suggested is None:
        return subject

    draft = subject.draft.model_copy(update={"belongs_to": place.suggested})

    return replace(subject, draft=draft)


def change_draft(session: Session, import_id: UUID, change: DraftChangeIn) -> None:
    record = receiving.load_waiting(session, import_id)
    record.check_version(change.version)
    data = changed(record.draft, change)
    record.draft = data
    record.updated_at = utc_now()

    if "ticks" in change.changes.model_fields_set and record.status in receiving.WAITING:
        subject = subject_of(session, record)

        if subject.draft.belongs_to is None:
            subject = at_suggested_place(subject, belonging.question_about_place(session, record))

        # The tick is about the plate as it is now, of the place that the page showed.
        _, basis = review.look_ahead(session, subject)
        record.draft = {**data, TICK_BASIS: basis}
