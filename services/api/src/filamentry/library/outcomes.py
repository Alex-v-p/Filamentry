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
from filamentry.library.standings import (
    PartStanding,
    RevisionStanding,
    counts,
    needed_parts,
)

_LONG_AGO = datetime.min.replace(tzinfo=UTC)
# The rows under a match stay short, also for a model that was reworked many times.
_AVOID_AT_MOST = 3
# Characters of the owner's note in such a row. A note itself may be pages long.
_AVOID_NOTE_AT_MOST = 200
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
    revisions = part.kept_revisions[part.kept_revisions.index(item) :]

    return _failed_since_good_print(item, revisions)


def _failed_since_good_print(item: RevisionStanding, clearing: Sequence[RevisionStanding]) -> bool:
    """Whether this revision failed after the last good print of the ``clearing`` revisions."""
    failures = _failures(item)

    if not failures:
        return False

    good = [moment for one in clearing for moment in _good_prints(one)]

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
    """The revisions of the needed parts that failed or fit poorly, the newest first.

    Unlike in ``trouble_of``, a newer revision that fits or printed well doesn't hide them.
    """
    has_one_part = len(parts) == 1
    found = [
        (item.revision.created_at, item.revision.id, part, item, kind)
        for part in needed_parts(parts)
        for item in part.live_revisions
        if (kind := _reason_to_avoid(item)) is not None
    ]
    newest_first = sorted(found, key=lambda one: one[:2], reverse=True)
    rows: list[AvoidRevision] = []

    for _, _, part, item, kind in newest_first[:_AVOID_AT_MOST]:
        note, note_says_why = _avoid_note(item, kind)
        rows.append(
            AvoidRevision(
                part_name=None if has_one_part else part.part.name,
                revision_label=item.revision.label,
                kind=kind,
                note=note,
                note_says_why=note_says_why,
            )
        )

    return rows


def _reason_to_avoid(item: RevisionStanding) -> TroubleKind | None:
    # The owner's verdict that it fits outweighs a print that failed once.
    if item.fit is FitResult.FIT_CONFIRMED:
        return None

    if item.fit is FitResult.POOR_FIT:
        return TroubleKind.POOR_FIT

    # Only a newer good print of this very revision ends its failure.
    return TroubleKind.FAILED if _failed_since_good_print(item, [item]) else None


def _avoid_note(item: RevisionStanding, kind: TroubleKind) -> tuple[str | None, bool]:
    """The note for the row, and whether it was written about what went wrong.

    ASSUMPTION(avoid-note-source): without a note on the verdict or the failed print, the notes of
    the revision are shown, as for the sample sleeve. They may only describe the revision, so the
    page then still says what was wrong with it.
    """
    about_fault = _one_line(_fault_note(item, kind))

    if about_fault:
        return about_fault, True

    return _one_line(item.revision.notes), False


def _fault_note(item: RevisionStanding, kind: TroubleKind) -> str | None:
    """What the owner wrote with the verdict, else with the failed print."""
    good_at = max(_good_prints(item), default=None)

    def is_current(moment: datetime) -> bool:
        return good_at is None or moment > good_at

    if item.fit in (FitResult.POOR_FIT, FitResult.FAILED) and item.fit_records:
        verdict = item.fit_records[-1]
        # A newer good print ends a failure, and with it what was said about it.
        still_holds = kind is TroubleKind.POOR_FIT or is_current(_verdict_moment(item))

        if verdict.verdict == item.fit and verdict.note and still_holds:
            return verdict.note

    if kind is TroubleKind.POOR_FIT:
        return None

    of_failed_prints = [
        record.notes
        for record in item.counted_prints
        if (record.outcome == PrintOutcome.FAILED or record.copies_failed)
        and record.notes
        and is_current(record.finished_at or _LONG_AGO)
    ]

    return of_failed_prints[-1] if of_failed_prints else None


def _one_line(note: str | None) -> str | None:
    """A note as a short single line. None: there are no words."""
    words = " ".join((note or "").split())

    if len(words) > _AVOID_NOTE_AT_MOST:
        words = words[: _AVOID_NOTE_AT_MOST - 1].rstrip() + "\u2026"

    return words or None


def good_pieces(item: RevisionStanding) -> int:
    """Pieces that are known to be good. One that was marked as failed later isn't."""
    return sum(record.copies_good or 0 for record in item.counted_prints)
