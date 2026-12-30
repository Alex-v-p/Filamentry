"""Everything the page of one model shows that the library knows, read with a fixed number of
queries: it doesn't grow with the revisions, the files or the prints."""

from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.library.contracts import (
    Filament,
    FitReason,
    FitResult,
    MeasuredSize,
    PrintOutcome,
    PrintResult,
    RevisionSize,
    SizeMm,
)
from filamentry.library.files import file_facts
from filamentry.library.models import (
    FileFacts,
    Model,
    ModelFile,
    Part,
    PrintRecord,
)
from filamentry.library.outcomes import load_prints
from filamentry.library.page_head import model_head
from filamentry.library.records import get_model
from filamentry.library.revisions import next_revision_label
from filamentry.library.schemas import ArchivedPart, Size
from filamentry.library.schemas_page import (
    FitAnswer,
    LibraryModelPage,
    MaterialOrigin,
    MaterialOut,
    MeasuredSides,
    PartRow,
    PartsBlock,
    RevisionCard,
    RevisionStatus,
    SizeOut,
)
from filamentry.library.shape_files import shape_files
from filamentry.library.sizes import size_file, size_of, size_without_revision
from filamentry.library.standings import (
    PartStanding,
    RevisionStanding,
    load_standings,
    load_unknown_contents,
)

HAS_PRINTS = "has_prints"
LAST_REVISION = "last_revision"


def model_page(session: Session, model_id: UUID, rev: str | None = None) -> LibraryModelPage:
    """``rev`` is what the address names: the ID of a revision, or its name in a simple model."""
    model = get_model(session, model_id)
    parts = load_standings(session, [model.id]).get(model.id, [])
    files = PageFiles(session, model.id, parts)
    only_part = parts[0] if len(parts) == 1 else None
    in_use = only_part.best if only_part else None
    named = _named(parts, rev, is_simple=only_part is not None)
    shown = named or in_use
    shown_size = None

    if shown is not None:
        shown_size = size_out(files.size_of(shown))
    elif only_part is not None:
        shown_size = size_out(size_without_revision(model))

    return LibraryModelPage(
        model=model_head(session, model, parts, files.references),
        shown=shown.revision.id if shown else None,
        in_use=in_use.revision.id if in_use else None,
        owner_chose=only_part is not None and only_part.chosen is not None,
        rev_missing=rev is not None and named is None,
        revisions=[_card(part, item, files) for part in parts for item in _in_page_order(part)],
        size=shown_size,
        material=material_of(session, model, parts, shown) if only_part or shown else None,
        parts=None if only_part else _parts_block(session, model.id, parts),
        next_revision_label=_next_label(only_part) if only_part else None,
        has_good_print=any(
            one.result in (PrintResult.GOOD, PrintResult.PARTLY_GOOD)
            for one in load_prints(session, [model.id]).get(model.id, ())
        ),
    )


def _named(
    parts: Sequence[PartStanding], rev: str | None, *, is_simple: bool
) -> RevisionStanding | None:
    if rev is None:
        return None

    return next(
        (
            item
            for part in parts
            for item in part.live_revisions
            if str(item.revision.id) == rev.lower()
            or (is_simple and item.revision.label.lower() == rev.lower())
        ),
        None,
    )


def _in_page_order(part: PartStanding) -> list[RevisionStanding]:
    """The one in use first, then the newest first."""
    newest_first = list(reversed(part.live_revisions))

    return sorted(newest_first, key=lambda item: item is not part.best)


def _next_label(part: PartStanding) -> str:
    # The names of those that became one with another come back when the merge is undone.
    merged = [one.label for item in part.live_revisions for one in item.merged]

    return next_revision_label([item.revision.label for item in part.live_revisions], merged)


# --- Files and sizes ------------------------------------------------------------------------------


