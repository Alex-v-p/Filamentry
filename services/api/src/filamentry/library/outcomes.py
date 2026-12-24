"""How the prints of a model came out, and whether a failure is over (D1, "Tile")."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.settings import get_settings
from filamentry.library.contracts import FitResult, PrintOutcome, PrintResult
from filamentry.library.models import Model, PrintRecord
from filamentry.library.schemas_browse import AvoidRevision, Trouble, TroubleKind
from filamentry.library.standings import PartStanding, RevisionStanding, counts

_LONG_AGO = datetime.min.replace(tzinfo=UTC)
# The rows under a match stay short, also for a model that was reworked many times.
_AVOID_AT_MOST = 3
_RESULTS = {
    PrintOutcome.SUCCESS: PrintResult.GOOD,
    PrintOutcome.FAILED: PrintResult.FAILED,
    PrintOutcome.CANCELLED: PrintResult.CANCELLED,
    PrintOutcome.UNKNOWN: PrintResult.UNKNOWN,
}


# --- The prints of a model ----------------------------------------------------------------------


@dataclass(frozen=True)
class ModelPrint:
    """One print, with what it says about this model: one record per part on the plate."""

    records: Sequence[PrintRecord]

    @property
    def order(self) -> tuple[datetime, UUID]:
        """Prints without a date are the oldest."""
        return self.records[0].finished_at or _LONG_AGO, self.records[0].id

    @property
    def simulated(self) -> bool:
        return self.records[0].simulated

    @property
    def result(self) -> PrintResult:
        """Cancelled stays Cancelled, also with a good piece."""
        good = sum(record.copies_good or 0 for record in self.records)
        failed = sum(record.copies_failed or 0 for record in self.records)
        outcome = PrintOutcome(self.records[0].outcome)
        is_finished = outcome in (PrintOutcome.SUCCESS, PrintOutcome.FAILED)

        return PrintResult.PARTLY_GOOD if is_finished and good and failed else _RESULTS[outcome]

    @property
    def has_unknown_contents(self) -> bool:
        """Something else may have been on the plate."""
        return any(record.revision_id is None for record in self.records)

    @property
    def has_unknown_pieces(self) -> bool:
        """The parts, or how many of them are good, aren't known."""
        return self.has_unknown_contents or any(
            record.copies_good is None for record in self.records
        )


def load_prints(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, list[ModelPrint]]:
    """The prints that count for each model, oldest first."""
    grouped: dict[UUID, dict[UUID, list[PrintRecord]]] = defaultdict(lambda: defaultdict(list))

    for record, is_demo in session.execute(
        select(PrintRecord, Model.is_demo)
        .join(Model, Model.id == PrintRecord.model_id)
        .where(PrintRecord.model_id.in_(model_ids))
        .order_by(PrintRecord.id)
    ):
        if counts(record, is_demo=is_demo):
            # History from before the app has no attempt; each record is a print.
            grouped[record.model_id][record.attempt_id or record.id].append(record)

    return {
        model_id: sorted(map(ModelPrint, prints.values()), key=lambda one: one.order)
        for model_id, prints in grouped.items()
    }


# --- Failures of a part -------------------------------------------------------------------------


def _failures(item: RevisionStanding) -> list[datetime]:
    """When it failed: a print, a piece in a print, or a piece that was marked so later."""
    failed = [
        record.finished_at or _LONG_AGO
        for record in item.counted_prints
        if record.outcome == PrintOutcome.FAILED or record.copies_failed
    ]

    if item.fit is FitResult.FAILED:
        failed.append(_verdict_moment(item))

    return failed


def _verdict_moment(item: RevisionStanding) -> datetime:
    """When the print failed that the verdict is about, else the end of the day of the verdict."""
    last = item.fit_records[-1] if item.fit_records else None

    if last is None:
        return _LONG_AGO

    about = [one for one in item.prints if one.attempt_id and one.attempt_id == last.attempt_id]

    if about and about[0].finished_at:
        return about[0].finished_at

    zone = ZoneInfo(get_settings().timezone)

    return datetime.combine(last.noted_on, time.max, tzinfo=zone).astimezone(UTC)


def _good_prints(item: RevisionStanding) -> list[datetime]:
    return [
        record.finished_at or _LONG_AGO
        for record in item.counted_prints
        if record.outcome == PrintOutcome.SUCCESS and not record.copies_failed
    ]


def has_open_failure(part: PartStanding, item: RevisionStanding) -> bool:
    """Whether this revision failed, and no newer good print of it or a newer one followed."""
    failures = _failures(item)

    if not failures:
        return False

    revisions = part.revisions[part.revisions.index(item) :]
    good = [moment for one in revisions for moment in _good_prints(one)]

    return not any(moment > max(failures) for moment in good)


def trouble_of(part: PartStanding) -> Trouble | None:
    """The newest revision that failed or fits poorly, unless that one or a newer one fits."""
    newer: list[RevisionStanding] = []

    for item in reversed(part.live_revisions):
        if item.fit is FitResult.FIT_CONFIRMED:
            return None

        kind = None

        if item.fit is FitResult.POOR_FIT:
            kind = TroubleKind.POOR_FIT
        elif has_open_failure(part, item):
            kind = TroubleKind.FAILED

        if kind is not None:
            return Trouble(
                kind=kind,
                revision_id=item.revision.id,
                revision_label=item.revision.label,
                next_revision_label=newer[0].revision.label if newer else None,
            )

        newer.append(item)

    return None


# --- Revisions to avoid -------------------------------------------------------------------------


def revisions_to_avoid(parts: Sequence[PartStanding]) -> list[AvoidRevision]:
    """The revisions of these parts that failed or fit poorly, the newest first.

    A newer revision that fits doesn't hide them, unlike in ``trouble_of``.
    """
    found = [
        (item.revision.created_at, item.revision.id, avoided)
        for part in parts
        for item in part.live_revisions
        if (avoided := _avoided(item)) is not None
    ]
    newest_first = sorted(found, key=lambda one: one[:2], reverse=True)

    return [avoided for _, _, avoided in newest_first[:_AVOID_AT_MOST]]


def _avoided(item: RevisionStanding) -> AvoidRevision | None:
    # The owner's verdict that it fits outweighs a print that failed once.
    if item.fit is FitResult.FIT_CONFIRMED:
        return None

    if item.fit is FitResult.POOR_FIT:
        kind = TroubleKind.POOR_FIT
    elif item.has_failed:
        kind = TroubleKind.FAILED
    else:
        return None

    return AvoidRevision(revision_label=item.revision.label, kind=kind, note=_avoid_note(item))


def _avoid_note(item: RevisionStanding) -> str | None:
    """Why, as the owner wrote it: with the verdict, with the failed print, else on the revision.

    ASSUMPTION(avoid-note-source): the notes of a revision say what was wrong with it when neither
    its verdict nor its failed print has a note, as for the sample sleeve.
    """
    verdict = item.fit_records[-1] if item.fit_records else None

    if verdict is not None and verdict.verdict == item.fit and verdict.note:
        return verdict.note

    of_failed_prints = [
        record.notes
        for record in item.counted_prints
        if record.outcome == PrintOutcome.FAILED and record.notes
    ]

    if of_failed_prints and item.fit is not FitResult.POOR_FIT:
        return of_failed_prints[-1]

    return item.revision.notes


def good_pieces(item: RevisionStanding) -> int:
    """Pieces that are known to be good. One that was marked as failed later isn't."""
    return sum(record.copies_good or 0 for record in item.counted_prints)
