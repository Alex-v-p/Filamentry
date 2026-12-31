"""Serialize fixture prints as 0c8fa100 did, before running the upgrade, never on readback."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from filamentry.printer.models import Attempt
from filamentry.spools.models import AttemptUsage, SettlementRow


def store_pushed_ledger(session: Session) -> None:
    """Quick rules: "an update changes no shown amount". Seed without post-0013 evidence."""
    session.flush()
    for attempt in session.scalars(select(Attempt)):
        # Installing fixture JSON isn't an edit. In particular it must not
        # advance the attempt version returned on an idempotent replay.
        lines = [
            {
                key: value
                for key, value in line.items()
                if key not in {"line_id", "weigh_in_id", "counted_at_log"}
            }
            for line in attempt.usage_lines
        ]
        session.execute(
            update(Attempt)
            .where(Attempt.id == attempt.id)
            .values(usage_lines=lines, updated_at=attempt.updated_at)
        )
    for usage in session.scalars(select(AttemptUsage)):
        if usage.uses:
            usage.uses = [
                {key: value for key, value in use.items() if key != "covered_by_other"}
                for use in usage.uses
            ]
    for row in session.scalars(select(SettlementRow)):
        row.forms_shown = [
            [
                {key: place[key] for key in ("spool_id", "slot_kind", "channel", "is_answered")}
                for place in form
            ]
            for form in row.forms_shown
        ]
        # Only actual slot history existed then. Stable replacement identities,
        # inferred origins and the upgrade marker were not stored.
        row.opened_lines = [
            {key: value for key, value in fact.items() if key != "from_uncertainty"}
            for fact in row.opened_lines
            if "interval_id" in fact
        ]
    session.flush()
    session.expire_all()
