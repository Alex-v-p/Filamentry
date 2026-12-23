"""Puts the response bodies together from the library's tables."""

from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.library.catalogue import alias_labels
from filamentry.library.contracts import FileRole, FitResult, LibraryQuery, TagState
from filamentry.library.files import file_facts, size_in_mm
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.memberships import collection_names
from filamentry.library.models import (
    Collection,
    CollectionMember,
    FileFacts,
    Model,
    ModelFile,
    Part,
    PrintRecord,
    SourceLink,
    StoredFile,
    Tag,
)
from filamentry.library.parts import suggest_first_part_name
from filamentry.library.records import get_model
from filamentry.library.revisions import check_same_model
from filamentry.library.schemas import (
    ArchivedPart,
    BestRevision,
    ComparedSide,
    Comparison,
    Copies,
    FileOut,
    FitOut,
    ModelDetail,
    ModelSummary,
    PartOut,
    PrintOut,
    RevisionOut,
    SameFile,
    Size,
    SourceOut,
    TagOut,
)
from filamentry.library.search import matching
from filamentry.library.standings import (
    PartStanding,
    RevisionStanding,
    load_standings,
    load_unknown_contents,
    model_is_proven,
)


def print_out(record: PrintRecord) -> PrintOut:
    return PrintOut.model_validate(record, from_attributes=True)


def _size(facts: FileFacts | None) -> Size | None:
    sides = size_in_mm(facts)

    return None if sides is None else Size(x=sides[0], y=sides[1], z=sides[2])


def _file_outs(session: Session, references: Sequence[ModelFile]) -> list[FileOut]:
    stored_ids = [reference.stored_file_id for reference in references]
    stored = {
        row.id: row
        for row in session.scalars(select(StoredFile).where(StoredFile.id.in_(stored_ids)))
    }
    facts = file_facts(session, stored_ids)
    outs = []

    for reference in references:
        found = facts.get(reference.stored_file_id)
        outs.append(
            FileOut(
                id=reference.id,
                stored_file_id=reference.stored_file_id,
                revision_id=reference.revision_id,
                display_name=reference.display_name,
                role=FileRole(reference.role),
                size_bytes=stored[reference.stored_file_id].size_bytes,
                sha256=stored[reference.stored_file_id].sha256,
                missing_since=reference.missing_since,
                size_mm=_size(found),
                unit=found.unit if found else None,
                unit_provenance=found.unit_provenance if found else None,
                parse_problem=found.problem if found else None,
            )
        )

    return outs


def _references(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, list[ModelFile]]:
    by_model: dict[UUID, list[ModelFile]] = defaultdict(list)

    for reference in session.scalars(
        select(ModelFile)
        .where(ModelFile.model_id.in_(model_ids))
        .order_by(ModelFile.created_at, ModelFile.id)
    ):
        by_model[reference.model_id].append(reference)

    return by_model


def _preferred_files(
    references: Sequence[ModelFile], parts: Sequence[PartStanding]
) -> list[ModelFile]:
    """The files that picture the model: of the revisions in use first, models before images."""
    in_use = {part.best.revision.id for part in parts if part.best}
    pictured = [ref for ref in references if ref.role in (FileRole.MODEL, FileRole.IMAGE)]

    return sorted(
        pictured,
        key=lambda ref: (ref.revision_id not in in_use, ref.role != FileRole.MODEL),
    )


