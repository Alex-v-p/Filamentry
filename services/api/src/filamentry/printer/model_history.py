"""The prints of one model, with their filters, counts and cost (D2, "Print history and cost").

The rows are those of ``print_list``. All prints of the model are read at once: there are never so
many of one model that the page needs more than a fixed number of queries.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone
from filamentry.core.errors import NotFoundError
from filamentry.core.quantities import Grams, UtcInstant
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library.contracts import ImportedPrint, PrintOutcome
from filamentry.printer import candidates
from filamentry.printer.contracts import AttemptOrigin, AttemptState, OwnerResult
from filamentry.printer.fact_schemas import CandidateFact, ModelCandidate, PrintRow
from filamentry.printer.models import Attempt, AttemptContentRow
from filamentry.printer.print_list import (
    _HAS_CONTENTS,
    _WITHOUT_MODEL,
    NEWEST_FIRST,
    _as_rows,
    is_shown,
)
from filamentry.printer.results import RESULT_OF_STATE, counts_for_library
from filamentry.spools import service as spools
from filamentry.spools.contracts import AttemptCost

# How many unlinked prints are looked at for "Is this the same model?", the newest first.
_UNLINKED_AT_MOST = 20
# As in ``candidates``: two of the four facts.
_FACTS_NEEDED = 2

_LONG_AGO = datetime.min.replace(tzinfo=UTC)
_GOOD = (OwnerResult.GOOD, OwnerResult.PARTLY_GOOD)


class HistoryResult(StrEnum):
    """The buttons above the list. Partly good counts as good."""

    GOOD = "good"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class HistoryFilter:
    """Groups are combined with "and", the values of one group with "or"."""

    revision_ids: tuple[UUID, ...] = ()
    # "Unknown": nobody knows which revision was printed.
    is_revision_unknown: bool = False
    result: HistoryResult | None = None
    material: str | None = None
    colour_name: str | None = None
    year: int | None = None
    plate_id: UUID | None = None

    @property
    def is_empty(self) -> bool:
        return self == HistoryFilter()


class HistoryFilament(BaseModel):
    material: str | None
    colour_name: str | None


class ModelPrintRow(BaseModel):
    """A print of this model. ``print`` is the row of "All prints"; null for history from before
    the app, which has no page of its own and touched no spool."""

    print: PrintRow | None
    ended_at: UtcInstant | None  # the latest it can have ended
    result: OwnerResult | None
    good: int | None
    copies: int | None
    revision_ids: list[UUID]
    revision_labels: list[str]
    plate_id: UUID | None
    filaments: list[HistoryFilament]
    used_g: Grams | None
    used_is_minimum: bool
    note: str | None
    is_confirmed: bool
    # In the currency of the settings. Null: unknown, which is never 0.
    cost: str | None
    cost_is_minimum: bool


class KnownSum(BaseModel):
    """Only of the prints of which it is known."""

    prints_unknown: int
    # Of how many of the known ones only a part is known.
    prints_at_least: int


class GramsSum(KnownSum):
    known_g: Grams | None


class CostSum(KnownSum):
    known: str | None


class HistoryCounts(BaseModel):
    """Confirmed prints only, of the chosen filter."""

    prints: int
    good: int
    failed: int
    cancelled: int


class HistoryChoices(BaseModel):
    """What the filters offer, whatever is chosen."""

    revision_ids: list[UUID]
    has_unknown_revision: bool
    filaments: list[HistoryFilament]
    years: list[int]
    plate_ids: list[UUID]


class ModelHistory(BaseModel):
    # Running or not confirmed, on top. Only there without a filter, and counted in nothing.
    open: list[ModelPrintRow]
    items: list[ModelPrintRow]
    total: int
    limit: int
    offset: int
    counts: HistoryCounts
    grams: GramsSum
    cost: CostSum
    choices: HistoryChoices


class PossiblePrint(BaseModel):
    print: ModelPrintRow
    candidate: ModelCandidate


class PossiblePrints(BaseModel):
    items: list[PossiblePrint]


@dataclass(frozen=True)
class _Print:
    row: ModelPrintRow
    cost: AttemptCost | None = None

    @property
    def is_counted(self) -> bool:
        return self.row.is_confirmed

    @property
    def placed_at(self) -> datetime | None:
        return self.row.ended_at or (self.row.print.started_at if self.row.print else None)

    @property
    def year(self) -> int | None:
        return None if self.placed_at is None else self.placed_at.astimezone(local_timezone()).year


# --- The history ----------------------------------------------------------------------------------


def model_history(
    session: Session, model_id: UUID, wanted: HistoryFilter, *, limit: int, offset: int
) -> ModelHistory:
    prints = _prints_of(session, model_id)
    confirmed = [one for one in prints if one.is_counted]
    chosen = [one for one in confirmed if _is_wanted(one, wanted)]
    page = chosen[offset : offset + limit]

    return ModelHistory(
        open=[one.row for one in prints if not one.is_counted] if wanted.is_empty else [],
        items=[one.row for one in page],
        total=len(chosen),
        limit=limit,
        offset=offset,
        counts=_counts(chosen),
        grams=_grams(chosen),
        cost=_cost(chosen),
        choices=_choices(confirmed),
    )


def _prints_of(session: Session, model_id: UUID) -> list[_Print]:
    """Of any revision, and those of which only the plate is known.

    Also of parts that were removed: "All prints" lists those under this model as well.
    """
    if model_id not in library.model_names(session, [model_id]):
        raise NotFoundError("This model does not exist.")

    names = library.every_revision_of(session, model_id)
    plate_ids = [one.plate_id for one in imports.plates_for_model(session, model_id)]
    of_revisions = select(AttemptContentRow.attempt_id).where(
        AttemptContentRow.revision_id.in_(names)
    )
    of_plates = select(Attempt.id).where(Attempt.plate_id.in_(plate_ids), ~_HAS_CONTENTS)
    of_model_only = select(Attempt.id).where(
        Attempt.logged_model_id == model_id, Attempt.plate_id.is_(None), ~_HAS_CONTENTS
    )
    rows = session.scalars(
        select(Attempt)
        .where(
            Attempt.id.in_(of_revisions.union_all(of_plates, of_model_only)),
            Attempt.merged_into_id.is_(None),
            Attempt.removed_at.is_(None),
        )
        .order_by(*NEWEST_FIRST)
    ).all()

    from_before = [
        _from_before_the_app(one, names[one.revision_id])
        for one in library.imported_prints_of(session, names.keys())
    ]

    # Prints without a date are the oldest.
    return sorted(
        [*_with_details(session, rows, names), *from_before],
        key=lambda one: one.placed_at or _LONG_AGO,
        reverse=True,
    )


_RESULTS = {
    PrintOutcome.SUCCESS: OwnerResult.GOOD,
    PrintOutcome.FAILED: OwnerResult.FAILED,
    PrintOutcome.CANCELLED: OwnerResult.CANCELLED,
    PrintOutcome.UNKNOWN: OwnerResult.UNKNOWN,
}


def _from_before_the_app(one: ImportedPrint, revision: library.RevisionName) -> _Print:
    """Its cost is unknown: nobody knows which spool it was."""
    is_partly_good = (
        one.outcome in (PrintOutcome.SUCCESS, PrintOutcome.FAILED)
        and bool(one.copies_good)
        and bool(one.copies_failed)
    )
    has_filament = one.material is not None or one.colour_name is not None

    return _Print(
        ModelPrintRow(
            print=None,
            ended_at=one.finished_at,
            result=OwnerResult.PARTLY_GOOD if is_partly_good else _RESULTS[one.outcome],
            good=one.copies_good,
            copies=one.copies,
            revision_ids=[revision.shown_id],
            revision_labels=[revision.label],
            plate_id=None,
            filaments=(
                [HistoryFilament(material=one.material, colour_name=one.colour_name)]
                if has_filament
                else []
            ),
            used_g=one.grams,
            used_is_minimum=False,
            note=one.notes,
            # Nobody can confirm it any more, so it counts as it is told, as in the library.
            is_confirmed=True,
            cost=None,
            cost_is_minimum=False,
        )
    )


def _with_details(
    session: Session, attempts: Sequence[Attempt], names: Mapping[UUID, library.RevisionName]
) -> list[_Print]:
    ids = [one.id for one in attempts]
    costs = spools.attempt_costs(session, ids) if ids else {}
    # The names by the ID of the revision that they are shown as.
    revisions: dict[UUID, dict[UUID, str]] = {}

    for attempt_id, revision_id in session.execute(
        select(AttemptContentRow.attempt_id, AttemptContentRow.revision_id)
        .where(AttemptContentRow.attempt_id.in_(ids))
        .order_by(AttemptContentRow.revision_id)
    ):
        if revision_id in names:
            name = names[revision_id]
            revisions.setdefault(attempt_id, {})[name.shown_id] = name.label

    found = []

    for attempt, row in zip(attempts, _as_rows(session, attempts), strict=True):
        of_print = revisions.get(attempt.id, {})
        cost = costs.get(attempt.id)
        known = cost.known_cost if cost else None
        found.append(
            _Print(
                cost=cost,
                row=ModelPrintRow(
                    print=row,
                    ended_at=row.end.ended_by,
                    result=_result_that_counts(attempt),
                    good=row.good,
                    copies=row.copies,
                    revision_ids=list(of_print),
                    revision_labels=list(of_print.values()),
                    plate_id=row.plate_id,
                    filaments=[
                        HistoryFilament(material=spool.material, colour_name=spool.colour_name)
                        for spool in row.spools
                    ],
                    used_g=row.used_g,
                    used_is_minimum=row.used_is_minimum,
                    note=attempt.notes,
                    is_confirmed=counts_for_library(attempt),
                    cost=None if known is None else str(known),
                    cost_is_minimum=cost is not None and cost.is_minimum,
                ),
            )
        )

    return found


def _result_that_counts(attempt: Attempt) -> OwnerResult | None:
    """Imported history never gets an answer of the owner: what was reported is its result."""
    if attempt.origin == AttemptOrigin.IMPORTED:
        return RESULT_OF_STATE.get(AttemptState(attempt.state))

    return None if attempt.owner_result is None else OwnerResult(attempt.owner_result)


# --- Filters --------------------------------------------------------------------------------------


def _is_wanted(one: _Print, wanted: HistoryFilter) -> bool:
    row = one.row

    if wanted.revision_ids or wanted.is_revision_unknown:
        is_named = not set(row.revision_ids).isdisjoint(wanted.revision_ids)
        is_unknown = wanted.is_revision_unknown and not row.revision_ids

        if not (is_named or is_unknown):
            return False

    if wanted.result is not None and _result_of(row) is not wanted.result:
        return False

    if (wanted.material or wanted.colour_name) and not any(
        _is_same(wanted.material, spool.material)
        and _is_same(wanted.colour_name, spool.colour_name)
        for spool in row.filaments
    ):
        return False

    if wanted.year is not None and one.year != wanted.year:
        return False

    return wanted.plate_id is None or row.plate_id == wanted.plate_id


def _is_same(wanted: str | None, actual: str | None) -> bool:
    return wanted is None or wanted.casefold() == (actual or "").casefold()


def _result_of(row: ModelPrintRow) -> HistoryResult | None:
    if row.result in _GOOD:
        return HistoryResult.GOOD

    if row.result is OwnerResult.FAILED:
        return HistoryResult.FAILED

    return HistoryResult.CANCELLED if row.result is OwnerResult.CANCELLED else None


def _choices(prints: Sequence[_Print]) -> HistoryChoices:
    filaments = {
        ((spool.material or "").casefold(), (spool.colour_name or "").casefold()): spool
        for one in prints
        for spool in one.row.filaments
    }

    return HistoryChoices(
        revision_ids=list(
            dict.fromkeys(revision_id for one in prints for revision_id in one.row.revision_ids)
        ),
        has_unknown_revision=any(not one.row.revision_ids for one in prints),
        filaments=[filaments[key] for key in sorted(filaments)],
        years=sorted({one.year for one in prints if one.year is not None}, reverse=True),
        plate_ids=list(dict.fromkeys(one.row.plate_id for one in prints if one.row.plate_id)),
    )


# --- Counts and totals ----------------------------------------------------------------------------


def _counts(prints: Collection[_Print]) -> HistoryCounts:
    results = [_result_of(one.row) for one in prints]

    return HistoryCounts(
        prints=len(results),
        good=results.count(HistoryResult.GOOD),
        failed=results.count(HistoryResult.FAILED),
        cancelled=results.count(HistoryResult.CANCELLED),
    )


def _grams(prints: Collection[_Print]) -> GramsSum:
    known = [one.row.used_g for one in prints if one.row.used_g is not None]

    return GramsSum(
        known_g=sum(known, Decimal(0)) if known else None,
        prints_unknown=len(prints) - len(known),
        prints_at_least=sum(
            one.row.used_is_minimum for one in prints if one.row.used_g is not None
        ),
    )


def _cost(prints: Collection[_Print]) -> CostSum:
    """STOPGAP(rounded-cost): the cost of a print comes in whole cents, so a total can be some
    cents off. ``spools.attempt_costs`` gets an exact form with wave 6."""
    costs = [one.cost for one in prints]
    known = [cost.known_cost for cost in costs if cost is not None and cost.known_cost is not None]

    return CostSum(
        known=str(sum(known, Decimal(0))) if known else None,
        prints_unknown=len(prints) - len(known),
        prints_at_least=sum(cost.is_minimum for cost in costs if cost is not None),
    )


# --- "Is this the same model?" --------------------------------------------------------------------


def prints_that_may_be(session: Session, model_id: UUID) -> PossiblePrints:
    """Ended prints without a model that this one may be of, by the facts of ``candidates``.

    ASSUMPTION(answer-no): "No" isn't remembered per print and model, because there is no place to
    store it yet. The page offers the question and the owner can link the print or leave it.
    """
    unlinked = session.scalars(
        select(Attempt)
        .where(is_shown(), _WITHOUT_MODEL, Attempt.origin != AttemptOrigin.IMPORTED)
        .order_by(*NEWEST_FIRST)
        .limit(_UNLINKED_AT_MOST)
    ).all()
    shown = _with_details(session, unlinked, {})
    found = []

    for attempt, unlinked_print in zip(unlinked, shown, strict=True):
        # Asked about this model alone, so a better match elsewhere doesn't hide it.
        for one in candidates.candidates_for(session, attempt.id, model_id).items:
            facts = (one.name, one.colours, one.time, one.file)

            if facts.count(CandidateFact.MATCHES) >= _FACTS_NEEDED:
                found.append(PossiblePrint(print=unlinked_print.row, candidate=one))

    return PossiblePrints(items=found)
