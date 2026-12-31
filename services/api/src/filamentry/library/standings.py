"""Which revision of each part is the one to use, and what has been printed of it."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.library.contracts import FitResult, PartKind, PrintOutcome, RevisionRef
from filamentry.library.models import FitRecord, Model, Part, PrintRecord, Revision


@dataclass(frozen=True)
class CopyCounts:
    """Copies of the prints that count. A total is None when one is not checked or not known."""

    good: int | None
    failed: int | None
    confirmed_good: int
    confirmed_failed: int
    prints_without_counts: int
    # Prints of the model with something unknown on the plate: it may have been this revision.
    prints_with_unknown_contents: int
    simulated_prints: int  # they only count for a sample model


@dataclass
class RevisionStanding:
    revision: Revision
    # Oldest first, without the ones that a later answer replaced.
    fit_records: list[FitRecord] = field(default_factory=list)
    prints: list[PrintRecord] = field(default_factory=list)  # oldest first, undated first
    # Those of the whole model, see ``load_unknown_contents``.
    unknown_contents: Sequence[PrintRecord] = ()
    # Of a model that came with the sample data: its demo prints count like any other.
    is_demo: bool = False
    # Those that became one with it when parts were merged. Its prints are here too (D10).
    merged: list[Revision] = field(default_factory=list)

    @property
    def ids(self) -> list[UUID]:
        """Its own, and those of the revisions that became one with it."""
        return [self.revision.id, *(one.id for one in self.merged)]

    @property
    def fit(self) -> FitResult:
        return FitResult(self.revision.fit)

    @property
    def confirmed_at(self) -> tuple[date, datetime]:
        confirmations = [
            (record.noted_on, record.created_at)
            for record in self.fit_records
            if record.verdict == FitResult.FIT_CONFIRMED
        ]

        return max(confirmations, default=(date.min, self.revision.created_at))

    @property
    def counted_prints(self) -> list[PrintRecord]:
        return [record for record in self.prints if counts(record, is_demo=self.is_demo)]

    @property
    def has_failed(self) -> bool:
        """The verdict says so, or it was printed and never came out well."""
        return self.fit is FitResult.FAILED or self.known_to_have_failed

    @property
    def known_to_have_failed(self) -> bool:
        outcomes = {record.outcome for record in self.counted_prints}

        return PrintOutcome.FAILED in outcomes and PrintOutcome.SUCCESS not in outcomes

    @property
    def copies(self) -> CopyCounts:
        prints = self.counted_prints
        good = [record.copies_good for record in prints]
        failed = [record.copies_failed for record in prints]
        confirmed_good = sum(count for count in good if count is not None)
        confirmed_failed = sum(count for count in failed if count is not None)
        unknown_prints = sum(
            counts(record, is_demo=self.is_demo) for record in self.unknown_contents
        )

        return CopyCounts(
            good=None if unknown_prints or None in good else confirmed_good,
            failed=None if unknown_prints or None in failed else confirmed_failed,
            confirmed_good=confirmed_good,
            confirmed_failed=confirmed_failed,
            prints_without_counts=sum(
                record.copies_good is None or record.copies_failed is None for record in prints
            ),
            prints_with_unknown_contents=unknown_prints,
            simulated_prints=sum(record.simulated for record in self.prints),
        )


@dataclass
class PartStanding:
    part: Part
    revisions: list[RevisionStanding] = field(default_factory=list)  # oldest first

    @property
    def best(self) -> RevisionStanding | None:
        """The revision in use (D2): the stored choice, else what the rule says."""
        return self.chosen or self.by_rule

    @property
    def chosen(self) -> RevisionStanding | None:
        return next(
            (item for item in self.live_revisions if item.revision.preferred_at is not None), None
        )

    @property
    def by_rule(self) -> RevisionStanding | None:
        """The newest that fits, else the newest that hasn't failed, else the newest."""
        live = self.live_revisions
        confirmed = [item for item in live if item.fit is FitResult.FIT_CONFIRMED]

        if confirmed:
            return max(confirmed, key=lambda item: item.confirmed_at)

        not_failed = [item for item in live if not item.has_failed]

        return next(reversed(not_failed or live), None)

    @property
    def live_revisions(self) -> list[RevisionStanding]:
        """Oldest first, without archived ones and without those that became one with another."""
        return [item for item in self.kept_revisions if item.revision.archived_at is None]

    @property
    def kept_revisions(self) -> list[RevisionStanding]:
        """The ones to list, archived ones included: not those that became one with another."""
        return [item for item in self.revisions if item.revision.merged_into_id is None]

    @property
    def is_proven(self) -> bool:
        return any(item.fit is FitResult.FIT_CONFIRMED for item in self.live_revisions)


