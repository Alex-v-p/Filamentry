"""The sentences that the history has about one print and about watching the printer.

Those about several prints whose estimates were accepted together are in ``history_estimate_text``.

The words are those of docs/design/D9.md, "What is written down" and "How prints and alerts read".
They are stored for good, so a change here only changes new entries. An action without a row there
is marked "No row in D9" and has the closest sentence that D9 does have.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from filamentry.activity.contracts import Actor, LinkedItem, Wording
from filamentry.activity.sentences import amount
from filamentry.core.clock import utc_now
from filamentry.printer.contracts import AttemptState
from filamentry.printer.history_format import clock, joined, quoted, who
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_results import (
    Answers,
    MarkedPieces,
    changed_lines,
    outcome_line,
)
from filamentry.printer.history_subject import PrintSubject


@dataclass(frozen=True)
class Words:
    """``in_print`` and ``in_model`` are what the print and its model show in their own history.

    Without ``in_print`` the sentence starts with the name of the print, and is the same everywhere.
    """

    sentence: Wording
    detail: Wording | None = None
    in_print: Wording | None = None
    in_model: Wording | None = None


# --- What the printer did -------------------------------------------------------------------------


def print_started(
    actor: Actor,
    subject: PrintSubject,
    *,
    seen_at: datetime,
    not_yet_at: datetime | None,
    is_linked: bool,
) -> Words:
    """``not_yet_at``: the last look before it began. None: it began before ``seen_at``."""
    seen = clock(seen_at, seen_at)

    if not_yet_at is None:
        began = f"before {seen}"
    elif clock(not_yet_at, seen_at) == seen:
        began = f"at {seen}"
    else:
        began = f"between {clock(not_yet_at, seen_at)} and {seen}"

    return Words(
        sentence=t"Started printing {_name(subject, 'a print')}",
        detail=joined(
            [
                f"Started {began}, outside Filamentry.",
                None if is_linked else "Not linked to a model yet.",
            ]
        ),
        in_print=f"{who(actor)} started printing it",
        in_model=t"{who(actor)} started printing {_name(subject, 'a print')}",
    )


@dataclass(frozen=True)
class SeenEnd:
    """``last_printing_at``: the last time it was seen printing, when nobody saw the end."""

    state: AttemptState
    at: datetime
    last_printing_at: datetime
    progress_pct: float | None
    had_contact: bool


def print_ended(subject: PrintSubject, end: SeenEnd, reservations: Reservations) -> Words:
    name = _name(subject, "A print")
    until = "" if end.progress_pct is None else f" at {end.progress_pct:.0f} %"
    detail: Wording

    if end.state is AttemptState.SUCCEEDED:
        sentence = t"{name} finished"
        detail = "Not confirmed yet."
    elif end.state is AttemptState.FAILED:
        sentence = t"{name} failed{until}"
        detail = f"Reported by the printer at {clock(end.at, end.at)}."
    elif end.state is AttemptState.CANCELLED:
        sentence = t"{name} was cancelled{until}"
        detail = "Reported by the printer. The filament it used isn't known yet."
    else:
        sentence = t"{name} ended, result unknown"
        detail = f"{_unseen_end(end)} That doesn't mean it failed."

    return Words(sentence=sentence, detail=joined([detail, *reservations.lines]))


def _unseen_end(end: SeenEnd) -> str:
    earliest = clock(end.last_printing_at, end.at)
    latest = clock(end.at, end.at)
    when = f"at {latest}" if earliest == latest else f"between {earliest} and {latest}"

    # It can also just be gone from a printer that kept answering.
    return (
        f"It ended {when}." if end.had_contact else f"It ended {when}, while there was no contact."
    )


# --- Entered by hand ------------------------------------------------------------------------------


def print_logged(
    actor: Actor,
    subject: PrintSubject,
    answers: Answers,
    grams: Decimal | None,
    reservations: Reservations,
) -> Words:
    used = "Grams unknown." if grams is None else f"{amount(grams)}."

    return Words(
        sentence=t"Logged {_print_with_revision(subject)}",
        detail=joined([*outcome_line(answers), used, *reservations.lines]),
        in_print=f"{who(actor)} logged it",
        in_model=t"{who(actor)} logged a print{subject.outcome_in_model}",
    )


def _print_with_revision(subject: PrintSubject) -> Wording:
    return subject.called if subject.model is None else t"a print of {subject.outcome_of}"


def print_marked_started(
    actor: Actor, subject: PrintSubject, started_at: datetime, spools: Sequence[LinkedItem]
) -> Words:
    """``spools``: what was in the slots of the plate, when that is known for all of them."""
    at = clock(started_at, utc_now())
    what: Wording = subject.called
    in_model: Wording = f"{who(actor)} marked a print as started"

    if subject.model is not None and subject.plate is not None:
        what = t"{subject.plate} of {subject.model}"
        in_model = t"{who(actor)} marked {subject.plate} as started"

    return Words(
        sentence=t"Marked {what} as started",
        detail=t"At {at}, on {list(spools)}." if spools else f"At {at}.",
        in_print=f"{who(actor)} marked it as started",
        in_model=in_model,
    )


# --- Linking to the library -----------------------------------------------------------------------


def print_linked(actor: Actor, subject: PrintSubject, reservations: Reservations) -> Words:
    """Also when only the planned print is new, which has no row of its own in D9."""
    assert subject.model is not None  # noqa: S101 - the caller words the other answer

    return Words(
        sentence=t"Linked {subject.called} to {subject.model}",
        detail=joined(reservations.lines),
        in_print=t"{who(actor)} linked it to {subject.model}",
        in_model=t"{who(actor)} linked {subject.called}",
    )


def print_without_model(actor: Actor, subject: PrintSubject, reservations: Reservations) -> Words:
    return Words(
        sentence=t"Kept {subject.called} without a model",
        detail=joined(reservations.lines),
        in_print=f"{who(actor)} kept it without a model",
    )


def print_unlinked(actor: Actor, subject: PrintSubject, reservations: Reservations) -> Words:
    """``subject`` as it was."""
    source: Wording = "" if subject.model is None else t" from {subject.model}"

    return Words(
        sentence=t"Unlinked {subject.called}{source}",
        detail=joined(reservations.lines),
        in_print=t"{who(actor)} unlinked it{source}",
        in_model=t"{who(actor)} unlinked {subject.called}",
    )


def model_question_opened(actor: Actor, subject: PrintSubject, reservations: Reservations) -> Words:
    """Taking back "without a model": which model it is of has to be asked again."""
    return Words(
        sentence=t"Opened the question about the model of {subject.called} again",
        detail=joined(reservations.lines),
        in_print=f"{who(actor)} opened the question about its model again",
        in_model=t"{who(actor)} opened the question about the model of {subject.called} again",
    )


# --- The result -----------------------------------------------------------------------------------


def result_saved(
    actor: Actor,
    subject: PrintSubject,
    answers: Answers,
    reservations: Reservations,
    *,
    has_grams: bool,
) -> Words:
    """For a form without new grams; with them the ledger writes it: ``confirmed_with_grams``."""
    used = None if has_grams else "Grams unknown."

    return Words(
        sentence=t"Saved the result of {subject.outcome_of}",
        detail=joined([*outcome_line(answers), used, *reservations.lines]),
        in_print=f"{who(actor)} saved the result",
        in_model=t"{who(actor)} saved the result{subject.outcome_in_model}",
    )


def result_corrected(actor: Actor, subject: PrintSubject, before: Answers, after: Answers) -> Words:
    return Words(
        sentence=t"Corrected {subject.print_of}",
        detail=joined(changed_lines(before, after)),
        in_print=f"{who(actor)} corrected it",
        in_model=t"{who(actor)} corrected the print{subject.print_in_model}",
    )


def pieces_marked(actor: Actor, marked: MarkedPieces) -> Words:
    """The piece already says which one it is, so the model shows the same."""
    result = "good" if marked.as_good else "failed"
    own = t"{who(actor)} marked {marked.number} {marked.part} as {result}"

    return Words(
        sentence=t"Marked {marked.number} {marked.part} as {result}",
        detail=f"Good pieces {marked.good_before} to {marked.good_after}.",
        in_print=own,
        in_model=own,
    )


@dataclass(frozen=True)
class LedgerWords:
    """The part of the ledger's entry that is about the print: see ``PrintChanges``."""

    # What the ledger puts after "Saved the result of" or "Corrected the print of".
    called: Wording | None
    result: Wording | None
    own: Words


