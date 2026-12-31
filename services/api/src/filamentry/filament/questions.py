"""Which question comes with a weighing (D4, the table with that name). Pure.

The first that applies and isn't answered yet is the one to show. After an answer the next row is
looked at.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from filamentry.filament.schemas_weighing import PrintInQuestion, WeighQuestion, WeighRequest
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.free_filament_types import AmountCertainty, FreeFilament

# A smaller gain is saved without a question, because scales drift.
_DRIFT_G = Decimal(5)
_KNOWN_WELL = (
    AmountCertainty.MEASURED,
    AmountCertainty.ESTIMATED,
    AmountCertainty.OLD_READING,
)

_ORDER = list(WeighQuestion)


@dataclass(frozen=True)
class Weighed:
    """What the questions go by. ``running``: prints that are using the spool now, or may be.

    ``waiting``: ended prints that used it and aren't confirmed. ``measured_id``: the one of them
    that this weighing says the grams of. ``answered_id``: a print that ended or was confirmed after
    the owner had said how the weighing lies to it. That answer counts, so it isn't asked about.
    """

    before: FreeFilament
    after: FreeFilament
    running: Sequence[PrintInQuestion]
    waiting: Sequence[PrintInQuestion]
    measured_id: UUID | None
    answered_id: UUID | None = None

    @property
    def unanswered(self) -> list[PrintInQuestion]:
        return [one for one in self.waiting if one.attempt_id != self.answered_id]


def open_question(weighed: Weighed, request: WeighRequest) -> WeighQuestion | None:
    """The question to show now. None: everything is answered, and nothing falls short."""
    return next(
        (one for one in _that_apply(weighed, request) if not _is_answered(one, weighed, request)),
        None,
    )


def _that_apply(weighed: Weighed, request: WeighRequest) -> list[WeighQuestion]:
    found = []
    # Typed grams say nothing about a print, and correcting a number upwards is what it is for.
    is_on_scale = request.gross_g is not None

    is_answer_known = bool(weighed.running) or weighed.answered_id is not None

    if weighed.running:
        found.append(WeighQuestion.PRINT_RUNNING)

    # The old amount stays, so nothing else can be asked about it.
    if is_answer_known and request.when is WeighedWhen.NOT_SURE:
        return found

    # Warnings must survive even when there are outstanding prints.
    heavier = is_on_scale and _is_heavier(weighed.before, weighed.after)
    if heavier and not request.legacy:
        found.append(WeighQuestion.HEAVIER)

    if weighed.measured_id is not None:
        found.append(WeighQuestion.MEASURED_PRINT)
    elif weighed.unanswered and not weighed.running and is_on_scale:
        found.append(WeighQuestion.UNCONFIRMED_PRINTS)

    if heavier and request.legacy and weighed.measured_id is None:
        found.append(WeighQuestion.HEAVIER)

    if weighed.after.short_g:
        found.append(WeighQuestion.SHORT)

    return found


def _is_answered(question: WeighQuestion, weighed: Weighed, request: WeighRequest) -> bool:
    match question:
        case WeighQuestion.PRINT_RUNNING:
            [first, *_] = weighed.running
            is_possible = request.when is not WeighedWhen.AFTER_END or first.can_have_ended

            return request.when is not None and is_possible and _is_about(request, first.attempt_id)
        case WeighQuestion.MEASURED_PRINT:
            return request.use_for_print is not None and _is_about(request, weighed.measured_id)
        case WeighQuestion.UNCONFIRMED_PRINTS:
            seen = request.seen_question
            was_reached = seen is not None and _ORDER.index(seen) >= _ORDER.index(question)
            waiting_ids = {one.attempt_id for one in weighed.unanswered}

            # A later question passes this one only for the prints that the page showed.
            return was_reached and waiting_ids <= set(request.seen_attempt_ids)
        case WeighQuestion.HEAVIER:
            # Keep the older explicit answer for clients without quick-write fields.
            return request.legacy and request.heavier_is_right
        case _:
            return False


def _is_about(request: WeighRequest, attempt_id: UUID | None) -> bool:
    """Another print than the page asked about needs an answer of its own."""
    return request.seen_attempt_id in (None, attempt_id)


def _is_heavier(before: FreeFilament, after: FreeFilament) -> bool:
    if before.net_g is None or after.net_g is None or before.certainty not in _KNOWN_WELL:
        return False

    return after.net_g - before.net_g > _DRIFT_G