def counts(record: PrintRecord, *, is_demo: bool) -> bool:
    """A simulated print says something about a sample model, and nothing about the owner's own."""
    return is_demo or not record.simulated


def needed_parts(parts: Sequence[PartStanding]) -> list[PartStanding]:
    return [item for item in parts if item.part.kind == PartKind.NEEDED]


def model_is_proven(parts: Sequence[PartStanding]) -> bool:
    """Every needed part has a revision that fits. A model without needed parts isn't proven."""
    required = needed_parts(parts)

    return bool(required) and all(item.is_proven for item in required)


def revision_ref(model: Model, part: Part, revision: Revision) -> RevisionRef:
    return RevisionRef(
        model_id=model.id,
        model_name=model.name,
        part_id=part.id,
        part_name=part.name,
        revision_id=revision.id,
        revision_label=revision.label,
        fit=FitResult(revision.fit),
        is_deleted=revision.archived_at is not None or part.archived_at is not None,
    )


def load_unknown_contents(
    session: Session, model_ids: Sequence[UUID]
) -> dict[UUID, list[PrintRecord]]:
    """Prints of each model with something unknown on the plate; oldest first, undated first."""
    by_model: dict[UUID, list[PrintRecord]] = defaultdict(list)

    for record in session.scalars(
        select(PrintRecord)
        .where(PrintRecord.model_id.in_(model_ids), PrintRecord.revision_id.is_(None))
        .order_by(PrintRecord.finished_at.asc().nulls_first(), PrintRecord.id)
    ):
        by_model[record.model_id].append(record)

    return by_model


def load_standings(
    session: Session, model_ids: Sequence[UUID], *, with_removed_parts: bool = False
) -> dict[UUID, list[PartStanding]]:
    """The parts of each model, with their revisions, verdicts and prints."""
    wanted_parts = select(Part).where(Part.model_id.in_(model_ids))

    if not with_removed_parts:
        wanted_parts = wanted_parts.where(Part.archived_at.is_(None))

    parts = session.scalars(wanted_parts.order_by(Part.position, Part.id)).all()
    by_part = {part.id: PartStanding(part) for part in parts}
    revisions = session.scalars(
        select(Revision)
        .where(Revision.part_id.in_(by_part))
        .order_by(Revision.created_at, Revision.id)
    ).all()
    unknown_contents = load_unknown_contents(session, model_ids)
    demo_models = set(
        session.scalars(select(Model.id).where(Model.id.in_(model_ids), Model.is_demo))
    )
    by_revision = {
        revision.id: RevisionStanding(
            revision,
            unknown_contents=unknown_contents.get(by_part[revision.part_id].part.model_id, ()),
            is_demo=by_part[revision.part_id].part.model_id in demo_models,
        )
        for revision in revisions
    }

    for revision in revisions:
        by_part[revision.part_id].revisions.append(by_revision[revision.id])

        if revision.merged_into_id in by_revision:
            by_revision[revision.merged_into_id].merged.append(revision)

    for record in session.scalars(
        select(FitRecord)
        .where(FitRecord.revision_id.in_(by_revision), FitRecord.replaced_at.is_(None))
        .order_by(FitRecord.noted_on, FitRecord.created_at, FitRecord.id)
    ):
        by_revision[record.revision_id].fit_records.append(record)

    for print_record in session.scalars(
        select(PrintRecord)
        .where(PrintRecord.revision_id.in_(by_revision))
        .order_by(PrintRecord.finished_at.asc().nulls_first(), PrintRecord.id)
    ):
        if print_record.revision_id is not None:
            printed = by_revision[print_record.revision_id]
            # Its pieces are pieces of the revision that it became one with.
            kept_id = printed.revision.merged_into_id
            counted_for = by_revision.get(kept_id, printed) if kept_id else printed
            counted_for.prints.append(print_record)

    by_model: dict[UUID, list[PartStanding]] = defaultdict(list)

    for part in parts:
        by_model[part.model_id].append(by_part[part.id])

    return by_model
