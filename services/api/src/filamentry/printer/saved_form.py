"""What the owner said in a result form: as it is confirmed, and as it is kept while it isn't
counted.

A kept form (``Attempt.waiting_result``) booked nothing. It stands in the form as a proposal, and it
says which spools the print holds.
"""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid5

from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from filamentry.core.quantities import format_decimal
from filamentry.core.quick_contracts import ResultPatch
from filamentry.core.signals import Provenance
from filamentry.library.contracts import FitResult
from filamentry.printer import print_entries
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import OwnerResult, WaitingBecause
from filamentry.printer.models import Attempt
from filamentry.printer.results import is_counted
from filamentry.spools import service as spools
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
    patch: bool = False
    result_given: bool = True
    name: str | None = None

    @property
    def is_only_an_addition(self) -> bool:
        """A note, a photo or a duration alone says nothing about how it went."""
        has_answer = self.result is not None or self.lines is not None or bool(self.contents)
        has_addition = any(
            one is not None
            for one in (self.notes, self.photo, self.elapsed_s, self.times, self.name)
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


def stored_lines(attempt: Attempt) -> list[dict[str, Any]]:
    if attempt.usage_confirmed:
        return attempt.usage_lines

    lines: list[dict[str, Any]] = (attempt.waiting_result or {}).get("lines") or []
    return lines


@contextmanager
def submitted(attempt: Attempt, form: Confirmation) -> Iterator[Confirmation]:
    """Book once, then keep the editable breakdown beside the matching returned total."""
    previous = stored_lines(attempt)
    yield form

    if not any(row.get("entries") for row in previous):
        return

    rows = stored_lines(attempt)
    annotated = print_entries.retain(previous, rows)
    if attempt.usage_confirmed:
        attempt.usage_lines = annotated
    elif attempt.waiting_result and rows:
        attempt.waiting_result = {**attempt.waiting_result, "lines": annotated}


def waiting_form(attempt: Attempt, *, editable: bool = False) -> WaitingForm | None:
    if attempt.waiting_result is None:
        return None

    form = _FORMS.validate_python(attempt.waiting_result)
    if editable and form.lines and any(row.get("entries") for row in stored_lines(attempt)):
        return replace(form, lines=as_usage(attempt.waiting_result["lines"], editable=True))

    if form.lines and attempt.id:
        return replace(
            form,
            lines=tuple(
                line if line.line_id else replace(line, line_id=uuid5(attempt.id, f"waiting/{i}"))
                for i, line in enumerate(form.lines)
            ),
        )
    return form


def keep_form(attempt: Attempt, form: WaitingForm, because: WaitingBecause | None) -> None:
    attempt.waiting_result = _FORMS.dump_python(form, mode="json")
    attempt.waiting_because = because


def is_same_form(one: Mapping[str, Any] | None, other: Mapping[str, Any] | None) -> bool:
    """Saved again without a change: only the moment differs."""
    if one is None or other is None:
        return one is other

    return {**one, "saved_at": None} == {**other, "saved_at": None}


def drop_form(attempt: Attempt) -> None:
    attempt.waiting_result = None
    attempt.waiting_because = None


def saved_form(session: Session, attempt: Attempt, *, editable: bool = False) -> WaitingForm | None:
    """What the owner saved about this print, counted or not. None: nothing yet."""
    if not is_counted(attempt):
        return waiting_form(attempt, editable=editable)

    lines = as_usage(attempt.usage_lines, editable=editable) if attempt.usage_confirmed else None
    if (
        lines
        and any(
            not line.line_id or (line.after_weigh_in_g is not None and not line.weigh_in_id)
            for line in lines
        )
        and not any(row.get("entries") for row in attempt.usage_lines)
    ):
        # Before the quick form, only the ledger knew the identity. Resolve against the
        # original allocation, while we still know the original spool.
        booked = list(spools.usage_lines(session, attempt.id, ResultPatch()))
        identified = []
        claimed = {line.line_id for line in lines if line.line_id}
        for line in lines:
            for i, row in enumerate(booked):
                if (
                    line.line_id == row.line_id
                    if line.line_id
                    else row.line_id not in claimed
                    and (row.spool_id, row.channel) == (line.spool_id, line.channel)
                ):
                    line = replace(
                        line,
                        line_id=row.line_id,
                        weigh_in_id=row.weigh_in_id,
                        counted_at_log=row.counted_at_log,
                    )
                    booked.pop(i)
                    break
            identified.append(line)
        lines = tuple(identified)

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
        lines=lines,
        saved_at=attempt.confirmed_at,
    )


def line_identity(identity: UUID | None) -> dict[str, Any]:
    """Earlier entries can lack an allocation identity."""
    if identity is not None:
        return {"line_id": identity}
    return {}


def as_usage(
    stored: Sequence[Mapping[str, Any]], *, editable: bool = False
) -> tuple[UsageLine, ...]:
    """The confirmed lines, as the print keeps them (``filament_use.stored_line``)."""
    result: list[UsageLine] = []
    for line in print_entries.editable(stored) if editable else stored:
        identity = UUID(line["line_id"]) if line.get("line_id") else None
        values: dict[str, Any] = {
            "spool_id": None if line["spool_id"] is None else UUID(line["spool_id"]),
            "channel": line["channel"],
            "grams": None if line["grams"] is None else Decimal(line["grams"]),
            "provenance": Provenance(line["provenance"]),
            "after_weigh_in_g": None
            if line["after_weigh_in_g"] is None
            else Decimal(line["after_weigh_in_g"]),
            "part_after_unknown": line.get("part_after_unknown", False),
            "weigh_in_id": UUID(line["weigh_in_id"]) if line.get("weigh_in_id") else None,
            "counted_at_log": line.get("counted_at_log", False),
        }
        if editable:
            result.append(print_entries.entered({**values, "line_id": identity}))
        else:
            result.append(UsageLine(**values, **line_identity(identity)))

    return tuple(result)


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
            **({"weigh_in_id": str(line.weigh_in_id)} if line.weigh_in_id else {}),
            **({"counted_at_log": True} if line.counted_at_log else {}),
            **({"line_id": str(identity)} if (identity := getattr(line, "line_id", None)) else {}),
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
