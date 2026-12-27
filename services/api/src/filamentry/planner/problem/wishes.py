"""What the owner changed since the accepted plan: the draft, and changes that aren't saved yet.

Pins and "Print this one first" belong to a plan and to no project, so those of the accepted plan
go on until the draft has another value for them.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.planner import draft as stored_draft
from filamentry.planner.plan_contracts import DraftKind, StoredPlan, draft_field
from filamentry.planner.plan_models import DRAFT_ID, DraftRow
from filamentry.planner.schemas_draft import DraftChange, PinChange, field_of

_READ: TypeAdapter[DraftChange] = TypeAdapter(DraftChange)


class Wishes:
    """One value per field: the last change counts."""

    def __init__(self, changes: Iterable[DraftChange] = ()) -> None:
        self._by_field = {field_of(change): change for change in changes}

    @classmethod
    def stored(cls, values: Mapping[str, Any]) -> Wishes:
        """From a draft as it is kept in its table or in a plan."""
        return cls(_READ.validate_python(value) for value in values.values())

    def with_changes(self, changes: Sequence[DraftChange]) -> Wishes:
        return Wishes([*self._by_field.values(), *changes])

    def get[T: DraftChange](self, kind: type[T], *about: UUID | int) -> T | None:
        found = self._by_field.get(draft_field(_kind_of(kind), *about))

        return found if isinstance(found, kind) else None

    def of_kind[T: DraftChange](self, kind: type[T]) -> list[T]:
        return [change for change in self._by_field.values() if isinstance(change, kind)]

    def all(self) -> list[DraftChange]:
        return list(self._by_field.values())

    def as_stored(self) -> dict[str, Any]:
        return {name: one.model_dump(mode="json") for name, one in self._by_field.items()}


def _kind_of(kind: type[Any]) -> DraftKind:
    # Every kind of change is a body with one literal.
    [value] = kind.model_fields["kind"].annotation.__args__

    return DraftKind(value)


def current_wishes(session: Session, accepted: StoredPlan | None) -> Wishes:
    """The draft of now, on top of the pins of the accepted plan."""
    pins = [] if accepted is None else pins_of(accepted)

    drafted = Wishes.stored(stored_draft.used_changes(session))

    return Wishes(pins).with_changes(drafted.all())


def pins_of(plan: StoredPlan) -> list[DraftChange]:
    """The pins that still hold. One without a place was taken away when that plan was made."""
    pins = Wishes.stored(plan.draft).of_kind(PinChange)

    return [pin for pin in pins if pin.place is not None]


def draft_version(session: Session) -> int:
    """0: nothing was ever changed."""
    return (
        session.scalar(
            select(DraftRow.version)
            .where(DraftRow.id == DRAFT_ID)
            .execution_options(populate_existing=True)
        )
        or 0
    )
