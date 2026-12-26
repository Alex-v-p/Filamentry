"""A file that became the project of a plate by itself, as its entry in the history keeps it."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter

from filamentry.imports.figures.facts import Moment, is_before
from filamentry.imports.figures.plate_state import PlateState, ProjectHere
from filamentry.imports.figures.which_project import ProjectReason


@dataclass(frozen=True)
class Takeover:
    """What the undo needs: which file took the place of which one."""

    plate_id: UUID
    old_file_id: UUID
    new_file_id: UUID
    # Of the new file, when it was saved later than the old one.
    saved_later_on: Moment | None = None


def between(
    before: Mapping[UUID, ProjectHere | None], after: Mapping[UUID, PlateState]
) -> tuple[Takeover, ...]:
    """The plates that got another project by itself, whichever file brought that about.

    An open question can be decided by a later file, or by a date that is found when a file is read
    again.
    """
    return tuple(
        _takeover(plate_id, earlier, here)
        for plate_id, state in after.items()
        if (earlier := before.get(plate_id)) is not None
        and (here := state.project) is not None
        and _has_taken_over(here, earlier)
    )


def _has_taken_over(here: ProjectHere, earlier: ProjectHere) -> bool:
    """Not when it is only the first project of a revision that came into use, or when the owner
    said so: that has an entry of its own."""
    is_by_itself = here.reason not in (ProjectReason.ONLY, ProjectReason.ANSWER)

    return here.file.file != earlier.file.file and is_by_itself


def _takeover(plate_id: UUID, earlier: ProjectHere, here: ProjectHere) -> Takeover:
    old, new = earlier.file.saved_at, here.file.saved_at
    is_saved_later = old is not None and new is not None and is_before(old, new)

    return Takeover(
        plate_id,
        UUID(earlier.file.file),
        UUID(here.file.file),
        saved_later_on=new if is_saved_later else None,
    )


_TAKEOVERS = TypeAdapter(tuple[Takeover, ...])


def as_facts(takeovers: tuple[Takeover, ...]) -> Any:
    return _TAKEOVERS.dump_python(takeovers, mode="json")


def from_facts(facts: Any) -> tuple[Takeover, ...]:
    return _TAKEOVERS.validate_python(facts or ())
