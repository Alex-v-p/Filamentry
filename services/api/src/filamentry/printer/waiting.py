"""A saved result that isn't counted, because it may be about a print that is counted already.

It books nothing and its print holds its spools like any unconfirmed one. When the last question
"is it the same print?" is answered or gone it is booked as it was saved, unless something came up
since that the form would have asked about (D6, I366 and I367). Then it waits for the owner.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance
from filamentry.printer import filament_use, results, same_print
from filamentry.printer.contracts import WaitingBecause
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import SeenThen, WaitingForm, keep_form
from filamentry.spools import service as spools
from filamentry.spools.contracts import Settlement, UsageLine

_ANY_GRAMS = Decimal("0.001")


def has_to_wait(session: Session, attempt: Attempt) -> bool:
    """Of two results about what may be one print, only the first one saved counts."""
    others = same_print.open_questions(session, attempt)

    return any(results.is_counted(other) for other in others)


def keep_waiting(
    session: Session,
    attempt: Attempt,
    form: WaitingForm,
    because: WaitingBecause,
    *,
    needs_owner: bool = False,
) -> None:
    """Stores the result whole. Requires that nothing of the print is booked.

    ``needs_owner``: what ``only_owner_can_book`` said about lines that were saved before. Without
    it, a swap that came up since would be forgotten here, because the form is new.
    """
    kept = replace(form, saved_at=utc_now(), seen=None, needs_owner=needs_owner)
    # First the form itself, because its lines say which spools the print holds.
    keep_form(attempt, kept, because)
    keep_form(attempt, replace(kept, seen=_seen_now(session, attempt, kept)), because)


# --- Did something come up? -----------------------------------------------------------------------


def only_owner_can_book(
    session: Session, attempt: Attempt, form: WaitingForm | None, because: str | None
) -> bool:
    """Whether these saved lines wait for the owner, whatever becomes of the question about the
    print. Other times, a removal and putting back are no answer to it."""
    if form is None or because is None:
        return False

    return because != WaitingBecause.SAME_PRINT or something_came_up(session, attempt, form)


def something_came_up(session: Session, attempt: Attempt, form: WaitingForm) -> bool:
    """A swap during the print, a weighing that counts now, or one it relied on that is gone.

    What the owner answered when saving stays answered, and other times alone are no reason.
    """
    if form.needs_owner:
        return True

    if form.seen is None:
        return False

    now = _seen_now(session, attempt, form)

    weighed = form.seen.weighed
    if weighed:
        # Older waiting forms identified each reading by measured_at.isoformat().
        weighed = dict(weighed)
        for spool, value in weighed.items():
            if "T" in value:
                identity = spools.weighing_id_at(
                    session, UUID(spool), datetime.fromisoformat(value)
                )
                if identity is None:
                    return True
                weighed[spool] = str(identity)
    return (now.spools, now.weighed) != (form.seen.spools, weighed)


def has_other_spools(session: Session, attempt: Attempt, form: WaitingForm) -> bool:
    """Whether a slot of the print holds something else than when its result was saved."""
    if form.seen is None:
        return False

    filament_use.report(session, attempt)

    return tuple(sorted(spools_in_slots(session, attempt.id))) != form.seen.spools


def _seen_now(session: Session, attempt: Attempt, form: WaitingForm) -> SeenThen:
    # The spools follow from what was told about the print.
    filament_use.report(session, attempt)

    return SeenThen(
        spools=tuple(sorted(spools_in_slots(session, attempt.id))),
        weighed={
            str(spool_id): str(weighing.weigh_in_id)
            for spool_id, weighing in weighed_during(session, attempt, form.lines or ()).items()
        },
    )


def spools_in_slots(session: Session, attempt_id: UUID) -> set[str]:
    """Slot and spool, for every spool that was in a slot of the print."""
    return {
        f"{one.slot_kind}:{one.channel}:{one.spool_id}"
        for one in spools.spools_of_print(session, attempt_id)
        if one.slot_kind is not None
    }


@dataclass(frozen=True)
class WeighingMoment:
    weigh_in_id: UUID
    weighed_at: datetime
    effective_weighed_at: datetime


def weighed_during(
    session: Session, attempt: Attempt, lines: Sequence[UsageLine]
) -> dict[UUID, WeighingMoment]:
    """Per spool, the weighing that lies or may lie before the end of the print.

    The ledger is asked, by trying to book a little without an answer, so that the form asks exactly
    what the save would refuse.
    """
    found: dict[UUID, WeighingMoment] = {}

    for spool_id in {line.spool_id for line in lines if line.spool_id is not None}:
        try:
            spools.free_filament(
                session,
                [spool_id],
                if_settled=[_little_of(attempt, spool_id)],
            )
        except ConflictError as refusal:
            if refusal.code == "weigh_in_during_print":
                found[spool_id] = WeighingMoment(
                    weigh_in_id=UUID(refusal.context["weigh_in_id"]),
                    weighed_at=datetime.fromisoformat(refusal.context["weighed_at"]),
                    effective_weighed_at=datetime.fromisoformat(
                        refusal.context["effective_weighed_at"]
                    ),
                )

    return found


def _little_of(attempt: Attempt, spool_id: UUID) -> Settlement:
    return Settlement(
        attempt_id=attempt.id,
        planned_run_id=None,
        times=filament_use.times_of(attempt),
        lines=(UsageLine(spool_id, None, _ANY_GRAMS, Provenance.MANUAL),),
        request_key="",
        corrects=attempt.settlement_number if attempt.usage_confirmed else None,
        simulated=attempt.simulated,
    )
