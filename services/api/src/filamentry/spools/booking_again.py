"""Booking what was taken back before, such as after an undone merge.

A slot can have changed in between, and that change couldn't open a line in a print of which
nothing was booked. So the print is compared with the slots right after it is booked again.
"""

from dataclasses import replace

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.spools.contracts import Settlement, SettlementResult
from filamentry.spools.reopened_prints import open_in_print
from filamentry.spools.settlement_result import describe_settlement
from filamentry.spools.settlements import settle_attempt


def settle_again(session: Session, actor: Actor, settlement: Settlement) -> SettlementResult:
    """``settle_attempt`` for an answer that the owner gave before, without a form now.

    It gets an open line for every spool that the slot has beside the charged one and that no form
    of the owner showed. Requires the locks on the print and every spool.
    """
    settled = settle_attempt(
        session, actor, replace(settlement, form_showed=None, books_again=True)
    )

    if not settled.changed or not open_in_print(session, settlement.attempt_id, settled.number):
        return settled

    now = describe_settlement(session, settlement.attempt_id, changed=True)

    return replace(now, reservations=settled.reservations, event_id=settled.event_id)
