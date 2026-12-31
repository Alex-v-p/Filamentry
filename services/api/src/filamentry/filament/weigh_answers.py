"""How a weighing lies to a print, by the owner's answer (D4, "After weighing during a print").

The answer is given while the drawer is open, about a print that was running then. By the time it is
saved, that print can have ended or been confirmed on another device. The scale was read before
that, so the answer still counts (D4, "The situation changed while the drawer was open").
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.filament.schemas_weighing import PrintInQuestion, SavedWithPrint, WeighRequest
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintAnswers
from filamentry.spools import service as spools
from filamentry.spools.administration import WeighedWhen


@dataclass(frozen=True)
class WeighAnswer:
    """The answer that is stored with the weighing. Both None: there is none to store.

    ``settled_id``: the print that ended or was confirmed since the owner answered, when the answer
    says enough about it. Then it isn't asked about any more.
    """

    attempt_id: UUID | None = None
    when: WeighedWhen | None = None
    settled_id: UUID | None = None


_NONE = WeighAnswer()


def answer_that_counts(
    session: Session, request: WeighRequest, running: Sequence[PrintInQuestion]
) -> WeighAnswer:
    """``running``: the prints that are using the spool now, or may be."""
    when = request.when

    if request.legacy and when is None:
        return _NONE

    if running:
        first = running[0]
        # Never store "After it ended" while the printer says that it is still going on.
        is_possible = when is not WeighedWhen.AFTER_END or first.can_have_ended

        if request.legacy:
            return WeighAnswer(first.attempt_id, when) if is_possible else _NONE

        changed = request.seen_attempt_id not in (None, first.attempt_id)
        if when is None or changed or not is_possible or len(running) > 1:
            return WeighAnswer(first.attempt_id, WeighedWhen.NOT_SURE)

        return WeighAnswer(first.attempt_id, when)

    if when is None:
        return _NONE

    print_ = _named_print(session, request)

    # A print can disappear or cease to match while the drawer is open. An uncertain
    # placement must never turn into a counted reading just because its print went away.
    if print_ is None or print_.is_running:
        if not request.legacy and (
            when is WeighedWhen.NOT_SURE or request.seen_attempt_id is not None
        ):
            return WeighAnswer(when=WeighedWhen.NOT_SURE)
        return _NONE

    if when is WeighedWhen.AFTER_END:
        # It says no more than any weighing after the print. Once the print is confirmed, also
        # without grams, the weighing is saved alone; else it can still say what the print used.
        return WeighAnswer(settled_id=print_.attempt_id) if print_.usage_confirmed else _NONE

    return WeighAnswer(print_.attempt_id, when, settled_id=print_.attempt_id)


def confirmed_already(session: Session, request: WeighRequest) -> SavedWithPrint | None:
    """The print that the owner had answered about, when it was confirmed before the save. The
    message says so."""
    print_ = None if request.when is None else _named_print(session, request)

    if print_ is None or not print_.usage_confirmed:
        return None

    return SavedWithPrint(
        attempt_id=print_.attempt_id,
        name=print_.name,
        used_g=None,
        is_complete=spools.attempt_usage(session, print_.attempt_id).complete,
    )


def _named_print(session: Session, request: WeighRequest) -> PrintAnswers | None:
    """The print that the page asked about, as it is now. None: also when it was removed, or merged
    into another one."""
    if request.seen_attempt_id is None:
        return None

    return printer.print_answers(session, [request.seen_attempt_id]).get(request.seen_attempt_id)
