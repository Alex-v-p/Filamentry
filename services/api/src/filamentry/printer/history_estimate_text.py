"""The sentences about accepting the estimates of several prints in one step.

The words are those of docs/design/D9.md, "What is written down". They are stored for good, so a
change here only changes new entries.
"""

from collections.abc import Sequence
from decimal import Decimal

from filamentry.activity.contracts import Actor, LinkedItem, Wording
from filamentry.activity.sentences import amount, counted
from filamentry.printer.history_format import joined, who
from filamentry.printer.history_subject import PrintSubject
from filamentry.printer.history_text import Words


def estimates_accepted(prints: Sequence[tuple[PrintSubject, Decimal]]) -> Words:
    """Of several prints in one step, each with the grams it used."""
    if len(prints) == 1:
        [(subject, grams)] = prints

        return Words(
            sentence=t"Accepted the estimate of {subject.outcome_of}",
            detail=f"{used_of_spool(grams)}.",
        )

    named = [t"{_piece(subject)} {amount(grams)}" for subject, grams in prints]

    return Words(
        sentence=t"Accepted the estimates of {counted(len(prints), 'print')}",
        detail=t"{named}.",
    )


def estimate_of_print(actor: Actor, outcome: Sequence[Wording], grams: Decimal) -> Words:
    """In the history of one of these prints."""
    return Words(
        sentence=f"{who(actor)} accepted the estimate",
        detail=joined([*outcome, f"{used_of_spool(grams)}."]),
    )


def estimate_of_model(
    actor: Actor, subject: PrintSubject, outcome: Sequence[Wording], grams: Decimal
) -> Words:
    """In the history of a model with one of these prints."""
    return Words(
        sentence=t"{who(actor)} accepted the estimate{subject.outcome_in_model}",
        detail=joined([*outcome, f"{used_of_spool(grams)}."]),
    )


def estimates_of_model(actor: Actor, number: int, grams: Decimal) -> Words:
    """In the history of a model with more of these prints."""
    return Words(
        sentence=f"{who(actor)} accepted the estimates of {counted(number, 'print')}",
        detail=f"{used_of_spool(grams)}.",
    )


def used_of_spool(grams: Decimal) -> str:
    return f"{amount(grams)} used"


def _piece(subject: PrintSubject) -> Wording | LinkedItem:
    if subject.model is not None:
        return subject.piece

    return subject.print if subject.print.name else "a print"