def confirmed_with_grams(
    actor: Actor, subject: PrintSubject, before: Answers, after: Answers, *, is_correction: bool
) -> LedgerWords:
    if is_correction:
        words = result_corrected(actor, subject, before, after)
        called = subject.piece if subject.model else None

        return LedgerWords(called, words.detail, replace(words, detail=None))

    words = result_saved(actor, subject, after, Reservations(), has_grams=True)
    called = subject.outcome_of if subject.model else None

    # The line under it also has the grams, which only the ledger knows.
    return LedgerWords(called, words.detail, replace(words, detail=None))


# --- Photo, note, contents and merging ------------------------------------------------------------


def photo_added(actor: Actor, subject: PrintSubject) -> Words:
    return Words(
        sentence=t"Added a photo to {subject.print_of}",
        in_print=f"{who(actor)} added a photo",
        in_model=t"{who(actor)} added a photo to the print{subject.print_in_model}",
    )


def note_changed(actor: Actor, subject: PrintSubject, before: Answers, after: Answers) -> Words:
    which = subject.print_in_model

    if before.notes is None:
        return Words(
            sentence=t"Added a note to {subject.print_of}",
            in_print=f"{who(actor)} added a note",
            in_model=t"{who(actor)} added a note to the print{which}",
        )

    if after.notes is None:
        return Words(
            sentence=t"Removed the note of {subject.print_of}",
            in_print=f"{who(actor)} removed the note",
            in_model=t"{who(actor)} removed the note of the print{which}",
        )

    return Words(
        sentence=t"Changed the note of {subject.print_of}",
        detail=f"{quoted(before.notes)} to {quoted(after.notes)}.",
        in_print=f"{who(actor)} changed the note",
        in_model=t"{who(actor)} changed the note of the print{which}",
    )


