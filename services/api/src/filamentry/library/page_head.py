"""The model itself on its page: its texts, tags, links and what it has to do with other models."""

from collections.abc import Collection, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.library.contracts import TagState
from filamentry.library.editing import editable_values
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.models import Model, ModelFile, SourceLink, Tag
from filamentry.library.related import linked_models
from filamentry.library.schemas import SameFile, SourceOut, TagOut
from filamentry.library.schemas_page import DescriptionOrigin, ModelHead, RelatedModel
from filamentry.library.standings import PartStanding
from filamentry.library.summaries import collections_by_model, other_names_by_model


def model_head(
    session: Session, model: Model, parts: Sequence[PartStanding], references: Sequence[ModelFile]
) -> ModelHead:
    other_names = other_names_by_model(session, [model.id])[model.id]
    collections = collections_by_model(session, [model.id])[model.id]
    tags = _tags(session, model)
    links = session.scalars(
        select(SourceLink)
        .where(SourceLink.model_id == model.id)
        .order_by(SourceLink.created_at, SourceLink.id)
    ).all()
    present = editable_values(
        model,
        other_names=other_names,
        collections=[one.name for one in collections],
        tags=[tag.label for tag in tags if tag.state in VISIBLE_TAG_STATES],
        links=[link.url for link in links],
    )

    return ModelHead(
        id=model.id,
        version=model.version,
        basis=present.basis,
        name=model.name,
        description=model.description,
        description_origin=_description_origin(model, parts),
        notes=model.notes,
        creator=model.creator,
        origin=model.origin,
        licence=model.licence,
        attribution=model.attribution,
        other_names=other_names,
        collections=collections,
        tags=[
            TagOut(
                tag=tag.label,
                state=TagState(tag.state),
                proposal_id=tag.proposal_id,
                origin=tag.origin,
                applied_by=tag.applied_by,
            )
            for tag in tags
        ],
        own_tags_only=model.own_tags_only,
        links=[SourceOut.model_validate(link, from_attributes=True) for link in links],
        related=[
            RelatedModel(
                model_id=one.id, model_name=one.name, is_archived=one.archived_at is not None
            )
            for one in linked_models(session, model.id)
        ],
        same_file=_same_file(session, model.id, {one.stored_file_id for one in references}),
        is_favourite=model.favourited_at is not None,
        is_archived=model.archived_at is not None,
        is_demo=model.is_demo,
        is_simple=len(parts) == 1,
        added_at=model.created_at,
        only_part_id=parts[0].part.id if len(parts) == 1 else None,
    )


def _tags(session: Session, model: Model) -> list[Tag]:
    """In the order in which they were added, the suggested ones behind them."""
    tags = session.scalars(
        select(Tag)
        .where(Tag.model_id == model.id, Tag.state != TagState.REJECTED)
        .order_by(Tag.created_at, Tag.id)
    ).all()
    suggested = [tag for tag in tags if tag.state == TagState.SUGGESTED]

    return [
        *(tag for tag in tags if tag.state != TagState.SUGGESTED),
        *([] if model.own_tags_only else suggested),
    ]


def _description_origin(model: Model, parts: Sequence[PartStanding]) -> DescriptionOrigin | None:
    accepted_at = model.description_accepted_at

    if accepted_at is None or model.description is None:
        return None

    return DescriptionOrigin(
        proposal_id=model.description_proposal_id,
        accepted_at=accepted_at,
        is_out_of_date=any(moment > accepted_at for moment in _moments_added(parts)),
    )


def _moments_added(parts: Sequence[PartStanding]) -> list[datetime]:
    items = [item for part in parts for item in part.revisions]

    return [
        *(item.revision.created_at for item in items),
        *(record.created_at for item in items for record in item.fit_records),
        *(record.created_at for item in items for record in item.prints),
        *(record.created_at for item in items for record in item.unknown_contents),
    ]


def _same_file(
    session: Session, model_id: UUID, stored_file_ids: Collection[UUID]
) -> list[SameFile]:
    """Every other model with exactly the same bytes."""
    others = session.execute(
        select(Model.id, Model.name)
        .join(ModelFile, ModelFile.model_id == Model.id)
        .where(ModelFile.stored_file_id.in_(stored_file_ids), Model.id != model_id)
        .distinct()
        .order_by(Model.name, Model.id)
    ).all()
    collections = collections_by_model(session, [other_id for other_id, _ in others])

    return [
        SameFile(
            model_id=other_id,
            model_name=name,
            collections=[one.name for one in collections[other_id]],
        )
        for other_id, name in others
    ]
