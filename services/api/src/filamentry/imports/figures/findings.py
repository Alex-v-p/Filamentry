"""What a comparison notes while it goes through the rows."""

from dataclasses import dataclass, field
from enum import StrEnum

from filamentry.imports.figures.rows import Row


@dataclass(frozen=True)
class Difference:
    row: Row
    # As text, for the words of the page. None: that side has nothing there.
    now: str | None = None
    made_for: str | None = None
    # Which value of a row with several, such as "bottom_layers".
    key: str | None = None


class ShapeReading(StrEnum):
    READ = "read"
    NOT_READ_HERE = "not_read_here"
    NOT_READ_THERE = "not_read_there"
    NOT_READ_IN_BOTH = "not_read_in_both"
    # The numbers of the plate were read, but nobody knows their unit, and as mm they differ.
    SIZE_UNKNOWN = "size_unknown"


@dataclass
class Findings:
    differences: list[Difference] = field(default_factory=list)
    missing_here: set[Row] = field(default_factory=set)
    missing_there: set[Row] = field(default_factory=set)
    missing_in_both: set[Row] = field(default_factory=set)