class PageFiles:
    """The files of one model with what was read from them, and the size of each revision."""

    def __init__(self, session: Session, model_id: UUID, parts: Sequence[PartStanding]) -> None:
        self.references: Sequence[ModelFile] = session.scalars(
            select(ModelFile)
            .where(ModelFile.model_id == model_id)
            .order_by(ModelFile.created_at, ModelFile.id)
        ).all()
        self.facts = file_facts(session, [one.stored_file_id for one in self.references])
        self._is_simple = len(parts) == 1
        self._shape_files = shape_files(
            session, [item.revision.id for part in parts for item in part.live_revisions]
        )

    def view_file(self, item: RevisionStanding) -> ModelFile | None:
        return size_file(
            item.revision.id,
            self.references,
            self.facts,
            is_only_part=self._is_simple,
            shape_file_id=self._shape_files.get(item.revision.id),
        )

    def facts_of(self, item: RevisionStanding) -> FileFacts | None:
        file = self.view_file(item)

        return self.facts.get(file.stored_file_id) if file else None

    def size_of(self, item: RevisionStanding) -> RevisionSize:
        return size_of(item.revision, self.facts_of(item))


def size_out(size: RevisionSize) -> SizeOut:
    return SizeOut(
        value=_size(size.value),
        origin=size.origin,
        set_at=size.set_at,
        per_plate=[Size(x=one.x, y=one.y, z=one.z) for one in size.per_plate],
        in_file=_size(size.in_file),
        in_file_origin=size.in_file_origin,
        measured=_measured(size.measured),
        file_numbers=_size(size.file_numbers),
        mm_per_unit=size.mm_per_unit,
        file_has_unit=size.file_has_unit,
    )


def _size(size: SizeMm | None) -> Size | None:
    return None if size is None else Size(x=size.x, y=size.y, z=size.z)


def _measured(size: MeasuredSize | None) -> MeasuredSides | None:
    return None if size is None else MeasuredSides(x=size.x, y=size.y, z=size.z)


# --- A revision -----------------------------------------------------------------------------------


def status_of(item: RevisionStanding) -> RevisionStatus:
    if item.fit is FitResult.FIT_CONFIRMED:
        return RevisionStatus.FITS

    if item.fit is FitResult.POOR_FIT:
        return RevisionStatus.POOR_FIT

    return RevisionStatus.PRINT_FAILED if item.has_failed else RevisionStatus.NOT_CHECKED


def _is_good(record: PrintRecord) -> bool:
    """A partly good print counts as good; a cancelled one stays cancelled."""
    if record.outcome == PrintOutcome.SUCCESS:
        return True

    return record.outcome == PrintOutcome.FAILED and bool(record.copies_good)


def _card(part: PartStanding, item: RevisionStanding, files: PageFiles) -> RevisionCard:
    revision = item.revision
    prints = item.counted_prints
    good = sum(_is_good(record) for record in prints)
    failed = sum(record.outcome == PrintOutcome.FAILED for record in prints if not _is_good(record))
    cancelled = sum(record.outcome == PrintOutcome.CANCELLED for record in prints)
    view_file = files.view_file(item)

    return RevisionCard(
        id=revision.id,
        part_id=part.part.id,
        label=revision.label,
        note=revision.notes,
        version=revision.version,
        added_at=revision.created_at,
        is_in_use=item is part.best,
        status=status_of(item),
        fit=_fit_answer(item),
        size=size_out(files.size_of(item)),
        prints=good + failed + cancelled,
        prints_good=good,
        prints_failed=failed,
        prints_cancelled=cancelled,
        last_print_material=prints[-1].material if prints else None,
        has_file=any(one.revision_id in item.ids for one in files.references),
        view_file_id=view_file.id if view_file else None,
        view_stored_file_id=view_file.stored_file_id if view_file else None,
        in_use_after_deleting=_after_deleting(part, item),
        delete_refusal=deletion_refusal(part, item),
    )


def _fit_answer(item: RevisionStanding) -> FitAnswer | None:
    if not item.fit_records:
        return None

    record = item.fit_records[-1]

    return FitAnswer(
        verdict=FitResult(record.verdict),
        reasons=[FitReason(one) for one in record.reasons],
        other_reason=record.other_reason,
        noted_on=record.noted_on,
        attempt_id=record.attempt_id,
        note=record.note,
    )


def deletion_refusal(part: PartStanding, item: RevisionStanding) -> str | None:
    """Why this revision can't be deleted, as far as the library knows."""
    if item.prints:
        return HAS_PRINTS

    return LAST_REVISION if len(part.live_revisions) == 1 else None


