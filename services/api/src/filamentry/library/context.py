"""Everything the library knows about one model, as evidence for summaries and tags."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.library.catalogue import alias_labels
from filamentry.library.contracts import (
    GeometryFacts,
    ModelContext,
    PartContext,
    PartKind,
    ReportedPrints,
    RevisionContext,
)
from filamentry.library.files import file_facts
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.memberships import collection_names
from filamentry.library.models import FileFacts, ModelFile, Revision, SourceLink, Tag
from filamentry.library.prints import imported_print, print_fact, unknown_contents_print
from filamentry.library.records import get_model
from filamentry.library.sizes import unit_of
from filamentry.library.standings import load_standings, load_unknown_contents, revision_ref


def _geometry(facts: FileFacts, revision: Revision) -> GeometryFacts | None:
    """None for a file that was never measured."""
    if (
        facts.size_x is None
        or facts.size_y is None
        or facts.size_z is None
        or facts.triangle_count is None
    ):
        return None

    unit, provenance = unit_of(facts, revision)

    return GeometryFacts(
        size_x=facts.size_x,
        size_y=facts.size_y,
        size_z=facts.size_z,
        unit=unit,
        unit_provenance=Provenance(provenance) if provenance else None,
        triangle_count=facts.triangle_count,
        component_count=facts.component_count,
        is_closed=facts.is_closed,
    )


def model_context(session: Session, model_id: UUID) -> ModelContext:
    model = get_model(session, model_id)
    references = session.scalars(
        select(ModelFile)
        .where(ModelFile.model_id == model.id)
        .order_by(ModelFile.created_at, ModelFile.id)
    ).all()
    facts = file_facts(session, [reference.stored_file_id for reference in references])
    parts = []

    for standing in load_standings(session, [model.id]).get(model.id, []):
        revisions = []

        for item in standing.kept_revisions:
            if item.revision.archived_at is not None:
                continue

            own = [ref for ref in references if ref.revision_id in item.ids]
            measured = [
                geometry
                for ref in own
                if ref.stored_file_id in facts
                and (geometry := _geometry(facts[ref.stored_file_id], item.revision)) is not None
            ]
            revisions.append(
                RevisionContext(
                    ref=revision_ref(model, standing.part, item.revision),
                    notes=item.revision.notes,
                    file_names=tuple(ref.display_name for ref in own),
                    geometry=tuple(measured),
                    prints=tuple(
                        print_fact(record)
                        for record in item.prints
                        if record.attempt_id is not None
                    ),
                    imported_prints=tuple(
                        imported_print(record)
                        for record in item.prints
                        if record.attempt_id is None
                    ),
                    merged=tuple(revision_ref(model, standing.part, one) for one in item.merged),
                )
            )

        parts.append(
            PartContext(
                part_id=standing.part.id,
                name=standing.part.name,
                quantity=standing.part.quantity,
                kind=PartKind(standing.part.kind),
                revisions=tuple(revisions),
            )
        )

    tags = session.scalars(
        select(Tag.label)
        .where(Tag.model_id == model.id, Tag.state.in_(VISIBLE_TAG_STATES))
        .order_by(Tag.key)
    ).all()
    source_url = session.scalar(
        select(SourceLink.url)
        .where(SourceLink.model_id == model.id)
        .order_by(SourceLink.created_at, SourceLink.id)
        .limit(1)
    )

    return ModelContext(
        model_id=model.id,
        name=model.name,
        description=model.description,
        creator=model.creator,
        origin=model.origin,
        source_url=source_url,
        licence=model.licence,
        notes=model.notes,
        tags=tuple(tags),
        aliases=tuple(alias_labels(session, model.id)),
        collections=tuple(collection_names(session, model.id)),
        parts=tuple(parts),
        prints_with_unknown_contents=tuple(
            unknown_contents_print(record)
            for record in load_unknown_contents(session, [model.id]).get(model.id, [])
        ),
    )


def reported_prints(session: Session, model_ids: Collection[UUID]) -> dict[UUID, ReportedPrints]:
    """The prints of ``model_context``, for many models at once. The number of queries doesn't grow
    with the number of models. A model without any, or that is gone, is left out."""
    wanted = sorted(model_ids)
    standings = load_standings(session, wanted)
    unknown = load_unknown_contents(session, wanted)

    return {
        model_id: ReportedPrints(
            facts=tuple(
                print_fact(record)
                for standing in standings.get(model_id, ())
                for item in standing.kept_revisions
                if item.revision.archived_at is None
                for record in item.prints
                if record.attempt_id is not None
            ),
            with_unknown_contents=frozenset(
                record.attempt_id
                for record in unknown.get(model_id, ())
                if record.attempt_id is not None
            ),
        )
        for model_id in wanted
        if model_id in standings or model_id in unknown
    }
