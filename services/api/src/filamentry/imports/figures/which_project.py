"""Which file is the project of a plate, per combination of revisions."""

from dataclasses import dataclass, replace
from enum import StrEnum

from filamentry.imports.figures.compare import compare
from filamentry.imports.figures.facts import Filament, Moment, PlateFacts, is_before


class ProjectReason(StrEnum):
    """Why this file is the project here."""

    ONLY = "only"  # nr. 1: there was none
    SAME = "same"  # nr. 2: everything that is compared is the same
    DATE = "date"  # nr. 3: saved last
    NO_FIGURES = "no_figures"  # nr. 4: the one of the drop without figures
    ANSWER = "answer"  # the owner said so


class Gone(StrEnum):
    DELETED = "deleted"
    MOVED = "moved"


@dataclass(frozen=True)
class ProjectFile:
    """A 3MF that holds a plate with its shapes and print settings."""

    file: str
    # What the file says about this plate, without anything that was changed in the app.
    facts: PlateFacts
    # None when the file doesn't say it, or says a date that was later than the moment it came.
    saved_at: Moment | None = None
    drop: str | None = None
    has_figures: bool = False
    # The plate keeps the settings and the date of a project that left it.
    gone: Gone | None = None


@dataclass(frozen=True)
class Decision:
    """``becomes`` None: Filamentry doesn't guess, the page asks."""

    becomes: bool | None
    reason: ProjectReason | None = None


def which_is_project(here: ProjectFile | None, new: ProjectFile) -> Decision:
    """The table with 5 rows; the first that applies."""
    if here is None:
        return Decision(True, ProjectReason.ONLY)

    if compare(here.facts, new.facts, are_two_files=True).is_same:
        return Decision(not _is_saved_before(new, here), ProjectReason.SAME)

    if _is_saved_before(here, new):
        return Decision(True, ProjectReason.DATE)

    if here.gone is not None:
        # Nobody can look at a file that is gone, so an older one never takes its place by itself.
        return Decision(None)

    if _is_saved_before(new, here):
        return Decision(False, ProjectReason.DATE)

    came_together = new.drop is not None and new.drop == here.drop

    if came_together and new.has_figures != here.has_figures:
        return Decision(not new.has_figures, ProjectReason.NO_FIGURES)

    return Decision(None)


def _is_saved_before(first: ProjectFile, second: ProjectFile) -> bool:
    if first.saved_at is None or second.saved_at is None:
        return False

    return is_before(first.saved_at, second.saved_at)


def other_filaments(project: PlateFacts, file: PlateFacts) -> tuple[Filament, ...] | None:
    """The filaments of a 3MF with figures that was sliced for others than the project has.

    None: they are the same, or one of the two doesn't say it.
    """
    found = compare(replace(project, content=None), file)
    names = {one.row.code for one in found.differences}

    if not names & {"material", "colour"} or not file.filaments:
        return None

    return tuple(Filament(one.material, one.colour) for one in file.filaments if one.is_used)
