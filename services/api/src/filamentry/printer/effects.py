"""What saving a form would do to the spools. A preview is the save itself, taken back."""

from collections.abc import Callable
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.plan_port import ResultMeant, plan
from filamentry.core.plan_schemas import PlanEffectOut
from filamentry.printer.completion import to_confirm
from filamentry.printer.contents import contents_of
from filamentry.printer.form_lines import spool_ref
from filamentry.printer.models import Attempt
from filamentry.printer.result_contracts import ResultEffect, SavedAs, SpoolEffect
from filamentry.printer.results import is_by_hand
from filamentry.printer.saved_form import as_usage, saved_form
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock
from filamentry.spools.free_filament_types import FreeFilament

_ZERO = Decimal(0)


def effect_of(
    session: Session, save: Callable[[], Attempt], tokens: list[str] | None = None
) -> ResultEffect:
    """Raises what saving would raise. Leaves no row behind."""
    before = spools.free_filament(session)
    stock = {one.spool_id: one for one in spools.list_stock(session)}
    tried = session.begin_nested()

    try:
        attempt = save()
        session.flush()
        after = spools.free_filament(session, before)
        form = saved_form(session, attempt)
        used = as_usage(attempt.usage_lines) or (form.lines if form else None) or ()
        named = {line.spool_id for line in (form.lines if form else None) or ()}
        # Asked before it is taken back, so the plan is compared with what is saved here.
        of_plan = plan().effect_of_result(
            session,
            ResultMeant(
                attempt_id=attempt.id,
                planned_run_id=attempt.planned_run_id,
                good_pieces=_good_pieces(session, attempt),
                used_g={line.spool_id: line.grams for line in used if line.spool_id is not None},
            ),
        )

        return ResultEffect(
            overdraw_tokens=tokens or [],
            spools=[
                _effect_on(stock[spool_id], before[spool_id], after[spool_id])
                for spool_id in sorted(before, key=lambda one: (stock[one].label, one))
                if spool_id in named or before[spool_id] != after[spool_id]
            ],
            is_saved_as=_saved_as(session, attempt),
            held_unknown_spool=not is_by_hand(attempt)
            and any(line.spool_id is None and line.grams != 0 for line in used),
            plan=None if of_plan is None else PlanEffectOut.model_validate(of_plan),
        )
    finally:
        tried.rollback()


def _good_pieces(session: Session, attempt: Attempt) -> dict[UUID, int] | None:
    """None: nobody knows what was on the plate, or how much of it came out good."""
    rows = contents_of(session, attempt.id)
    good = {row.revision_id: row.good for row in rows if row.good is not None}

    return good if attempt.contents_known and len(good) == len(rows) else None


def _effect_on(stock: SpoolStock, before: FreeFilament, after: FreeFilament) -> SpoolEffect:
    came_off = after.net_g is not None and before.net_g is not None and after.net_g < before.net_g
    is_over = came_off and after.net_g is not None and after.net_g < 0

    return SpoolEffect(
        spool=spool_ref(stock),
        before_g=before.net_g,
        after_g=after.net_g,
        after_is_at_most=after.is_upper_bound,
        released_g=max(before.listed_g - after.listed_g, _ZERO),
        over_by_g=-after.net_g if is_over and after.net_g is not None else None,
        new_plates_g=after.new_plates_g,
        is_held=any(hold.grams is None and hold.counts for hold in after.holds),
    )


def _saved_as(session: Session, attempt: Attempt) -> SavedAs:
    if attempt.waiting_because is not None:
        return SavedAs.NOT_COUNTED

    waits = (
        session.scalar(to_confirm(include_missing_results=True).where(Attempt.id == attempt.id))
        is not None
    )

    return SavedAs.STAYS_IN_LIST if waits else SavedAs.DONE
