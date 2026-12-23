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
    """Copies of real prints. A total is None when some print is not checked or not known."""

    good: int | None
    failed: int | None
    confirmed_good: int
    confirmed_failed: int
    prints_without_counts: int
    # Prints of the model with something unknown on the plate: it may have been this revision.
    prints_with_unknown_contents: int
    simulated_prints: int  # shown in the print list, counted nowhere else


@dataclass
class RevisionStanding:
    revision: Revision
    fit_records: list[FitRecord] = field(default_factory=list)  # oldest first
    prints: list[PrintRecord] = field(default_factory=list)  # oldest first, undated first
    # Those of the whole model, see ``load_unknown_contents``.
    unknown_contents: Sequence[PrintRecord] = ()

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
    def real_prints(self) -> list[PrintRecord]:
        """Simulated prints are no evidence about the design."""
        return [record for record in self.prints if not record.simulated]

    @property
    def known_to_have_failed(self) -> bool:
        outcomes = {record.outcome for record in self.real_prints}

        return PrintOutcome.FAILED in outcomes and PrintOutcome.SUCCESS not in outcomes

    @property
    def copies(self) -> CopyCounts:
        prints = self.real_prints
        good = [record.copies_good for record in prints]
        failed = [record.copies_failed for record in prints]
        confirmed_good = sum(count for count in good if count is not None)
        confirmed_failed = sum(count for count in failed if count is not None)
        unknown_prints = sum(not record.simulated for record in self.unknown_contents)

        return CopyCounts(
            good=None if unknown_prints or None in good else confirmed_good,
            failed=None if unknown_prints or None in failed else confirmed_failed,
            confirmed_good=confirmed_good,
            confirmed_failed=confirmed_failed,
            prints_without_counts=sum(
                record.copies_good is None or record.copies_failed is None for record in prints
            ),
            prints_with_unknown_contents=unknown_prints,
            simulated_prints=len(self.prints) - len(prints),
        )


@dataclass
class PartStanding:
    part: Part
    revisions: list[RevisionStanding] = field(default_factory=list)  # oldest first

    @property
    def best(self) -> RevisionStanding | None:
        """The owner's preference, else the newest confirmed fit, else the newest untried one."""
        live = [item for item in self.revisions if item.revision.archived_at is None]
        preferred = [item for item in live if item.revision.preferred_at is not None]

        if preferred:
            return preferred[0]

        confirmed = [item for item in live if item.fit is FitResult.FIT_CONFIRMED]

        if confirmed:
            return max(confirmed, key=lambda item: item.confirmed_at)

        untested = [
            item
            for item in live
            if item.fit is FitResult.UNTESTED and not item.known_to_have_failed
        ]

        return untested[-1] if untested else None

    @property
    def is_proven(self) -> bool:
        return any(
            item.fit is FitResult.FIT_CONFIRMED and item.revision.archived_at is None
            for item in self.revisions
        )


def model_is_proven(parts: Sequence[PartStanding]) -> bool:
    required = [item for item in parts if item.part.kind == PartKind.NEEDED]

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


def load_standings(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, list[PartStanding]]:
    """The parts in use of each model, with their revisions, verdicts and prints."""
    parts = session.scalars(
        select(Part)
        .where(Part.model_id.in_(model_ids), Part.archived_at.is_(None))
        .order_by(Part.position, Part.id)
    ).all()
    by_part = {part.id: PartStanding(part) for part in parts}
    revisions = session.scalars(
        select(Revision)
        .where(Revision.part_id.in_(by_part))
        .order_by(Revision.created_at, Revision.id)
    ).all()
    unknown_contents = load_unknown_contents(session, model_ids)
    by_revision = {
        revision.id: RevisionStanding(
            revision,
            unknown_contents=unknown_contents.get(by_part[revision.part_id].part.model_id, ()),
        )
        for revision in revisions
    }

    for revision in revisions:
        by_part[revision.part_id].revisions.append(by_revision[revision.id])

    for record in session.scalars(
        select(FitRecord)
        .where(FitRecord.revision_id.in_(by_revision))
        .order_by(FitRecord.noted_on, FitRecord.created_at, FitRecord.id)
    ):
        by_revision[record.revision_id].fit_records.append(record)

    for print_record in session.scalars(
        select(PrintRecord)
        .where(PrintRecord.revision_id.in_(by_revision))
        .order_by(PrintRecord.finished_at.asc().nulls_first(), PrintRecord.id)
    ):
        if print_record.revision_id is not None:
            by_revision[print_record.revision_id].prints.append(print_record)

    by_model: dict[UUID, list[PartStanding]] = defaultdict(list)

    for part in parts:
        by_model[part.model_id].append(by_part[part.id])

    return by_model
