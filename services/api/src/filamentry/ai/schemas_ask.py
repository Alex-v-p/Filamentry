"""Shapes of a question, its answer, and the changes that AI proposes."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.ai.contracts import ChangeSort, ChangeState, RunStatus
from filamentry.ai.print_check_rules import Handling, PrintCheckTitle, PrinterSays
from filamentry.ai.schemas_detection import PrintCoverageOut
from filamentry.ai.text import PlainText
from filamentry.core.clock import local_timezone
from filamentry.core.quantities import Seconds, UtcInstant, format_decimal
from filamentry.printer.contracts import OwnerResult
from filamentry.printer.schemas import HeaderResult


# ── Text with named places ──────────────────────────────────────────────────────────────────────
class AnswerText(BaseModel):
    type: Literal["text"] = "text"
    text: str


class ValueKind(StrEnum):
    GRAMS = "grams"
    MILLIMETRES = "millimetres"
    PERCENT = "percent"
    COUNT = "count"
    SECONDS = "seconds"
    BYTES = "bytes"
    DAY = "day"
    INSTANT = "instant"
    WORDS = "words"  # a tag, a colour, a quoted note


class AnswerValue(BaseModel):
    """A number, date or word that the app filled in, never the model."""

    type: Literal["value"] = "value"
    kind: ValueKind
    value: str


class AnswerLink(BaseModel):
    type: Literal["link"] = "link"
    kind: str
    id: UUID
    name: str
    code: str | None
    is_demo: bool


AnswerPart = Annotated[AnswerText | AnswerValue | AnswerLink, Field(discriminator="type")]
type Line = list[AnswerPart]


def line(*parts: str | AnswerValue | AnswerLink) -> Line:
    """Plain words and the values and names that the app filled in."""
    return [AnswerText(text=part) if isinstance(part, str) else part for part in parts]


def grams_value(grams: Decimal) -> AnswerValue:
    return AnswerValue(kind=ValueKind.GRAMS, value=format_decimal(grams))


def words_value(words: str) -> AnswerValue:
    return AnswerValue(kind=ValueKind.WORDS, value=words)


def count_value(count: int) -> AnswerValue:
    return AnswerValue(kind=ValueKind.COUNT, value=str(count))


def day_value(moment: datetime) -> AnswerValue:
    day = moment.astimezone(local_timezone()).date()

    return AnswerValue(kind=ValueKind.DAY, value=day.isoformat())


# ── Asking ──────────────────────────────────────────────────────────────────────────────────────
class SubjectKind(StrEnum):
    MODEL = "model"
    PLAN = "plan"
    PRINT = "print"


class QuestionSubject(BaseModel):
    kind: SubjectKind
    id: UUID


class SubjectFrom(StrEnum):
    """Why the question was taken for its subject."""

    OPEN = "open"  # "which was open"
    CHOSEN = "chosen"  # "You chose X."
    NAMED = "named"  # by the words of the question
    LAST_OPENED = "last_opened"  # "the last model you opened"


class QuestionRequest(BaseModel):
    question: Annotated[PlainText, Field(min_length=1, max_length=200)]
    # What was open when it was asked, or what the owner picked instead.
    subject: QuestionSubject | None = None
    is_chosen: bool = False
    # The question of this tab that it replaces, which is then cancelled.
    replaces_run_id: UUID | None = None


class QuestionOutcome(StrEnum):
    ANSWER = "answer"
    FILTERS = "filters"
    PRINT_CHECK = "print_check"
    CHANGE = "change"
    SUGGEST_TAGS = "suggest_tags"
    WHICH_ONE = "which_one"
    NO_SOURCE = "no_source"
    PRINTER_COMMAND = "printer_command"
    NOT_ABOUT_THE_APP = "not_about_the_app"
    UNUSABLE_REPLY = "unusable_reply"
    TOO_LATE = "too_late"
    NO_ANSWER = "no_answer"  # the node stopped answering
    CANCELLED = "cancelled"
    SAMPLE_ONLY = "sample_only"
    NO_SAMPLE_ANSWER = "no_sample_answer"
    NO_LONGER_KEPT = "no_longer_kept"


class AnswerSource(BaseModel):
    kind: str
    id: UUID | None
    line: Line


class SpoolAmount(BaseModel):
    """A row of the planner's numbers under "Why doesn't it fit". None: unknown."""

    spool: AnswerLink
    on_spool: AnswerValue | None
    weighed_at: UtcInstant | None
    reserved: AnswerValue | None
    needed: AnswerValue | None
    together: AnswerValue | None  # reserved and needed
    short: AnswerValue | None
    is_at_least: bool
    plates: list[AnswerLink]


class AnswerWarning(BaseModel):
    """A sentence that never leaves the figures, such as "The label is using Black A"."""

    code: str
    line: Line


