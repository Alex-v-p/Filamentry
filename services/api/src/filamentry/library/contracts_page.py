"""Fit, size, related models and editing: what the page of one model saves (D2).

Other modules import these from ``contracts.py``.
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

# --- Fit ----------------------------------------------------------------------------------------


class FitResult(StrEnum):
    """The owner's latest verdict on a revision. A confirmed fit can outrank a newer revision."""

    UNTESTED = "untested"
    FIT_CONFIRMED = "fit_confirmed"
    POOR_FIT = "poor_fit"
    FAILED = "failed"


class FitReason(StrEnum):
    """What was wrong. Too tight and too loose exclude each other."""

    TOO_TIGHT = "too_tight"
    TOO_LOOSE = "too_loose"
    SOMETHING_ELSE = "something_else"


class FitLinkEnd(StrEnum):
    """Why a print no longer goes with the fit result that it gave."""

    # The fit result stays, because the piece was of this model.
    OTHER_REVISION = "other_revision"
    NOT_GOOD = "not_good"  # it became Failed or Cancelled
    # The piece wasn't of this model, or there was no print: the revision becomes "Not checked".
    OTHER_MODEL = "other_model"
    REMOVED = "removed"


# --- Size ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SizeMm:
    """The outside size in millimetres."""

    x: Decimal
    y: Decimal
    z: Decimal


@dataclass(frozen=True)
class MeasuredSize:
    """What the owner measured, in millimetres. A side that he didn't measure is None."""

    x: Decimal | None = None
    y: Decimal | None = None
    z: Decimal | None = None

    @property
    def sides(self) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
        return self.x, self.y, self.z


class SizeUnit(StrEnum):
    """What the numbers of a file without a unit mean, in the words of the owner."""

    MM = "mm"
    CM = "cm"
    INCH = "inch"
    # Offered while a very small file is added (D3), not in the form of a revision.
    METRE = "m"
    UNKNOWN = "unknown"  # "I don't know": no sizes are shown


class SizeOrigin(StrEnum):
    FILE = "file"  # the file says its unit
    ASSUMED_MM = "assumed_mm"  # it doesn't, and nobody said anything
    SET_BY_YOU = "set_by_you"  # the owner said which unit it is
    MEASURED = "measured"  # the owner's own size


@dataclass(frozen=True)
class RevisionSize:
    """How large a revision is, from ``sizes.size_of``: the only place that decides it."""

    # What Size, search, the filters and Compare use. None: unknown.
    value: SizeMm | None = None
    origin: SizeOrigin | None = None
    # When the owner set the unit or measured it.
    set_at: datetime | None = None
    # Of a file with several plates, in its order. ``value`` is then the largest one.
    per_plate: tuple[SizeMm, ...] = ()
    # What the file says, when the owner's own size counts instead.
    in_file: SizeMm | None = None
    in_file_origin: SizeOrigin | None = None
    measured: MeasuredSize | None = None
    # The numbers in the file, of its largest plate, and how many millimetres one of them is.
    # None: there is no file with a shape, or its unit is unknown.
    file_numbers: SizeMm | None = None
    mm_per_unit: Decimal | None = None
    file_has_unit: bool = False


# --- What the owner saves -----------------------------------------------------------------------


@dataclass(frozen=True)
class FitSave:
    """ "Did it fit?" With "Not checked" only the verdict and the version count."""

    verdict: FitResult
    version: int  # of the revision
    reasons: tuple[FitReason, ...] = ()
    other_reason: str | None = None
    note: str | None = None  # the note of the revision
    noted_on: date | None = None  # None: today
    attempt_id: UUID | None = None  # "Which print did you try?"
    measured: MeasuredSize | None = None
    # "Use revision b from now on". False changes nothing about which one is in use.
    use_now: bool = False


@dataclass(frozen=True)
class UnitSave:
    """ "Which unit is this file in?": a unit, or what the owner measured. Exactly one of them."""

    version: int  # of the revision
    choice: SizeUnit | None = None
    measured: MeasuredSize | None = None
    # Other revisions without a unit. They get the unit too, never the measured size.
    also_revision_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class ModelEdit:
    """Everything on the form "Edit". It is saved completely or not at all."""

    # What the form was filled with (``ModelHead.basis``): another one now is a conflict.
    basis: str
    name: str
    description: str | None
    creator: str | None
    licence: str | None
    notes: str | None
    other_names: tuple[str, ...]
    collections: tuple[str, ...]
    tags: tuple[str, ...]
    # Whether the form had the field: a model with several links is changed on its page.
    has_link_field: bool = False
    link: str | None = None


class RelatedAnswer(StrEnum):
    """The answer to "Looks like another model", once per pair."""

    LINKED = "linked"
    NOT_RELATED = "not_related"


@dataclass(frozen=True)
class RemovedFile:
    """A file that was taken out of its model, for the module that writes the history."""

    model_file_id: UUID
    model_id: UUID
    revision_id: UUID | None
    stored_file_id: UUID
    display_name: str
    # Only a file from a watched folder can be put back, because it was forgotten, not deleted.
    can_be_restored: bool
