"""The sentences about the records of prints: logged, merged, kept apart, removed, not counted.

The words are those of docs/design/D9.md, "What is written down". They are stored for good, so a
change here only changes new entries.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from filamentry.activity.contracts import Actor, LinkedItem, Wording
from filamentry.activity.sentences import amount, calendar_date
from filamentry.core.clock import utc_now
from filamentry.library.contracts import FitResult
from filamentry.printer.contracts import OwnerResult, WaitingBecause
from filamentry.printer.history_format import UsedLine, clock, joined, who
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_results import Answers, fit_word, outcome_line
from filamentry.printer.history_subject import PrintSubject
from filamentry.printer.history_text import Words
from filamentry.printer.saved_form import WaitingForm

# --- Logged by hand -------------------------------------------------------------------------------


def print_logged(
    actor: Actor,
    subject: PrintSubject,
    answers: Answers,
    used: Wording,
    reservations: Reservations,
) -> Words:
    """``used``: the grams per spool, "Grams unknown." or why it isn't counted."""
    return Words(
        sentence=t"Logged {_print_with_revision(subject)}",
        detail=joined([*outcome_line(answers), used, *reservations.lines]),
        in_print=f"{who(actor)} logged it",
        in_model=t"{who(actor)} logged a print{subject.outcome_in_model}",
    )


def _print_with_revision(subject: PrintSubject) -> Wording:
    return subject.called if subject.model is None else t"a print of {subject.outcome_of}"


# --- Not counted, and other times -----------------------------------------------------------------


def used_line(used: Sequence[UsedLine]) -> Wording | None:
    """ "22 g of Sage 1 S-01.", with every spool; an unknown one or unknown grams are said."""
    pieces: list[Wording] = []

    for line in used:
        pieces.append(t"{_how_much(line)} of {line.spool or 'an unknown spool'}")

    return t"{pieces}." if pieces else None


def _how_much(line: UsedLine) -> str:
    if line.grams is not None:
        return amount(line.grams)

    return "unknown grams" if line.at_least_g is None else f"at least {amount(line.at_least_g)}"


_NOT_COUNTED = {
    WaitingBecause.SAME_PRINT: "Not counted yet, maybe the same as another print.",
    WaitingBecause.CHANGED: "Not counted: its spool was changed or weighed since.",
}


def result_not_counted(
    actor: Actor, subject: PrintSubject, form: WaitingForm | None, because: str | None
) -> Words:
    """A result that was saved and books nothing. Its grams aren't named, or they'd look booked."""
    result = None if form is None or form.result is None else _RESULT_WORDS[form.result]

    reason = (
        "Saved before the print ended. Check it after the last printer report."
        if form and form.before_the_end
        else why_not_counted(because)
    )
    return Words(
        sentence=t"Saved the result of {subject.outcome_of}",
        detail=joined([f"{result}." if result else None, reason]),
        in_print=f"{who(actor)} saved the result",
        in_model=t"{who(actor)} saved the result{subject.outcome_in_model}",
    )


_RESULT_WORDS = {
    OwnerResult.GOOD: "Good",
    OwnerResult.PARTLY_GOOD: "Partly good",
    OwnerResult.FAILED: "Failed",
    OwnerResult.CANCELLED: "Cancelled",
    OwnerResult.UNKNOWN: "Result unknown",
}


def times_changed(
    actor: Actor,
    subject: PrintSubject,
    started_at: datetime | None,
    ended_at: datetime | None,
    used: Sequence[UsedLine],
) -> Words:
    now = utc_now()
    start = "unknown" if started_at is None else clock(started_at, now)
    end = "unknown" if ended_at is None else clock(ended_at, now)

    return Words(
        sentence=t"Changed the times of {subject.print_of}",
        detail=joined([f"Now {start} to {end}.", used_line(used)]),
        in_print=f"{who(actor)} changed its times",
        in_model=t"{who(actor)} changed the times of the print{subject.print_in_model}",
    )


# --- One print or two -----------------------------------------------------------------------------


@dataclass(frozen=True)
class MergedRecord:
    started_at: datetime | None
    ended_at: datetime | None