@dataclass(frozen=True)
class PlateHeld:
    """What was on the plate. ``is_everything`` False: other parts may have been on it too."""

    copies: Sequence[tuple[LinkedItem, str, int]]
    is_everything: bool


def contents_changed(
    actor: Actor, subject: PrintSubject, before: PlateHeld, after: PlateHeld
) -> Words:
    labels: dict[UUID, set[str]] = {}

    for part, revision, _ in (*before.copies, *after.copies):
        labels.setdefault(part.id, set()).add(revision)

    # The revision is only named where it is what makes the difference.
    unclear = {part_id for part_id, revisions in labels.items() if len(revisions) > 1}

    return Words(
        sentence=t"Changed what was on the plate of {subject.print_of}",
        detail=t"{_held(before, unclear, 'Unknown')} to {_held(after, unclear, 'unknown')}.",
        in_print=f"{who(actor)} changed what was on the plate",
        in_model=(
            t"{who(actor)} changed what was on the plate of the print{subject.print_in_model}"
        ),
    )


def _held(plate: PlateHeld, unclear: set[UUID], unknown: str) -> Wording:
    pieces: list[Wording] = [
        t"{number} {part}, revision {revision}" if part.id in unclear else t"{number} {part}"
        for part, revision, number in plate.copies
    ]

    if not pieces:
        # A print of something outside the library holds nothing from it.
        return (
            ("Nothing" if unknown[0].isupper() else "nothing") if plate.is_everything else unknown
        )

    if not plate.is_everything:
        pieces.append("other parts, unknown which")

    return t"{pieces}"


@dataclass(frozen=True)
class MergedRecord:
    started_at: datetime | None
    ended_at: datetime | None


def prints_merged(
    actor: Actor,
    subject: PrintSubject,
    records: tuple[MergedRecord, MergedRecord],
    *,
    merged_at: datetime,
    taken_over: Answers | None,
    not_kept: str | None,
    reservations: Reservations,
) -> Words:
    """``taken_over``: what counts now, when the print that stays said something else before.

    ``not_kept``: the result that only one of the two had, and that doesn't count any more.
    """
    first, second = (_times(record, merged_at) for record in records)
    what: Wording

    if subject.model is not None:
        # "two prints of Cable comb", or "two prints of plate 05 of NAS enclosure".
        what = t"two prints of {subject.piece}"
    elif subject.print.name:
        what = t"two prints of {subject.print}"
    else:
        what = "two prints"

    return Words(
        sentence=t"Merged {what}",
        detail=joined(
            [
                f"{first[:1].upper()}{first[1:]} and {second}.",
                *(outcome_line(taken_over) if taken_over else []),
                f"Not kept: {not_kept}." if not_kept else None,
                *reservations.lines,
            ]
        ),
        in_print=f"{who(actor)} merged two prints",
        in_model=t"{who(actor)} merged two prints{subject.print_in_model}",
    )


def _times(record: MergedRecord, merged_at: datetime) -> str:
    start = "unknown" if record.started_at is None else clock(record.started_at, merged_at)
    end = "unknown" if record.ended_at is None else clock(record.ended_at, merged_at)

    return f"{start} to {end}"


# --- Watching the printer -------------------------------------------------------------------------


def monitoring_changed(*, paused: bool) -> Words:
    return Words(sentence="Paused monitoring" if paused else "Started monitoring again")


def _name(subject: PrintSubject, unnamed: str) -> LinkedItem | str:
    return subject.print if subject.print.name else unnamed
