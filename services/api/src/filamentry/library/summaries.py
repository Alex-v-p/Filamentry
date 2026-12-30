"""One model as the list and the tiles show it."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session, aliased

from filamentry.library.contracts import (
    DerivativeKind,
    Filament,
    FileRole,
    FitResult,
    PartKind,
    PrintOutcome,
    PrintResult,
    Reason,
)
from filamentry.library.filaments import needed_filaments
from filamentry.library.files import file_facts, pictured_files
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.models import (
    Alias,
    Collection,
    CollectionMember,
    Derivative,
    FileFacts,
    Model,
    ModelFile,
    SourceLink,
    Tag,
)
from filamentry.library.old_answers import old_summary
from filamentry.library.outcomes import (
    ModelPrint,
    good_pieces,
    has_open_failure,
    load_prints,
    revisions_to_avoid,
    trouble_of,
)
from filamentry.library.schemas import PrintOut, SameFile
from filamentry.library.schemas_browse import (
    ModelStanding,
    ModelSummary,
    NamedItem,
    PartStandingOut,
    PreviewState,
)
from filamentry.library.shape_files import shape_files_in_use
from filamentry.library.sizes import model_size
from filamentry.library.standings import (
    PartStanding,
    load_standings,
    model_is_proven,
    needed_parts,
)
from filamentry.library.traits import NAME_ORDER, licence_group, source_kind

type _Facts = Mapping[UUID, FileFacts]


@dataclass(frozen=True)
class PlanningModel:
    id: UUID
    is_demo: bool
    is_simple: bool
    has_file: bool
    needed: tuple[PartStandingOut, ...]
    has_good_print: bool
    filaments: tuple[Filament, ...]


def planning_models(session: Session, model_ids: Sequence[UUID]) -> list[PlanningModel]:
    """The library facts needed to decide what to print, without building tile summaries."""
    if not model_ids:
        return []

    has_file = exists().where(ModelFile.model_id == Model.id)
    models = {
        model_id: (is_demo, file_exists)
        for model_id, is_demo, file_exists in session.execute(
            select(Model.id, Model.is_demo, has_file).where(Model.id.in_(model_ids))
        )
    }
    ids = list(models)
    standings = load_standings(session, ids)
    prints = load_prints(session, ids)
    filaments = needed_filaments(session, ids)

    return [
        PlanningModel(
            id=model_id,
            is_demo=models[model_id][0],
            is_simple=len(standings.get(model_id, ())) == 1,
            has_file=models[model_id][1],
            needed=tuple(_part_out(one) for one in needed_parts(standings.get(model_id, []))),
            has_good_print=any(one.result is PrintResult.GOOD for one in prints.get(model_id, ())),
            filaments=filaments[model_id],
        )
        for model_id in model_ids
        if model_id in models
    ]


def model_summaries(
    session: Session,
    model_ids: Sequence[UUID],
    reasons: Mapping[UUID, Sequence[Reason]] | None = None,
) -> list[ModelSummary]:
    """In the given order. The number of queries doesn't grow with the number of models.

    ``reasons`` are those of ``ranked_models``. IDs that don't exist are left out.
    """
    if not model_ids:
        return []

    models = {
        model.id: model for model in session.scalars(select(Model).where(Model.id.in_(model_ids)))
    }
    around = _Surroundings(session, list(models))

    return [
        _summary(models[model_id], around, (reasons or {}).get(model_id, ()))
        for model_id in model_ids
        if model_id in models
    ]


class _Surroundings:
    """What belongs to these models, read once for all of them."""

    def __init__(self, session: Session, model_ids: Sequence[UUID]) -> None:
        self.parts = load_standings(session, model_ids)
        self.prints = load_prints(session, model_ids)
        self.filaments = needed_filaments(session, model_ids)
        self.files = _files(session, model_ids)
        stored_ids = [one.stored_file_id for files in self.files.values() for one in files]
        self.facts = file_facts(session, stored_ids)
        self.shape_files = shape_files_in_use(session, self.parts, self.files, self.facts)
        self.linked = set(
            session.scalars(select(SourceLink.model_id).where(SourceLink.model_id.in_(model_ids)))
        )
        self.with_thumbnail = set(
            session.scalars(
                select(Derivative.stored_file_id).where(
                    Derivative.stored_file_id.in_(stored_ids),
                    Derivative.kind == DerivativeKind.THUMBNAIL,
                )
            )
        )
        # Whether making it failed, for the files that were read and got no picture.
        self.without_thumbnail = {
            stored_id: details.get("failed", False)
            for stored_id, details in session.execute(
                select(Derivative.stored_file_id, Derivative.details).where(
                    Derivative.stored_file_id.in_(stored_ids),
                    Derivative.kind == DerivativeKind.NO_THUMBNAIL,
                )
            )
        }
        self.other_names = other_names_by_model(session, model_ids)
        self.tags = _tags(session, model_ids)
        self.collections = collections_by_model(session, model_ids)
        self.older_with_same_file = _older_with_same_file(session, model_ids)


def _files(session: Session, model_ids: Sequence[UUID]) -> Mapping[UUID, list[ModelFile]]:
    by_model: dict[UUID, list[ModelFile]] = defaultdict(list)

    for reference in session.scalars(
        select(ModelFile)
        .where(ModelFile.model_id.in_(model_ids))
        .order_by(ModelFile.created_at, ModelFile.id)
    ):
        by_model[reference.model_id].append(reference)

    return by_model


def _tags(session: Session, model_ids: Sequence[UUID]) -> Mapping[UUID, list[str]]:
    by_model: dict[UUID, list[str]] = defaultdict(list)

    for model_id, label in session.execute(
        select(Tag.model_id, Tag.label)
        .where(Tag.model_id.in_(model_ids), Tag.state.in_(VISIBLE_TAG_STATES))
        .order_by(Tag.key)
    ):
        by_model[model_id].append(label)

    return by_model


def other_names_by_model(session: Session, model_ids: Sequence[UUID]) -> Mapping[UUID, list[str]]:
    by_model: dict[UUID, list[str]] = defaultdict(list)

    for model_id, label in session.execute(
        select(Alias.model_id, Alias.label).where(Alias.model_id.in_(model_ids)).order_by(Alias.key)
    ):
        by_model[model_id].append(label)

    return by_model


def collections_by_model(
    session: Session, model_ids: Sequence[UUID]
) -> Mapping[UUID, list[NamedItem]]:
    by_model: dict[UUID, list[NamedItem]] = defaultdict(list)

    for model_id, collection_id, name in session.execute(
        select(CollectionMember.model_id, Collection.id, Collection.name)
        .join(Collection, Collection.id == CollectionMember.collection_id)
        .where(CollectionMember.model_id.in_(model_ids))
        .order_by(Collection.name.collate(NAME_ORDER), Collection.id)
    ):
        by_model[model_id].append(NamedItem(id=collection_id, name=name))

    return by_model


def _older_with_same_file(
    session: Session, model_ids: Sequence[UUID]
) -> Mapping[UUID, list[SameFile]]:
    """Models in the library with the same bytes. Only the one that was added later shows it."""
    own_file = aliased(ModelFile)
    own = aliased(Model)
    rows = session.execute(
        select(own.id, Model.id, Model.name)
        .join(own_file, own_file.model_id == own.id)
        .join(Model, Model.id != own.id)
        .where(
            own.id.in_(model_ids),
            Model.archived_at.is_(None),
            (Model.created_at < own.created_at)
            | ((Model.created_at == own.created_at) & (Model.id < own.id)),
            exists().where(
                ModelFile.model_id == Model.id,
                ModelFile.stored_file_id == own_file.stored_file_id,
            ),
        )
        .group_by(own.id, Model.id)
        .order_by(Model.created_at, Model.id)
    ).all()
    collections = collections_by_model(session, [other_id for _, other_id, _ in rows])
    by_model: dict[UUID, list[SameFile]] = defaultdict(list)

    for model_id, other_id, name in rows:
        by_model[model_id].append(
            SameFile(
                model_id=other_id,
                model_name=name,
                collections=[one.name for one in collections[other_id]],
            )
        )

    return by_model


# --- One model ----------------------------------------------------------------------------------


def _summary(model: Model, around: _Surroundings, reasons: Sequence[Reason]) -> ModelSummary:
    parts = around.parts.get(model.id, [])
    files = around.files[model.id]
    prints = around.prints.get(model.id, [])
    only_part = parts[0] if len(parts) == 1 else None
    in_use = {part.best.revision.id for part in parts if part.best}
    pictured = pictured_files(files, in_use)

    return ModelSummary(
        id=model.id,
        name=model.name,
        is_demo=model.is_demo,
        collections=around.collections[model.id],
        tags=around.tags[model.id],
        other_names=around.other_names[model.id],
        favourite=model.favourited_at is not None,
        archived_at=model.archived_at,
        added_at=model.created_at,
        last_opened_at=model.last_opened_at,
        creator=model.creator,
        source_kind=source_kind(model, has_link=model.id in around.linked, has_file=bool(files)),
        licence_group=licence_group(model.licence, model.origin),
        is_simple=only_part is not None,
        proven=model_is_proven(parts),
        standing=_standing(model.id, parts, files, prints, around),
        avoid=revisions_to_avoid(parts),
        set_quantity=only_part.part.quantity if only_part and only_part.part.quantity > 1 else None,
        revisions_with_file=_revisions_with_file(only_part, files) if only_part else None,
        filaments=[
            Filament(one.material, one.colour_name, one.colour_hex)
            for one in around.filaments[model.id]
        ],
        size_mm=(
            model_size(model, only_part, files, around.facts, around.shape_files)
            if only_part
            else None
        ),
        preview_state=_preview_state(model.id, files, pictured, around),
        preview_file_id=pictured[0].stored_file_id if pictured else None,
        last_print=_newest_record(prints),
        reasons=list(reasons),
        **old_summary(parts, prints, reasons),
    )


def _revisions_with_file(part: PartStanding, files: Sequence[ModelFile]) -> int:
    with_file = {one.revision_id for one in files}

    return sum(item.revision.id in with_file for item in part.live_revisions)


def _newest_record(prints: Sequence[ModelPrint]) -> PrintOut | None:
    if not prints:
        return None

    return PrintOut.model_validate(prints[-1].records[0], from_attributes=True)


def _preview_state(
    model_id: UUID,
    files: Sequence[ModelFile],
    pictured: Sequence[ModelFile],
    around: _Surroundings,
) -> PreviewState:
    if not files:
        return PreviewState.LINK_ONLY if model_id in around.linked else PreviewState.NO_FILE

    if not pictured:
        return PreviewState.NO_PREVIEW

    stored_id = pictured[0].stored_file_id

    if stored_id in around.with_thumbnail:
        return PreviewState.READY

    if _is_unreadable(around.facts, stored_id):
        return PreviewState.UNREADABLE

    if stored_id in around.without_thumbnail:
        failed = around.without_thumbnail[stored_id]

        return PreviewState.FAILED if failed else PreviewState.NO_PREVIEW

    # Nothing draws a picture of an image, so none is coming.
    if pictured[0].role != FileRole.MODEL:
        return PreviewState.NO_PREVIEW

    facts = around.facts.get(stored_id)

    # Its size was read, so the file is fine and only the picture went wrong.
    return PreviewState.FAILED if facts and facts.problem else PreviewState.MAKING


def _is_unreadable(facts: _Facts, stored_id: UUID) -> bool:
    found = facts.get(stored_id)

    return found is not None and found.problem is not None and found.size_x is None


# --- How it stands ------------------------------------------------------------------------------


def _standing(
    model_id: UUID,
    parts: Sequence[PartStanding],
    files: Sequence[ModelFile],
    prints: Sequence[ModelPrint],
    around: _Surroundings,
) -> ModelStanding:
    in_use = [_part_out(part) for part in needed_parts(parts)]
    good = [one for one in prints if one.result is PrintResult.GOOD]
    came_out = [one for one in prints if one.result in (PrintResult.GOOD, PrintResult.PARTLY_GOOD)]
    printed = [good_pieces(part.best) if part.best else 0 for part in needed_parts(parts)]
    used = _files_in_use(parts, files)

    return ModelStanding(
        needed_parts=len(in_use),
        in_use=in_use,
        parts_fitting=sum(one.fit is FitResult.FIT_CONFIRMED for one in in_use),
        parts_failed=sum(one.has_failed for one in in_use),
        parts_poor_fit=sum(one.fit is FitResult.POOR_FIT for one in in_use),
        parts_printed=sum(one.is_printed for one in in_use),
        pieces_missing=bool(printed)
        and all(printed)
        and any(count < one.quantity for count, one in zip(printed, in_use, strict=True)),
        plates_unknown_contents=sum(one.has_unknown_pieces for one in came_out),
        failed_unknown_contents=_last_failure_is_unknown(prints),
        good_prints=len(good),
        demo_prints=sum(one.simulated for one in good),
        last_result=prints[-1].result if prints else None,
        has_file=bool(files),
        unreadable_file=any(_is_unreadable(around.facts, one.stored_file_id) for one in used),
        has_holes=_has_holes(used, around.facts),
        same_file_as=around.older_with_same_file[model_id],
    )


def _part_out(part: PartStanding) -> PartStandingOut:
    best = part.best

    return PartStandingOut(
        part_id=part.part.id,
        part_name=part.part.name,
        kind=PartKind(part.part.kind),
        quantity=part.part.quantity,
        revision_id=best.revision.id if best else None,
        revision_label=best.revision.label if best else None,
        fit=best.fit if best else None,
        has_failed=best is not None and has_open_failure(part, best),
        is_printed=best is not None and good_pieces(best) > 0,
        trouble=trouble_of(part),
    )


def _files_in_use(parts: Sequence[PartStanding], files: Sequence[ModelFile]) -> list[ModelFile]:
    """The model files of the needed revisions in use, and those of the whole model."""
    revisions = {part.best.revision.id for part in needed_parts(parts) if part.best}

    return [
        one
        for one in files
        if one.role == FileRole.MODEL and (one.revision_id is None or one.revision_id in revisions)
    ]


def _has_holes(files: Sequence[ModelFile], facts: _Facts) -> bool | None:
    closed = [facts[one.stored_file_id].is_closed for one in files if one.stored_file_id in facts]

    if False in closed:
        return True

    return False if closed and None not in closed and len(closed) == len(files) else None


def _last_failure_is_unknown(prints: Sequence[ModelPrint]) -> bool:
    """A failed print without known parts, and no good print after it."""
    for one in reversed(prints):
        if one.result is PrintResult.GOOD:
            return False

        if one.has_unknown_contents and one.records[0].outcome == PrintOutcome.FAILED:
            return True

    return False
