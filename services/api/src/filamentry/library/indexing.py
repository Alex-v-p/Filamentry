"""Keeps the lexical index of one model up to date, in the transaction that changed it."""

from collections.abc import Iterator
from uuid import UUID

from sqlalchemy import delete, insert, or_, select
from sqlalchemy.orm import Session

from filamentry.core.ids import new_id
from filamentry.library.contracts import TagState
from filamentry.library.models import (
    Alias,
    FitRecord,
    Model,
    ModelFile,
    Part,
    PrintRecord,
    Revision,
    SearchWord,
    SourceLink,
    Tag,
)
from filamentry.library.records import get_model
from filamentry.library.text import words

# Suggested and rejected tags are not yet, or no longer, the owner's words.
VISIBLE_TAG_STATES = (TagState.MANUAL, TagState.ACCEPTED, TagState.LOCKED)


def _searchable_texts(session: Session, model: Model) -> Iterator[tuple[str, str | None]]:
    """(field, text) pairs. The field names are what search results report."""
    yield "name", model.name
    yield "description", model.description
    yield "notes", model.notes
    yield "creator", model.creator
    yield "creator", model.attribution
    yield "licence", model.licence
    yield "source", model.origin

    for link in session.scalars(select(SourceLink).where(SourceLink.model_id == model.id)):
        yield "source", link.url
        yield "source", link.label

    for alias in session.scalars(select(Alias).where(Alias.model_id == model.id)):
        yield "alias", alias.label

    for tag in session.scalars(
        select(Tag).where(Tag.model_id == model.id, Tag.state.in_(VISIBLE_TAG_STATES))
    ):
        yield "tag", tag.label

    parts = session.scalars(
        select(Part).where(Part.model_id == model.id, Part.archived_at.is_(None))
    ).all()

    for part in parts:
        yield "part", part.name

    revisions = session.scalars(
        select(Revision).where(
            Revision.part_id.in_([part.id for part in parts]), Revision.archived_at.is_(None)
        )
    ).all()
    revision_ids = [revision.id for revision in revisions]

    for revision in revisions:
        yield "revision", revision.label
        yield "revision notes", revision.notes

    for record in session.scalars(select(FitRecord).where(FitRecord.revision_id.in_(revision_ids))):
        yield "fit notes", record.note

    for reference in session.scalars(
        select(ModelFile).where(
            ModelFile.model_id == model.id,
            or_(ModelFile.revision_id.is_(None), ModelFile.revision_id.in_(revision_ids)),
        )
    ):
        yield "file", reference.display_name

    prints = session.scalars(
        select(PrintRecord)
        .where(
            PrintRecord.model_id == model.id,
            or_(PrintRecord.revision_id.is_(None), PrintRecord.revision_id.in_(revision_ids)),
            PrintRecord.simulated.is_(False),
        )
        .order_by(PrintRecord.finished_at.desc().nulls_last(), PrintRecord.id.desc())
    ).all()

    for print_record in prints:
        yield "material", print_record.material
        yield "material", print_record.colour_name
        yield "printer", print_record.printer_name

    if prints:
        yield "last print", prints[0].outcome


def reindex(session: Session, model_id: UUID) -> None:
    session.flush()
    # The lock keeps two changes of one model from both inserting their words.
    model = get_model(session, model_id, lock=True)
    rows = [
        {"id": new_id(), "model_id": model.id, "field": field, "value": value, "word": word}
        for field, value in dict.fromkeys(_searchable_texts(session, model))
        if value
        for word in dict.fromkeys(words(value))
    ]
    session.execute(delete(SearchWord).where(SearchWord.model_id == model.id))

    if rows:
        session.execute(insert(SearchWord), rows)
