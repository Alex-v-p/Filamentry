"""Counts for the filters and the contents list, among the models a query shows."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from uuid import UUID

from sqlalchemy import Select, distinct, func, select
from sqlalchemy.orm import Session

from filamentry.library.contracts import LibraryQuery
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.models import (
    Collection,
    CollectionMember,
    Model,
    Part,
    PrintRecord,
    Revision,
    Tag,
)
from filamentry.library.schemas import FacetCount, Facets
from filamentry.library.search import last_outcome_column, matching
from filamentry.library.standings import load_standings, model_is_proven


def _counts(session: Session, statement: Any) -> list[FacetCount]:
    """The statement selects (value, model id); each model counts once per value."""
    rows = statement.subquery()
    value, model_id = rows.c
    result = session.execute(
        select(value, func.count(distinct(model_id)))
        .where(value.is_not(None))
        .group_by(value)
        .order_by(func.count(distinct(model_id)).desc(), value)
    )

    return [FacetCount(value=str(name), count=count) for name, count in result]


def _of_prints(column: Any, model_ids: Sequence[UUID]) -> Select[Any]:
    return (
        select(column, Part.model_id)
        .join(Revision, Revision.id == PrintRecord.revision_id)
        .join(Part, Part.id == Revision.part_id)
        .where(Part.model_id.in_(model_ids), PrintRecord.simulated.is_(False))
    )


def facets(session: Session, query: LibraryQuery) -> Facets:
    ids = [item.model_id for item in matching(session, query)]
    shown = Model.id.in_(ids)

    def count(*conditions: Any) -> int:
        return session.scalar(select(func.count()).select_from(Model).where(*conditions)) or 0

    proven = sum(model_is_proven(parts) for parts in load_standings(session, ids).values())
    archived = matching(session, replace(query, archived_only=True))

    return Facets(
        total=len(ids),
        favourites=count(shown, Model.favourited_at.is_not(None)),
        recent=count(shown, Model.last_opened_at.is_not(None)),
        archived=len(archived),
        proven=proven,
        tags=_counts(
            session,
            select(Tag.label, Tag.model_id).where(
                Tag.model_id.in_(ids), Tag.state.in_(VISIBLE_TAG_STATES)
            ),
        ),
        collections=_counts(
            session,
            select(Collection.name, CollectionMember.model_id)
            .join(CollectionMember, CollectionMember.collection_id == Collection.id)
            .where(CollectionMember.model_id.in_(ids)),
        ),
        creators=_counts(session, select(Model.creator, Model.id).where(shown)),
        materials=_counts(session, _of_prints(PrintRecord.material, ids)),
        colours=_counts(session, _of_prints(PrintRecord.colour_name, ids)),
        printers=_counts(session, _of_prints(PrintRecord.printer_name, ids)),
        fits=_counts(
            session,
            select(Revision.fit, Part.model_id)
            .join(Part, Part.id == Revision.part_id)
            .where(
                Part.model_id.in_(ids),
                Part.archived_at.is_(None),
                Revision.archived_at.is_(None),
            ),
        ),
        last_outcomes=_counts(
            session, select(last_outcome_column().label("outcome"), Model.id).where(shown)
        ),
    )