def _after_deleting(part: PartStanding, item: RevisionStanding) -> str | None:
    if item is not part.best:
        return None

    others = replace(part, revisions=[one for one in part.revisions if one is not item])

    return others.by_rule.revision.label if others.by_rule else None


# --- Material -------------------------------------------------------------------------------------


def material_of(
    session: Session,
    model: Model,
    parts: Sequence[PartStanding],
    shown: RevisionStanding | None,
) -> MaterialOut | None:
    """Without what the slicer files say, which goes before all of this (D2, "Layout")."""
    of_revision = _last_with_material(shown.counted_prints if shown else ())

    if of_revision is not None and shown is not None:
        return _from_print(of_revision, MaterialOrigin.PRINT_OF_REVISION, shown.revision.label)

    labels = {
        revision_id: item.revision.label
        for part in parts
        for item in part.kept_revisions
        for revision_id in item.ids
    }
    of_model = _last_with_material(
        [
            record
            for one in load_prints(session, [model.id]).get(model.id, ())
            for record in one.records
        ]
    )

    if of_model is not None:
        label = labels.get(of_model.revision_id) if of_model.revision_id else None

        return _from_print(of_model, MaterialOrigin.PRINT_OF_MODEL, label)

    entered = [Filament(**one) for part in parts for one in part.part.filaments or ()]

    return MaterialOut(filaments=entered, origin=MaterialOrigin.ENTERED) if entered else None


def _last_with_material(prints: Sequence[PrintRecord]) -> PrintRecord | None:
    """``prints`` are the oldest first."""
    return next((one for one in reversed(prints) if one.material or one.colour_name), None)


def _from_print(record: PrintRecord, origin: MaterialOrigin, label: str | None) -> MaterialOut:
    return MaterialOut(
        filaments=[Filament(record.material, record.colour_name)],
        origin=origin,
        revision_label=label,
        print_failed=record.outcome == PrintOutcome.FAILED,
    )


# --- Several parts --------------------------------------------------------------------------------


def _parts_block(session: Session, model_id: UUID, parts: Sequence[PartStanding]) -> PartsBlock:
    """The parts in the owner's order, and the ones he can bring back."""
    # A merged part is empty for good.
    removed = session.scalars(
        select(Part)
        .where(
            Part.model_id == model_id,
            Part.archived_at.is_not(None),
            Part.merged_into_id.is_(None),
        )
        .order_by(Part.position, Part.id)
    )
    has_unknown = bool(load_unknown_contents(session, [model_id]).get(model_id))

    return PartsBlock(
        parts=[_part_row(part, has_unknown_prints=has_unknown) for part in parts],
        removed=[ArchivedPart.model_validate(one, from_attributes=True) for one in removed],
    )


def _part_row(part: PartStanding, *, has_unknown_prints: bool) -> PartRow:
    prints = [record for item in part.revisions for record in item.counted_prints]
    latest = max(prints, key=lambda row: (row.finished_at or row.created_at, row.id), default=None)
    good = [record.copies_good for record in prints]
    known = [count for count in good if count is not None]

    return PartRow(
        id=part.part.id,
        name=part.part.name,
        quantity=part.part.quantity,
        kind=part.part.kind,
        version=part.part.version,
        in_use=part.best.revision.id if part.best else None,
        in_use_label=part.best.revision.label if part.best else None,
        owner_chose=part.chosen is not None,
        status=status_of(part.best) if part.best else RevisionStatus.NOT_CHECKED,
        good_pieces=sum(known) if len(known) == len(good) else None,
        last_result=None if latest is None else ("good" if _is_good(latest) else latest.outcome),
        failed_prints=sum(
            record.outcome == PrintOutcome.FAILED and not _is_good(record) for record in prints
        ),
        has_unknown_prints=has_unknown_prints,
        filaments=(
            None
            if part.part.filaments is None
            else [Filament(**one) for one in part.part.filaments]
        ),
        shares_colour=part.part.shares_colour,
        next_revision_label=_next_label(part),
    )
