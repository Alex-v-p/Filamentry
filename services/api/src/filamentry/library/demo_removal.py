"""What the library module has of the demo data: counting it and taking it away.

No history entry: the demo module writes one for loading and removing as a whole. A model says
itself that it is a sample. Tags, collections and saved searches are shared between the sample
models and the owner's own, so they carry no mark: the demo module remembers the IDs of the ones
that loading made (``Shared``), and one that something of the owner uses stays.
"""

from collections.abc import Collection as Some
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, delete, func, select, update
from sqlalchemy.orm import Session

from filamentry.core.listeners import announce
from filamentry.library.deletion import ModelDeleted, _delete_rows, _revisions_of
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.models import (
    Collection,
    CollectionMember,
    FitRecord,
    Model,
    ModelFile,
    Part,
    PrintRecord,
    Revision,
    SavedSearch,
    SourceLink,
    Tag,
    TagName,
)
from filamentry.library.saved_searches import searches_with
from filamentry.library.unused_files import remove_unused


@dataclass(frozen=True)
class DemoModels:
    # Not archived, and archived.
    models: int
    archived: int
    own_models: int  # archived ones too


@dataclass(frozen=True)
class AddedToModel:
    """What the owner added to a sample model. It goes with that model."""

    model_id: UUID
    name: str
    files: int
    revisions: int
    tags: int
    links: int
    has_note: bool


@dataclass(frozen=True)
class Shared:
    """IDs of what sample models and own ones can both use."""

    tag_names: frozenset[UUID]
    collections: frozenset[UUID]
    saved_searches: frozenset[UUID]


def has_own_models(session: Session) -> bool:
    """An archived one still counts."""
    return session.scalar(select(Model.id).where(Model.is_demo.is_(False)).limit(1)) is not None


def count_demo(session: Session) -> DemoModels:
    is_own = Model.is_demo.is_(False)
    is_archived = Model.archived_at.is_not(None)
    present, archived, own = session.execute(
        select(
            func.count().filter(Model.is_demo, ~is_archived),
            func.count().filter(Model.is_demo, is_archived),
            func.count().filter(is_own),
        ).select_from(Model)
    ).one()

    return DemoModels(models=present, archived=archived, own_models=own)


def demo_revisions(session: Session) -> dict[UUID, list[UUID]]:
    """The revisions of every sample model, also of one that has none."""
    model_ids = session.scalars(select(Model.id).where(Model.is_demo).order_by(Model.id))

    return {one: list(session.scalars(_revisions_of(one))) for one in model_ids}


@dataclass(frozen=True)
class SharedBefore:
    """What was there before the demo data is loaded, so that ``made_since`` knows what is new."""

    ids: Shared
    collections_used_at: Mapping[UUID, datetime]


def shared_now(session: Session) -> SharedBefore:
    session.flush()
    used_at = dict(session.execute(select(Collection.id, Collection.last_used_at)).tuples())

    return SharedBefore(
        ids=Shared(
            tag_names=frozenset(session.scalars(select(TagName.id))),
            collections=frozenset(used_at),
            saved_searches=frozenset(session.scalars(select(SavedSearch.id))),
        ),
        collections_used_at=used_at,
    )


def made_since(session: Session, before: SharedBefore) -> Shared:
    """What loading the demo data added. A collection of the owner that got a sample model in it
    stands where it stood in his list: he didn't use it."""
    now = shared_now(session)

    for collection_id, used_at in before.collections_used_at.items():
        session.execute(
            update(Collection)
            .where(Collection.id == collection_id, Collection.last_used_at != used_at)
            .values(last_used_at=used_at)
        )

    return Shared(
        tag_names=now.ids.tag_names - before.ids.tag_names,
        collections=now.ids.collections - before.ids.collections,
        saved_searches=now.ids.saved_searches - before.ids.saved_searches,
    )