def summaries(
    session: Session, model_ids: Sequence[UUID], matched: dict[UUID, dict[str, str]]
) -> list[ModelSummary]:
    models = {
        model.id: model for model in session.scalars(select(Model).where(Model.id.in_(model_ids)))
    }
    standings = load_standings(session, model_ids)
    unknown_contents = load_unknown_contents(session, model_ids)
    references = _references(session, model_ids)
    facts = file_facts(
        session, [ref.stored_file_id for refs in references.values() for ref in refs]
    )
    linked = set(
        session.scalars(select(SourceLink.model_id).where(SourceLink.model_id.in_(model_ids)))
    )
    tags: dict[UUID, list[str]] = defaultdict(list)
    collections: dict[UUID, list[str]] = defaultdict(list)

    for model_id, label in session.execute(
        select(Tag.model_id, Tag.label)
        .where(Tag.model_id.in_(model_ids), Tag.state.in_(VISIBLE_TAG_STATES))
        .order_by(Tag.key)
    ):
        tags[model_id].append(label)

    for model_id, name in session.execute(
        select(CollectionMember.model_id, Collection.name)
        .join(Collection, Collection.id == CollectionMember.collection_id)
        .where(CollectionMember.model_id.in_(model_ids))
        .order_by(Collection.key)
    ):
        collections[model_id].append(name)

    items = []

    for model_id in model_ids:
        model = models[model_id]
        parts = standings.get(model_id, [])
        files = references.get(model_id, [])
        pictured = _preferred_files(files, parts)
        sizes = [size for ref in pictured if (size := _size(facts.get(ref.stored_file_id)))]
        unknown_prints = [
            record for record in unknown_contents.get(model_id, []) if not record.simulated
        ]
        prints = [
            record for part in parts for item in part.revisions for record in item.real_prints
        ]
        prints += unknown_prints
        # Undated history counts as the oldest.
        latest = max(
            prints,
            key=lambda record: (
                record.finished_at is not None,
                record.finished_at or record.created_at,
                record.id,
            ),
            default=None,
        )
        items.append(
            ModelSummary(
                id=model.id,
                name=model.name,
                collections=collections[model.id],
                tags=tags[model.id],
                favourite=model.favourited_at is not None,
                archived=model.archived_at is not None,
                is_simple=len(parts) == 1,
                proven=model_is_proven(parts),
                best_revisions=[
                    BestRevision(
                        part_id=part.part.id,
                        part_name=part.part.name,
                        revision_id=part.best.revision.id,
                        revision_label=part.best.revision.label,
                        fit=part.best.fit,
                        is_proven=part.best.fit is FitResult.FIT_CONFIRMED,
                    )
                    for part in parts
                    if part.best
                ],
                size_mm=sizes[0] if sizes else None,
                preview_file_id=pictured[0].stored_file_id if pictured else None,
                has_files=bool(files),
                link_only=not files and model.id in linked,
                # One print can have several records: one per part on its plate.
                print_count=len({record.attempt_id or record.id for record in prints}),
                prints_with_unknown_contents=len(unknown_prints),
                last_print=print_out(latest) if latest else None,
                matched=matched.get(model.id, {}),
                added_at=model.created_at,
            )
        )

    return items


def list_models(
    session: Session, query: LibraryQuery, *, limit: int, offset: int
) -> tuple[list[ModelSummary], int]:
    ranked = matching(session, query)
    page = ranked[offset : offset + limit]
    items = summaries(
        session,
        [item.model_id for item in page],
        {item.model_id: item.matched for item in page},
    )

    return items, len(ranked)


def _revision_out(item: RevisionStanding, part: PartStanding, files: list[FileOut]) -> RevisionOut:
    revision = item.revision
    best = part.best

    return RevisionOut(
        id=revision.id,
        part_id=revision.part_id,
        label=revision.label,
        notes=revision.notes,
        fit=item.fit,
        is_proven=item.fit is FitResult.FIT_CONFIRMED,
        is_preferred=revision.preferred_at is not None,
        is_best=best is not None and best.revision.id == revision.id,
        archived=revision.archived_at is not None,
        version=revision.version,
        added_at=revision.created_at,
        fit_records=[
            FitOut.model_validate(record, from_attributes=True) for record in item.fit_records
        ],
        files=[file for file in files if file.revision_id == revision.id],
        prints=[print_out(record) for record in item.prints],
        copies=Copies.model_validate(item.copies, from_attributes=True),
    )


def _same_file_elsewhere(
    session: Session, model_id: UUID, references: Sequence[ModelFile]
) -> list[SameFile]:
    stored_ids = [reference.stored_file_id for reference in references]
    others = session.execute(
        select(Model.id, Model.name)
        .join(ModelFile, ModelFile.model_id == Model.id)
        .where(ModelFile.stored_file_id.in_(stored_ids), Model.id != model_id)
        .distinct()
        .order_by(Model.name, Model.id)
    ).all()

    return [
        SameFile(
            model_id=other_id,
            model_name=name,
            collections=collection_names(session, other_id),
        )
        for other_id, name in others
    ]


