"""The texts of the library that search by meaning compares: names, other names, tags, notes and
part names (D8, "Search by meaning"). Archived models, parts and revisions are left out."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.models import Alias, FitRecord, Model, Part, Revision, Tag
from filamentry.library.text import STOP_WORDS, WordAt, words_at

# A reason shows the piece that was close, so a long note is compared sentence by sentence.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
_LONGEST_PIECE = 200
# Bounds what one model costs: a very long note is only compared at its start.
_MOST_NOTE_PIECES = 30


@dataclass(frozen=True)
class MeaningSource:
    model_id: UUID
    field: str  # "name", "other_name", "tag", "note" or "part_name"
    text: str


def question_words(question: str) -> list[WordAt]:
    """Find meaningful words using the word search rules, keeping their original positions."""
    typed = words_at(question)

    return [word for word in typed if word.word not in STOP_WORDS] or typed


def meaning_texts(session: Session) -> list[MeaningSource]:
    """Each text of a model once per field."""
    live = select(Model.id).where(Model.archived_at.is_(None))
    found: list[MeaningSource] = []

    for model_id, name in session.execute(
        select(Model.id, Model.name).where(Model.archived_at.is_(None))
    ):
        found.append(MeaningSource(model_id, "name", name))

    for model_id, label in session.execute(
        select(Alias.model_id, Alias.label).where(Alias.model_id.in_(live))
    ):
        found.append(MeaningSource(model_id, "other_name", label))

    # Suggested and rejected tags are not the owner's words.
    for model_id, label in session.execute(
        select(Tag.model_id, Tag.label).where(
            Tag.model_id.in_(live), Tag.state.in_(VISIBLE_TAG_STATES)
        )
    ):
        found.append(MeaningSource(model_id, "tag", label))

    for model_id, part_name in session.execute(
        select(Part.model_id, Part.name).where(
            Part.model_id.in_(live), Part.archived_at.is_(None), Part.name.is_not(None)
        )
    ):
        found.append(MeaningSource(model_id, "part_name", part_name or ""))

    found.extend(_notes(session))

    return list(dict.fromkeys(one for one in found if one.text.strip()))


def last_changes(session: Session) -> dict[UUID, datetime]:
    """Per model that isn't archived, when one of its texts may last have changed."""
    models = select(Model.id, Model.updated_at).where(Model.archived_at.is_(None))
    changed = dict(session.execute(models).tuples().all())
    # Another name changes the model itself.
    of_texts = (
        select(Tag.model_id, Tag.updated_at),
        select(Part.model_id, Part.updated_at),
        select(Part.model_id, Revision.updated_at).join(Revision, Revision.part_id == Part.id),
        select(Part.model_id, FitRecord.created_at)
        .join(Revision, Revision.part_id == Part.id)
        .join(FitRecord, FitRecord.revision_id == Revision.id),
    )

    for query in of_texts:
        for model_id, written_at in session.execute(query):
            if model_id in changed:
                changed[model_id] = max(changed[model_id], written_at)

    return changed


def _notes(session: Session) -> Iterator[MeaningSource]:
    live = Model.archived_at.is_(None)
    notes: dict[UUID, list[str | None]] = {}

    for model_id, description, note in session.execute(
        select(Model.id, Model.description, Model.notes).where(live)
    ):
        notes[model_id] = [description, note]

    of_revisions = (
        select(Part.model_id, Revision.notes, FitRecord.note)
        .join(Revision, Revision.part_id == Part.id)
        .outerjoin(FitRecord, FitRecord.revision_id == Revision.id)
        .where(Part.archived_at.is_(None), Revision.archived_at.is_(None))
        .order_by(Revision.created_at, Revision.id)
    )

    for model_id, revision_note, fit_note in session.execute(of_revisions):
        if model_id in notes:
            notes[model_id] += [revision_note, fit_note]

    for model_id, texts in notes.items():
        pieces = dict.fromkeys(
            piece.strip()[:_LONGEST_PIECE]
            for text in texts
            if text
            for piece in _SENTENCE_END.split(text)
            if piece.strip()
        )

        for piece in list(pieces)[:_MOST_NOTE_PIECES]:
            yield MeaningSource(model_id, "note", piece)
