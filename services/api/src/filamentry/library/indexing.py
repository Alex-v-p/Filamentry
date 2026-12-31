"""Keeps the lexical index of one model up to date, in the transaction that changed it."""

from collections.abc import Collection, Iterator
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import delete, insert, or_, select
from sqlalchemy.orm import Session

from filamentry.core.ids import new_id
from filamentry.library.contracts import TagState
from filamentry.library.filaments import needed_filaments
from filamentry.library.models import (
    Alias,
    FitRecord,
    Model,
    ModelFile,
    Part,
    Revision,
    SearchWord,
    SourceLink,
    Tag,
)
from filamentry.library.records import get_model
from filamentry.library.text import words

# Suggested and rejected tags are not yet, or no longer, the owner's words.
VISIBLE_TAG_STATES = (TagState.MANUAL, TagState.ACCEPTED, TagState.LOCKED)


class SearchableText(NamedTuple):
    field: str  # what search results report
    value: str | None
    part_id: UUID | None = None


def _searchable_texts(session: Session, model: Model) -> Iterator[SearchableText]:
    """Every text that D1, "Search", names. Which print or printer it was is found by filters."""
    yield SearchableText("name", model.name)
    yield SearchableText("notes", model.description)
    yield SearchableText("notes", model.notes)
    yield SearchableText("creator", model.creator)
    yield SearchableText("creator", model.attribution)
    yield SearchableText("licence", model.licence)
    yield SearchableText("source", model.origin)

    for link in session.scalars(select(SourceLink).where(SourceLink.model_id == model.id)):
        yield SearchableText("source", link.url)
        yield SearchableText("source", link.label)

    for alias in session.scalars(select(Alias).where(Alias.model_id == model.id)):
        yield SearchableText("alias", alias.label)

    for tag in session.scalars(
        select(Tag).where(Tag.model_id == model.id, Tag.state.in_(VISIBLE_TAG_STATES))
    ):
        yield SearchableText("tag", tag.label)

    parts = session.scalars(
        select(Part).where(Part.model_id == model.id, Part.archived_at.is_(None))
    ).all()

    for part in parts:
        yield SearchableText("part", part.name, part.id)

    revisions = session.scalars(
        select(Revision).where(
            Revision.part_id.in_([part.id for part in parts]), Revision.archived_at.is_(None)
        )
    ).all()
    revision_ids = [revision.id for revision in revisions]

    for revision in revisions:
        yield SearchableText("notes", revision.notes)

    for record in session.scalars(select(FitRecord).where(FitRecord.revision_id.in_(revision_ids))):
        yield SearchableText("notes", record.note)

    for reference in session.scalars(
        select(ModelFile).where(
            ModelFile.model_id == model.id,
            or_(ModelFile.revision_id.is_(None), ModelFile.revision_id.in_(revision_ids)),
        )
    ):
        yield SearchableText("file", reference.display_name)

    for filament in needed_filaments(session, [model.id])[model.id]:
        yield SearchableText("material", filament.material)
        yield SearchableText("material", filament.colour_name)


def reindex_tags(session: Session, model_ids: Collection[UUID]) -> None:
    """Only the tags, for locked models: quick enough for hundreds of them in one request."""
    session.flush()
    tags = session.execute(
        select(Tag.model_id, Tag.label).where(
            Tag.model_id.in_(model_ids), Tag.state.in_(VISIBLE_TAG_STATES)
        )
    )
    rows = [
        {"id": new_id(), "model_id": model_id, "field": "tag", "value": label, "word": word}
        for model_id, label in tags
        for word in dict.fromkeys(words(label))
    ]
    session.execute(
        delete(SearchWord).where(SearchWord.model_id.in_(model_ids), SearchWord.field == "tag")
    )

    if rows:
        session.execute(insert(SearchWord), rows)


def reindex(session: Session, model_id: UUID) -> None:
    session.flush()
    # The lock keeps two changes of one model from both inserting their words.
    model = get_model(session, model_id, lock=True)
    rows = [
        {
            "id": new_id(),
            "model_id": model.id,
            "field": text.field,
            "value": text.value,
            "part_id": text.part_id,
            "word": word,
        }
        for text in dict.fromkeys(_searchable_texts(session, model))
        if text.value
        for word in dict.fromkeys(words(text.value))
    ]
    session.execute(delete(SearchWord).where(SearchWord.model_id == model.id))

    if rows:
        session.execute(insert(SearchWord), rows)
