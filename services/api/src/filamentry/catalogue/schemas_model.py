"""What the page of one model and Compare answer (D2). Codes and values only."""

from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.library.schemas_page import (
    ComparedRevision,
    LibraryFileRow,
    LibraryModelPage,
    RevisionCard,
)
from filamentry.printer.schemas import AttemptView


class PageAction(StrEnum):
    PRINT_AGAIN = "print_again"
    ARCHIVE = "archive"
    DELETE_REVISION = "delete_revision"  # the shown one


class ReasonCode(StrEnum):
    """Why something isn't possible now: the first reason that applies, in the order of D2."""

    HAS_PRINTS = "has_prints"
    PRINTING_NOW = "printing_now"
    PLANNED = "planned"
    LAST_REVISION = "last_revision"
    NO_REVISION = "no_revision"
    NO_FILE = "no_file"
    ARCHIVED = "archived"
    SEVERAL_PARTS = "several_parts"


class PrintButton(StrEnum):
    PRINT_AGAIN = "print_again"
    PLAN_A_PRINT = "plan_a_print"


class EstimatedGrams(BaseModel):
    """Figures that count, added up. An unknown one is never 0."""

    known_g: Grams | None  # null: nothing is known
    # False: ``known_g`` is "at least", because the figures of a plate are missing or don't count.
    is_complete: bool


class RevisionPlates(BaseModel):
    count: int
    grams: EstimatedGrams


class PageRevision(RevisionCard):
    plates: RevisionPlates | None  # null: fewer than two plates


class ModelPage(LibraryModelPage):
    active_manual: list[AttemptView] = Field(default_factory=list)
    revisions: list[PageRevision]
    # The figures and the plates of the shown revision. Null until ``imports`` answers them in one
    # call; then their place on the page stays closed.
    figures: None = None
    plates: None = None
    # What is possible now. Null: it is.
    can: dict[PageAction, ReasonCode | None]
    button: PrintButton | None  # null for a model with several parts


# --- Files ----------------------------------------------------------------------------------------


class ProjectOfPlate(BaseModel):
    plate_id: UUID
    plate_name: str


class FileRow(LibraryFileRow):
    # Since when its watched folder is out of reach. The copy in the library can be downloaded.
    folder_offline_since: UtcInstant | None
    project_of: list[ProjectOfPlate]  # "Your project"


class ModelFiles(BaseModel):
    files: list[FileRow]
    is_being_added: bool  # a file of this model is still being read


# --- Compare --------------------------------------------------------------------------------------


class ComparedRow(StrEnum):
    HEIGHT = "height"
    FOOTPRINT = "footprint"
    NOTE = "note"
    MATERIAL = "material"
    USED = "used"
    ESTIMATE = "estimate"
    PRINT_TIME = "print_time"
    RESULT = "result"


class DifferenceCode(StrEnum):
    """The second one compared with the first."""

    SAME = "same"
    DIFFERENT = "different"
    CANT_COMPARE = "cant_compare"  # one side is unknown
    TALLER = "taller"
    SHORTER = "shorter"
    WIDER = "wider"
    NARROWER = "narrower"
    DEEPER = "deeper"
    LESS_DEEP = "less_deep"
    MORE = "more"
    LESS = "less"
    LONGER = "longer"
    LESS_LONG = "less_long"


class DifferenceUnit(StrEnum):
    MM = "mm"
    GRAMS = "g"
    SECONDS = "s"


class Difference(BaseModel):
    code: DifferenceCode
    amount: Decimal | None = None  # above 0
    unit: DifferenceUnit | None = None


class RowDifference(BaseModel):
    row: ComparedRow
    # Two for a footprint that differs both ways. Empty: a note and a result have no difference.
    differences: list[Difference]


class ComparedSide(ComparedRevision):
    used_g: Grams | None  # of the last good print
    estimate: EstimatedGrams | None  # null: no estimate
    print_time_s: Seconds | None


class ModelComparison(BaseModel):
    first: ComparedSide
    second: ComparedSide
    is_same_model: bool
    # In the order of D2. A row about which neither side has anything is left out.
    rows: list[RowDifference]
