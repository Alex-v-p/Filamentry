"""Puts the response bodies together from the library's tables."""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.core.plan_port import plan
from filamentry.library.catalogue import alias_labels
from filamentry.library.contracts import FileRole, FitResult, PrintOutcome, TagState
from filamentry.library.files import file_facts, size_in_mm
from filamentry.library.memberships import collection_names
from filamentry.library.models import (
    FileFacts,
    Model,
    ModelFile,
    Part,
    PrintRecord,
    Revision,
    SourceLink,
    StoredFile,
    Tag,
)
from filamentry.library.parts import suggest_first_part_name
from filamentry.library.records import get_model
from filamentry.library.revisions import check_same_model
from filamentry.library.schemas import (
    ArchivedPart,
    ComparedSide,
    Comparison,
    Copies,
    FileOut,
    FitOut,
    ModelDetail,
    PartOut,
    PartPrintOut,
    PrintOut,
    RevisionOut,
    SameFile,
    Size,
    SourceOut,
    TagOut,
)
from filamentry.library.shape_files import shape_files
from filamentry.library.sizes import size_file, size_of, unit_of
from filamentry.library.standings import (
    PartStanding,
    RevisionStanding,
    load_standings,
    load_unknown_contents,
    model_is_proven,
)


def print_out(record: PrintRecord) -> PrintOut:
    return PrintOut.model_validate(record, from_attributes=True)


def last_good_prints(session: Session, revision_ids: Collection[UUID]) -> dict[UUID, PrintOut]:
    """Per revision its newest print with the result Good; one without a date is the oldest.

    A revision that never came out Good is left out. Partly good isn't Good, and a simulated print
    only counts for a sample model. A print of a revision that became one with it counts too.
    """
    counts_for = func.coalesce(Revision.merged_into_id, Revision.id)
    rows = session.execute(
        select(counts_for, PrintRecord)
        .join(Revision, Revision.id == PrintRecord.revision_id)
        .join(Model, Model.id == PrintRecord.model_id)
        .where(
            counts_for.in_(revision_ids),
            PrintRecord.outcome == PrintOutcome.SUCCESS,
            func.coalesce(PrintRecord.copies_failed, 0) == 0,
            Model.is_demo | ~PrintRecord.simulated,
        )
        .ext(distinct_on(counts_for))
        .order_by(
            counts_for,
            PrintRecord.finished_at.desc().nulls_last(),
            PrintRecord.id.desc(),
        )
    )

    return {revision_id: print_out(record) for revision_id, record in rows}


def _size(facts: FileFacts | None, unit: str | None) -> Size | None:
    sides = size_in_mm(facts, unit)

    return None if sides is None else Size(x=sides[0], y=sides[1], z=sides[2])


def _revision_of(file: ModelFile, parts: Sequence[PartStanding]) -> Revision | None:
    """The one whose unit the numbers of the file have. A file of the whole model is also that of
    its only part."""
    if file.revision_id is None:
        return parts[0].best.revision if len(parts) == 1 and parts[0].best else None

    return next(
        (
            one.revision
            for part in parts
            for one in part.kept_revisions
            if file.revision_id in one.ids
        ),
        None,
    )


def _file_outs(
    session: Session, references: Sequence[ModelFile], parts: Sequence[PartStanding]
) -> list[FileOut]:
    stored_ids = [reference.stored_file_id for reference in references]
    stored = {
        row.id: row
        for row in session.scalars(select(StoredFile).where(StoredFile.id.in_(stored_ids)))
    }
    facts = file_facts(session, stored_ids)
    outs = []

    for reference in references:
        found = facts.get(reference.stored_file_id)
        unit, provenance = unit_of(found, _revision_of(reference, parts)) if found else (None, None)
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
                size_mm=_size(found, unit),
                unit=unit,
                unit_provenance=provenance,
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


def _revision_out(
    item: RevisionStanding,
    part: PartStanding,
    files: list[FileOut],
    projects: Mapping[UUID, UUID],
) -> RevisionOut:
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
        files=[file for file in files if file.revision_id in item.ids],
        prints=[
            PartPrintOut(
                **print_out(record).model_dump(),
                project_id=None if record.attempt_id is None else projects.get(record.attempt_id),
            )
            for record in item.prints
        ],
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
    projects = plan().projects_of_prints(
        session,
        {
            record.attempt_id
            for part in parts
            for revision in part.kept_revisions
            for record in revision.prints
            if record.attempt_id is not None
        },
    )
    references = _references(session, [model.id]).get(model.id, [])
    files = _file_outs(session, references, parts)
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
        is_demo=model.is_demo,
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
                revisions=[
                    _revision_out(item, part, files, projects) for item in part.kept_revisions
                ],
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
    shape_file_id = shape_files(session, [item.revision.id]).get(item.revision.id)
    file = size_file(item.revision.id, own, facts, is_only_part=False, shape_file_id=shape_file_id)
    size = size_of(item.revision, facts.get(file.stored_file_id) if file else None).value

    return ComparedSide(
        revision_id=item.revision.id,
        part_name=part.part.name,
        label=item.revision.label,
        notes=item.revision.notes,
        fit=item.fit,
        fit_note=item.fit_records[-1].note if item.fit_records else None,
        size_mm=Size(x=size.x, y=size.y, z=size.z) if size else None,
        materials=sorted({record.material for record in item.counted_prints if record.material}),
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
