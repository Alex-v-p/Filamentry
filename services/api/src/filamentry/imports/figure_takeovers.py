"""A file that became the project of a plate by itself, as its entry in the history keeps it."""

from dataclasses import dataclass, field
from typing import Any, Self
from uuid import UUID

from pydantic import TypeAdapter

from filamentry.imports.figures.facts import Moment
from filamentry.imports.models import Plate


@dataclass(frozen=True)
class PlateLayout:
    """The objects that the project of the plate has on it, and the ones that are no part yet."""

    objects: dict[str, int] = field(default_factory=dict)
    unassigned: list[str] = field(default_factory=list)

    @classmethod
    def of(cls, plate: Plate) -> Self:
        return cls(dict(plate.objects), list(plate.unassigned_objects))


@dataclass(frozen=True)
class Takeover:
    """What the undo needs: the file from before, and what the plate looked like with each."""

    plate_id: UUID
    old_file_id: UUID
    new_file_id: UUID
    layout_before: PlateLayout
    layout_after: PlateLayout
    # Of the new file, when it was saved later than the old one.
    saved_later_on: Moment | None = None

    def layout_with(self, *, is_new_project: bool) -> PlateLayout:
        return self.layout_after if is_new_project else self.layout_before


_TAKEOVERS = TypeAdapter(tuple[Takeover, ...])


def as_facts(takeovers: tuple[Takeover, ...]) -> Any:
    return _TAKEOVERS.dump_python(takeovers, mode="json")


def from_facts(facts: Any) -> tuple[Takeover, ...]:
    return _TAKEOVERS.validate_python(facts or ())
