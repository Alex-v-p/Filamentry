"""What the owner changes on an alert, kept beside the entry so that an undo can put it back."""

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from filamentry.alerts.models import Incident


@dataclass(frozen=True)
class OwnerState:
    """The dot, the answer, and the closing that an answer can bring. Named as in ``Incident``."""

    # Tells whether the alert became new again since.
    new_since: datetime
    handled_at: datetime | None
    handled_by_answer: bool
    answer: str | None
    resolved_at: datetime | None
    closed_by: str | None

    @property
    def is_new(self) -> bool:
        return self.handled_at is None

    @property
    def dot(self) -> tuple[datetime, datetime | None, bool]:
        return self.new_since, self.handled_at, self.handled_by_answer

    @property
    def closing(self) -> tuple[datetime | None, str | None]:
        return self.resolved_at, self.closed_by


def state_of(incident: Incident) -> OwnerState:
    return OwnerState(
        new_since=incident.new_since,
        handled_at=incident.handled_at,
        handled_by_answer=incident.handled_by_answer,
        answer=incident.answer,
        resolved_at=incident.resolved_at,
        closed_by=incident.closed_by,
    )


def stored(state: OwnerState) -> dict[str, Any]:
    """As a fact of an entry: JSON values only."""
    return {
        name: value.isoformat() if isinstance(value, datetime) else value
        for name, value in asdict(state).items()
    }


def read(facts: dict[str, Any]) -> OwnerState:
    return OwnerState(
        new_since=datetime.fromisoformat(facts["new_since"]),
        handled_at=_instant(facts["handled_at"]),
        handled_by_answer=facts["handled_by_answer"],
        answer=facts["answer"],
        resolved_at=_instant(facts["resolved_at"]),
        closed_by=facts["closed_by"],
    )


def _instant(text: str | None) -> datetime | None:
    return None if text is None else datetime.fromisoformat(text)