class TextBy(StrEnum):
    AI = "ai"
    APP = "app"  # "Worked out by the planner, not by AI", and the prepared text of the sample AI


class WrittenAnswer(BaseModel):
    """Always with a source. ``not_known`` is empty when nothing is missing."""

    title: Line
    sentences: list[Line]
    amounts: list[SpoolAmount]
    # About a spool in use, and what else goes with the figures.
    warnings: list[AnswerWarning]
    sources: list[AnswerSource]
    not_known: list[Line]
    main_link: AnswerLink | None
    other_link: AnswerLink | None
    text_by: TextBy


class ChosenFilter(BaseModel):
    """One filter of the library with its values, as the address of the page names it."""

    name: str
    values: list[str]


class WordTakenFor(BaseModel):
    word: str
    filter: ChosenFilter


class QuestionFilters(BaseModel):
    filters: list[ChosenFilter]  # in the order of the question
    taken_for: list[WordTakenFor]
    unused_words: list[str]


class CheckedProblem(BaseModel):
    kind: str
    alert_id: UUID
    last_seen_at: UtcInstant
    handling: Handling
    is_in_newest_check: bool


class PrinterReport(BaseModel):
    says: PrinterSays
    last_status_at: UtcInstant | None
    is_fresh: bool
    percent: int | None
    ended_at: UtcInstant | None


class EndedPrint(BaseModel):
    """How the print of the answer ended: what was reported, beside what the owner says."""

    # Without a record of the print, the name that the printer gave.
    name: str | None
    # As the printer reported it; for a print logged by hand as the owner entered it.
    result: HeaderResult
    # None: nobody noted yet how it went.
    owner_result: OwnerResult | None
    # False: it ended somewhere between the next two moments, or nobody knows when.
    end_seen: bool
    last_printing_at: UtcInstant | None
    # The first status after it, or the end itself when that was seen.
    first_after_at: UtcInstant | None


class PrintCheckOut(BaseModel):
    """``print_check_rules.PrintCheck`` with the facts it was made from."""

    title: PrintCheckTitle
    about: AnswerLink | None
    picture_taken_at: UtcInstant | None
    has_picture: bool  # False with a time: it is no longer kept
    # Of the printer now, or of an older print by its own records.
    printer: PrinterReport
    # None: the print still goes on, or no print is known.
    ended: EndedPrint | None
    coverage: PrintCoverageOut | None
    open_problems: list[CheckedProblem]
    earlier_problems: list[CheckedProblem]
    may_say_nothing_unusual: bool
    nothing_new_since: UtcInstant | None
    not_checked_since: UtcInstant | None


# ── Changes to the library ──────────────────────────────────────────────────────────────────────
ChangeName = Annotated[PlainText, Field(min_length=1, max_length=100)]


class ChangeItem(BaseModel):
    model_id: UUID
    name: str
    is_demo: bool
    is_removed: bool  # taken out of the collection instead of put in


class LibraryChangeOut(BaseModel):
    id: UUID
    run_id: UUID
    sort: ChangeSort
    state: ChangeState
    collection: AnswerLink | None
    # The name of the new collection, or the tag.
    name: str | None
    # A collection that has this name already.
    same_name: AnswerLink | None
    items: list[ChangeItem]
    sample: bool
    made_at: UtcInstant
    ends_at: UtcInstant
    decided_at: UtcInstant | None


class AcceptChangeRequest(BaseModel):
    name: ChangeName | None
    # The ticked ones. A list that isn't the present one is refused with the new list.
    model_ids: Annotated[list[UUID], Field(min_length=1, max_length=1000)]
    # "Add to the existing one".
    collection_id: UUID | None = None


class UndoneChange(BaseModel):
    change: LibraryChangeOut
    # What stays, because it was changed since.
    kept: list[AnswerLink]


class ChangePanelRequest(BaseModel):
    panel_id: UUID


# ── One question ────────────────────────────────────────────────────────────────────────────────
class StartedQuestion(BaseModel):
    """What the save of a question stores for good, so never any of its text."""

    run_id: UUID


class AskedQuestion(BaseModel):
    run_id: UUID
    status: RunStatus
    # None after 30 days.
    question: str | None
    subject: AnswerLink | None
    is_subject_chosen: bool
    subject_from: SubjectFrom | None
    asked_at: UtcInstant
    finished_at: UtcInstant | None

    # While it waits.
    questions_before: int | None
    longest_wait_s: Seconds | None
    # A code of what it is doing now.
    doing: str | None

    # None until it is done. At most one of the four below is set.
    outcome: QuestionOutcome | None
    answer: WrittenAnswer | None
    filters: QuestionFilters | None
    print_check: PrintCheckOut | None
    change: LibraryChangeOut | None

    # Named first when the question also asked for something that the app never does.
    refused_printer_command: bool
    # At most 6, with ``which_one``.
    candidates: list[AnswerLink]
    model_name: str | None
    sample: bool