def prints_merged(
    actor: Actor,
    subject: PrintSubject,
    records: tuple[MergedRecord, MergedRecord],
    *,
    to_confirm: WaitingForm | None,
    not_kept: Wording | None,
    went_back: Sequence[tuple[Decimal, LinkedItem]],
    reservations: Reservations,
) -> Words:
    """``to_confirm``: the saved result that stands in the form now. ``went_back``: per spool."""
    now = utc_now()
    first, second = (_times(record, now) for record in records)
    what: Wording

    if subject.model is not None:
        # "two prints of Cable comb", or "two prints of plate 05 of NAS enclosure".
        what = t"two prints of {subject.piece}"
    elif subject.print.name:
        what = t"two prints of {subject.print}"
    else:
        what = "two prints"

    has_result = to_confirm is not None and to_confirm.result is not None

    return Words(
        sentence=t"Merged {what}",
        detail=joined(
            [
                f"{first[:1].upper()}{first[1:]} and {second}.",
                f"To confirm: {_result_and_fit(to_confirm)}." if has_result else None,
                None if not_kept is None else t"Not kept: {not_kept}.",
                *(t"{amount(grams)} went back on {spool}." for grams, spool in went_back),
                *reservations.lines,
            ]
        ),
        in_print=f"{who(actor)} merged two prints",
        in_model=t"{who(actor)} merged two prints{subject.print_in_model}",
    )


def _times(record: MergedRecord, entry_at: datetime) -> str:
    start = "unknown" if record.started_at is None else clock(record.started_at, entry_at)
    end = "unknown" if record.ended_at is None else clock(record.ended_at, entry_at)

    return f"{start} to {end}"


def result_word(form: WaitingForm | None) -> str:
    return _RESULT_WORDS[OwnerResult.UNKNOWN if not form or not form.result else form.result]


def _result_and_fit(form: WaitingForm | None) -> str:
    """ "Partly good, poor fit". With several parts the fit isn't about the print."""
    fits = [] if form is None else [one.fit for one in form.contents]

    if len(fits) != 1 or fits[0] in (None, FitResult.UNTESTED):
        return result_word(form)

    return f"{result_word(form)}, {fit_word(fits[0]).lower()}"


def not_kept_words(form: WaitingForm) -> Wording:
    """ "Good, 22 g". Only the grams that were entered."""
    grams = [line.grams for line in form.lines or () if line.grams is not None]
    result = result_word(form)

    return f"{result}, {amount(sum(grams, Decimal(0)))}" if grams else result


def prints_kept_apart(
    actor: Actor, first: PrintSubject, second: PrintSubject, booked: Wording | None
) -> Words:
    """``booked``: what came off for the one that waited for this answer."""
    return Words(
        sentence=t"Kept {first.called} and {second.called} as two prints",
        detail=booked,
        in_print=f"{who(actor)} kept them as two prints",
        in_model=t"{who(actor)} kept {first.called} and {second.called} as two prints",
    )


# --- Removed and put back -------------------------------------------------------------------------


def print_removed(
    actor: Actor,
    subject: PrintSubject,
    logged_at: datetime,
    went_back: Sequence[tuple[Decimal, LinkedItem]],
    reservations: Reservations,
) -> Words:
    return Words(
        sentence=t"Removed {subject.print_of}",
        detail=joined(
            [
                f"Logged by hand on {calendar_date(logged_at)}.",
                *(t"{amount(grams)} went back on {spool}." for grams, spool in went_back),
                *reservations.lines,
            ]
        ),
        in_print=f"{who(actor)} removed it",
        in_model=t"{who(actor)} removed the print{subject.print_in_model}",
    )


def print_put_back(
    actor: Actor, subject: PrintSubject, taken_off: Sequence[UsedLine], not_counted: str | None
) -> Words:
    known = [(line.grams, line.spool) for line in taken_off if line.grams and line.spool]

    return Words(
        sentence=t"Put back {subject.print_of}",
        detail=joined(
            [
                *(t"Its {amount(grams)} are taken off {spool} again." for grams, spool in known),
                not_counted,
            ]
        ),
        in_print=f"{who(actor)} put it back",
        in_model=t"{who(actor)} put back the print{subject.print_in_model}",
    )


def why_not_counted(because: str | None) -> str | None:
    return None if because is None else _NOT_COUNTED.get(WaitingBecause(because))