def _archived_parts(session: Session, model_id: UUID) -> list[ArchivedPart]:
    """Parts the owner can restore. Merged parts are empty for good and are left out."""
    parts = session.scalars(
        select(Part)
        .where(
            Part.model_id == model_id,
            Part.archived_at.is_not(None),
            Part.merged_into_id.is_(None),
        )
        .order_by(Part.position, Part.id)
    )

    return [ArchivedPart.model_validate(part, from_attributes=True) for part in parts]


def model_detail(session: Session, model_id: UUID) -> ModelDetail:
    model = get_model(session, model_id)
    parts = load_standings(session, [model.id]).get(model.id, [])
    references = _references(session, [model.id]).get(model.id, [])
    files = _file_outs(session, references)
    tags = session.scalars(
        select(Tag)
        .where(Tag.model_id == model.id, Tag.state != TagState.REJECTED)
        .order_by(Tag.key)
    )
    sources = session.scalars(
        select(SourceLink)
        .where(SourceLink.model_id == model.id)
        .order_by(SourceLink.created_at, SourceLink.id)
    )
    unnamed = any(part.part.name is None for part in parts)

    return ModelDetail(
        id=model.id,
        version=model.version,
        name=model.name,
        description=model.description,
        creator=model.creator,
        origin=model.origin,
        licence=model.licence,
        attribution=model.attribution,
        notes=model.notes,
        aliases=alias_labels(session, model.id),
        collections=collection_names(session, model.id),
        tags=[
            TagOut(
                tag=tag.label,
                state=tag.state,
                proposal_id=tag.proposal_id,
                origin=tag.origin,
                applied_by=tag.applied_by,
            )
            for tag in tags
        ],
        sources=[SourceOut.model_validate(link, from_attributes=True) for link in sources],
        favourite=model.favourited_at is not None,
        archived=model.archived_at is not None,
        is_simple=len(parts) == 1,
        proven=model_is_proven(parts),
        suggested_part_name=suggest_first_part_name(session, model.id) if unnamed else None,
        parts=[
            PartOut(
                id=part.part.id,
                name=part.part.name,
                quantity=part.part.quantity,
                kind=part.part.kind,
                version=part.part.version,
                is_proven=part.is_proven,
                best_revision_id=part.best.revision.id if part.best else None,
                revisions=[_revision_out(item, part, files) for item in part.revisions],
            )
            for part in parts
        ],
        archived_parts=_archived_parts(session, model.id),
        files=[file for file in files if file.revision_id is None],
        prints_with_unknown_contents=[
            print_out(record)
            for record in load_unknown_contents(session, [model.id]).get(model.id, [])
        ],
        same_file_as=_same_file_elsewhere(session, model.id, references),
        added_at=model.created_at,
    )


def _compared_side(
    session: Session, part: PartStanding, item: RevisionStanding, references: Sequence[ModelFile]
) -> ComparedSide:
    own = [ref for ref in references if ref.revision_id == item.revision.id]
    facts = file_facts(session, [ref.stored_file_id for ref in own])
    sizes = [size for ref in own if (size := _size(facts.get(ref.stored_file_id)))]

    return ComparedSide(
        revision_id=item.revision.id,
        part_name=part.part.name,
        label=item.revision.label,
        notes=item.revision.notes,
        fit=item.fit,
        fit_note=item.fit_records[-1].note if item.fit_records else None,
        size_mm=sizes[0] if sizes else None,
        materials=sorted({record.material for record in item.real_prints if record.material}),
        prints=[print_out(record) for record in item.prints],
    )


def comparison(session: Session, first_id: UUID, second_id: UUID) -> Comparison:
    """Two revisions of one model, side by side."""
    model = check_same_model(session, first_id, second_id)
    references = _references(session, [model.id]).get(model.id, [])
    # Archived parts are left out by the standings, so their revisions cannot be compared.
    by_revision = {
        item.revision.id: (part, item)
        for part in load_standings(session, [model.id]).get(model.id, [])
        for item in part.revisions
    }
    if first_id not in by_revision or second_id not in by_revision:
        raise ConflictError("Restore the part before comparing its revisions.")

    first = _compared_side(session, *by_revision[first_id], references)
    second = _compared_side(session, *by_revision[second_id], references)
    difference = None

    if first.size_mm and second.size_mm:
        difference = Size(
            x=second.size_mm.x - first.size_mm.x,
            y=second.size_mm.y - first.size_mm.y,
            z=second.size_mm.z - first.size_mm.z,
        )

    return Comparison(first=first, second=second, size_difference_mm=difference)