def added_by_owner(
    session: Session, since: datetime, sample_notes: Mapping[UUID, str | None]
) -> list[AddedToModel]:
    """Since the demo data was loaded. ``sample_notes`` are the notes that came with the samples."""
    files = _per_model(session, ModelFile, ModelFile.created_at > since)
    links = _per_model(session, SourceLink, SourceLink.created_at > since)
    # Without a proposal behind it: a tag of the AI is no work of the owner.
    tags = _per_model(
        session,
        Tag,
        Tag.created_at > since,
        Tag.state.in_(VISIBLE_TAG_STATES),
        Tag.proposal_id.is_(None),
    )
    revisions = dict(
        session.execute(
            select(Part.model_id, func.count())
            .join(Revision, Revision.part_id == Part.id)
            .where(Revision.created_at > since, Revision.archived_at.is_(None))
            .group_by(Part.model_id)
        ).tuples()
    )
    added = [
        AddedToModel(
            model_id=model.id,
            name=model.name,
            files=files.get(model.id, 0),
            revisions=revisions.get(model.id, 0),
            tags=tags.get(model.id, 0),
            links=links.get(model.id, 0),
            has_note=bool(model.notes) and model.notes != sample_notes.get(model.id),
        )
        for model in session.scalars(
            select(Model).where(Model.is_demo).order_by(func.lower(Model.name), Model.id)
        )
    ]

    return [
        one for one in added if one.files or one.revisions or one.tags or one.links or one.has_note
    ]


def _per_model(
    session: Session,
    table: type[ModelFile] | type[SourceLink] | type[Tag],
    *conditions: ColumnElement[bool],
) -> dict[UUID, int]:
    query = select(table.model_id, func.count()).where(*conditions).group_by(table.model_id)

    return dict(session.execute(query).tuples())


def remove_demo(session: Session, shared: Shared, *, still_used: Some[UUID]) -> None:
    """Last of all modules: until then they can ask which models are samples.

    ``shared`` is what loading the demo data made. ``still_used`` are stored files that another
    module refers to. Bytes go from the disk by a job, after the transaction is stored.
    """
    model_ids = list(session.scalars(select(Model.id).where(Model.is_demo).order_by(Model.id)))
    stored = set(
        session.scalars(select(ModelFile.stored_file_id).where(ModelFile.model_id.in_(model_ids)))
    )

    for model_id in model_ids:
        _delete_rows(session, model_id)
        announce(session, ModelDeleted(model_id))

    _remove_prints_elsewhere(session)
    _remove_shared(session, shared)

    # Only now: two sample models can hold the same file. One that anything else uses stays.
    for stored_id in sorted(stored - set(still_used)):
        remove_unused(session, stored_id)


def _remove_prints_elsewhere(session: Session) -> None:
    """A demo print is only ever of a sample model. If one got to an own model, it goes too."""
    attempts = select(PrintRecord.attempt_id).where(
        PrintRecord.simulated, PrintRecord.attempt_id.is_not(None)
    )
    session.execute(delete(FitRecord).where(FitRecord.attempt_id.in_(attempts)))
    session.execute(delete(PrintRecord).where(PrintRecord.simulated))


def _remove_shared(session: Session, shared: Shared) -> None:
    session.execute(delete(SavedSearch).where(SavedSearch.id.in_(shared.saved_searches)))
    session.flush()

    # The sample models are gone by now, so whatever still uses one of these is the owner's.
    is_used = select(CollectionMember.collection_id)
    unused = session.scalars(
        select(Collection.id).where(
            Collection.id.in_(shared.collections), Collection.id.not_in(is_used)
        )
    ).all()
    session.execute(delete(Collection).where(Collection.id.in_(_not_searched(session, unused))))

    tags = session.scalars(
        select(TagName.id).where(
            TagName.id.in_(shared.tag_names),
            ~select(Tag.id).where(Tag.key == TagName.key).exists(),
        )
    ).all()
    session.execute(delete(TagName).where(TagName.id.in_(_not_searched(session, tags))))
    session.expire_all()


def _not_searched(session: Session, ids: Some[UUID]) -> list[UUID]:
    """Without those that a saved search of the owner filters on."""
    return [one for one in ids if not searches_with(session, one)]
