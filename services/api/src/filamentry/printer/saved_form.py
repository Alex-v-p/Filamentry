"""What the owner said in a result form: as it is confirmed, and as it is kept while it isn't
counted.

A kept form (``Attempt.waiting_result``) booked nothing. It stands in the form as a proposal, and it
says which spools the print holds.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.library.contracts import FitResult
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import OwnerResult, WaitingBecause
from filamentry.printer.models import Attempt
from filamentry.printer.results import is_by_hand, is_counted
from filamentry.spools.contracts import UsageLine


@dataclass(frozen=True)
class ContentResult:
    revision_id: UUID
    good: int | None
    failed: int | None
    fit: FitResult | None = None


@dataclass(frozen=True)
class PrintTimes:
    """The times of a print logged by hand, as the owner gives them. None: unknown."""

    started_at: datetime | None
    ended_at: datetime | None


@dataclass(frozen=True)
class Photo:
    file_id: UUID
    media_type: str


@dataclass(frozen=True)
class Confirmation:
    """``lines`` None leaves the usage for later; everything else can be saved without it.

    ``result`` None: as the print stands now, which at first is what the printer reported.
    Confirming again: the same lines change nothing, other lines need ``corrects``. The result, the
    counts and the notes can always be changed.
    """

    result: OwnerResult | None = None
    lines: tuple[UsageLine, ...] | None = None
    contents: tuple[ContentResult, ...] = ()
    notes: str | None = None
    photo: Photo | None = None
    elapsed_s: int | None = None
    times: PrintTimes | None = None
    # The number of the settlement being corrected.
    corrects: int | None = None

    @property
    def is_only_an_addition(self) -> bool:
        """A note, a photo or a duration alone says nothing about how it went."""
        has_answer = self.result is not None or self.lines is not None or bool(self.contents)
        has_addition = any(
            one is not None for one in (self.notes, self.photo, self.elapsed_s, self.times)
        )

        return has_addition and not has_answer


# --- Kept while it isn't counted ------------------------------------------------------------------


@dataclass(frozen=True)
class SeenThen:
    """What the form asked about when it was saved, to see whether something came up since.

    ``spools``: which were in the slots of the print. ``weighed``: per spool of the form, the
    weighing that lay or may have lain before the end.
    """

    spools: tuple[str, ...] = ()
    weighed: Mapping[str, str] | None = None


@dataclass(frozen=True)
class WaitingForm:
    """``result`` None: still printing, or merged from records without a result."""

    result: OwnerResult | None
    contents: tuple[ContentResult, ...] = ()
    lines: tuple[UsageLine, ...] | None = None
    saved_at: datetime | None = None
    # Entered while the print still ran, so its grams may be too low.
    before_the_end: bool = False
    seen: SeenThen | None = None
    # Something came up since the owner saved these lines, so only the owner can book them.
    needs_owner: bool = False

    def as_confirmation(self) -> Confirmation:
        return Confirmation(result=self.result, lines=self.lines, contents=self.contents)


_FORMS = TypeAdapter(WaitingForm)


def waiting_form(attempt: Attempt) -> WaitingForm | None:
    if attempt.waiting_result is None:
        return None

    return _FORMS.validate_python(attempt.waiting_result)


def keep_form(attempt: Attempt, form: WaitingForm, because: WaitingBecause | None) -> None:
    stored: dict[str, Any] = _FORMS.dump_python(form, mode="json")
    attempt.waiting_result = stored
    attempt.waiting_because = because


def is_same_form(one: Mapping[str, Any] | None, other: Mapping[str, Any] | None) -> bool:
    """Saved again without a change: only the moment differs."""
    if one is None or other is None:
        return one is other

    return {**one, "saved_at": None} == {**other, "saved_at": None}


def drop_form(attempt: Attempt) -> None:
    attempt.waiting_result = None
    attempt.waiting_because = None


def saved_form(session: Session, attempt: Attempt) -> WaitingForm | None:
    """What the owner saved about this print, counted or not. None: nothing yet."""
    if not is_counted(attempt):
        return waiting_form(attempt)

    return WaitingForm(
        result=None if attempt.owner_result is None else OwnerResult(attempt.owner_result),
        contents=tuple(
            ContentResult(
                row.revision_id,
                row.good,
                row.failed,
                None if row.fit is None else FitResult(row.fit),
            )
            for row in contents_of(session, attempt.id)
        ),
        lines=as_usage(attempt.usage_lines) if attempt.usage_confirmed else None,
        saved_at=attempt.confirmed_at,
    )


def asks_about_unknown_spool(attempt: Attempt, saved: Sequence[UsageLine]) -> bool:
    """Whether its form shows "Unknown spool" for a slot of which nobody knows the content. When it
    does, a save that leaves it out keeps it open.

    The spool of a print logged by hand is what the owner says, so once it has lines without an
    unknown spool the form asks nothing more. ``saved``: the lines that the form opens with.
    """
    names_every_spool = bool(saved) and all(line.spool_id is not None for line in saved)

    return not (is_by_hand(attempt) and names_every_spool)


def as_usage(stored: Sequence[Mapping[str, Any]]) -> tuple[UsageLine, ...]:
    """The confirmed lines, as the print keeps them (``filament_use.stored_line``)."""
    return tuple(
        UsageLine(
            spool_id=None if line["spool_id"] is None else UUID(line["spool_id"]),
            channel=line["channel"],
            grams=None if line["grams"] is None else Decimal(line["grams"]),
            provenance=Provenance(line["provenance"]),
            after_weigh_in_g=None
            if line["after_weigh_in_g"] is None
            else Decimal(line["after_weigh_in_g"]),
            part_after_unknown=line.get("part_after_unknown", False),
        )
        for line in stored
    )


def as_stored(lines: Sequence[UsageLine]) -> list[dict[str, Any]]:
    """The other way round, for whoever reads the stored shape."""
    return [
        {
            "spool_id": None if line.spool_id is None else str(line.spool_id),
            "channel": line.channel,
            "grams": None if line.grams is None else format_decimal(line.grams),
            "provenance": line.provenance,
            "after_weigh_in_g": None
            if line.after_weigh_in_g is None
            else format_decimal(line.after_weigh_in_g),
            "part_after_unknown": line.part_after_unknown,
        }
        for line in lines
    ]


def with_open_lines(
    lines: Sequence[UsageLine], spools: Sequence[tuple[UUID, int | None]]
) -> tuple[UsageLine, ...]:
    """An open line for every spool that has none yet."""
    named = {line.spool_id for line in lines}
    added = [
        UsageLine(spool_id, channel, None, Provenance.MANUAL)
        for spool_id, channel in dict.fromkeys(spools)
        if spool_id not in named
    ]

    return (*lines, *added)
