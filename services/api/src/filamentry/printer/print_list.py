"""All prints: searching, filtering, counting and ordering them (D6, "One print and all prints").

One page is a fixed number of queries, however many prints there are.
"""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Numeric, and_, case, cast, false, func, null, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone
from filamentry.core.text import visible_text
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library.contracts import FitResult, RevisionRef
from filamentry.library.schemas_browse import ModelSummary, PreviewState
from filamentry.printer import same_print
from filamentry.printer.completion import to_confirm
from filamentry.printer.contracts import AttemptOrigin, AttemptState, OwnerResult
from filamentry.printer.fact_schemas import PrintOrder, PrintRow, PrintsPage, PrintTotals
from filamentry.printer.form_facts import end_view
from filamentry.printer.form_lines import spool_ref
from filamentry.printer.models import Attempt, AttemptContentRow
from filamentry.printer.result_contracts import SpoolRef
from filamentry.printer.results import is_by_hand
from filamentry.printer.saved_form import as_usage
from filamentry.spools import service as spools
from filamentry.spools.contracts import AttemptCost


@dataclass(frozen=True)
class PrintFilter:
    """Groups are combined with "and", the values of one group with "or"."""

    text: str | None = None
    results: tuple[OwnerResult, ...] = ()
    first_day: date | None = None
    last_day: date | None = None
    needs_you: bool = False
    without_model: bool = False
    by_hand: bool = False


# --- The rules, for the database ------------------------------------------------------------------

# A print logged without an end only has the moment of logging, which isn't its end.
_ENDED_AT = case(
    (and_(Attempt.origin == AttemptOrigin.MANUAL, Attempt.ended_after.is_(None)), null()),
    else_=Attempt.ended_by,
)

# The later moment of an end that nobody saw; without an end the start, and without both the moment
# of logging, on the clock of the recording for a demo print.
_PLACE = func.coalesce(
    _ENDED_AT,
    Attempt.started_at,
    case((Attempt.simulated, Attempt.logged_on_recording_at)),
    Attempt.created_at,
)

NEWEST_FIRST = (_PLACE.desc(), Attempt.id.desc())

_LENGTH_S = func.coalesce(
    Attempt.elapsed_s, func.extract("epoch", Attempt.ended_after - Attempt.started_at)
)

_HAS_CONTENTS = (
    select(AttemptContentRow.attempt_id).where(AttemptContentRow.attempt_id == Attempt.id).exists()
)
_WITHOUT_MODEL = and_(Attempt.plate_id.is_(None), Attempt.logged_model_id.is_(None), ~_HAS_CONTENTS)
_BY_HAND = Attempt.origin == AttemptOrigin.MANUAL

# Partly good counts as good.
_ALSO = {OwnerResult.GOOD: (OwnerResult.GOOD, OwnerResult.PARTLY_GOOD)}


def is_shown() -> ColumnElement[bool]:
    """A running print has its own page and isn't in any list of prints."""
    return and_(
        Attempt.merged_into_id.is_(None),
        Attempt.removed_at.is_(None),
        Attempt.state != AttemptState.RUNNING,
    )


def _needs_you() -> ColumnElement[bool]:
    waiting = to_confirm(include_missing_results=True).whereclause

    return false() if waiting is None else waiting


def _used_g() -> ColumnElement[Decimal | None]:
    line = func.jsonb_array_elements(Attempt.usage_lines, type_=JSONB).column_valued("line")
    grams = cast(line["grams"].astext, Numeric)
    after_weighing = func.nullif(cast(line["after_weigh_in_g"].astext, Numeric), 0)
    # In every line the first of the two that is known; a print without lines has no sum.
    booked = select(func.sum(func.coalesce(grams, after_weighing))).correlate(Attempt)

    return func.coalesce(Attempt.history_grams, booked.scalar_subquery())


def _order_of(order: PrintOrder) -> Sequence[ColumnElement[Any]]:
    """Unknown comes last."""
    if order is PrintOrder.OLDEST:
        return (_PLACE.asc(), Attempt.id.asc())

    if order is PrintOrder.LONGEST:
        return (_LENGTH_S.desc().nulls_last(), *NEWEST_FIRST)

    if order is PrintOrder.MOST_FILAMENT:
        return (_used_g().desc().nulls_last(), *NEWEST_FIRST)

    return NEWEST_FIRST


# --- The page -------------------------------------------------------------------------------------


def prints_page(
    session: Session, wanted: PrintFilter, order: PrintOrder, *, limit: int, offset: int
) -> PrintsPage:
    conditions = [is_shown(), *_conditions(session, wanted)]
    total = session.scalar(select(func.count(Attempt.id)).where(*conditions)) or 0
    rows = session.scalars(
        select(Attempt).where(*conditions).order_by(*_order_of(order)).limit(limit).offset(offset)
    ).all()

    return PrintsPage(
        items=_as_rows(session, rows),
        total=total,
        limit=limit,
        offset=offset,
        totals=_totals(session),
    )


def _conditions(session: Session, wanted: PrintFilter) -> list[ColumnElement[bool]]:
    found: list[ColumnElement[bool]] = []
    text = visible_text(wanted.text)

    if text is not None:
        found.append(_matches(session, text))

    if wanted.results:
        results = {also for one in wanted.results for also in _ALSO.get(one, (one,))}
        found.append(Attempt.owner_result.in_(results))

    if wanted.first_day is not None:
        found.append(_midnight(wanted.first_day) <= _PLACE)

    if wanted.last_day is not None and wanted.last_day < date.max:
        found.append(_midnight(wanted.last_day + timedelta(days=1)) > _PLACE)

    if wanted.needs_you:
        found.append(_needs_you())

    if wanted.without_model:
        found.append(_WITHOUT_MODEL)

    if wanted.by_hand:
        found.append(_BY_HAND)

    return found


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, local_timezone())


def _totals(session: Session) -> PrintTotals:
    """Of everything, whatever is chosen."""

    def count(condition: ColumnElement[bool]) -> ColumnElement[int]:
        return func.count(Attempt.id).filter(is_shown(), condition)

    results = [one for one in OwnerResult if one is not OwnerResult.PARTLY_GOOD]
    needs_you, without_model, by_hand, to_confirm_now, *per_result = session.execute(
        select(
            count(_needs_you()),
            count(_WITHOUT_MODEL),
            count(_BY_HAND),
            # Also a logged print that is still printing, which this list leaves out.
            func.count(Attempt.id).filter(_needs_you()),
            *(count(Attempt.owner_result.in_(_ALSO.get(one, (one,)))) for one in results),
        )
    ).one()

    return PrintTotals(
        results=dict(zip(results, per_result, strict=True)),
        needs_you=needs_you,
        without_model=without_model,
        by_hand=by_hand,
        to_confirm=to_confirm_now,
    )


# --- Searching ------------------------------------------------------------------------------------


def _matches(session: Session, text: str) -> ColumnElement[bool]:
    """In the name of the print, its model or parts, and its note."""
    of_parts = select(AttemptContentRow.attempt_id).where(
        AttemptContentRow.revision_id.in_(_revisions_named(session, text))
    )

    return or_(
        Attempt.label.icontains(text, autoescape=True),
        Attempt.notes.icontains(text, autoescape=True),
        Attempt.id.in_(of_parts),
        Attempt.plate_id.in_(_plates_named(session, text)),
    )


def _revisions_named(session: Session, text: str) -> list[UUID]:
    """By the names they have now; the names of that time count for a model that is gone."""
    printed = session.execute(
        select(
            AttemptContentRow.revision_id,
            AttemptContentRow.model_name,
            AttemptContentRow.part_name,
        ).distinct()
    ).all()
    refs = library.revision_refs(session, list({row.revision_id for row in printed}))
    found = set()

    for row in printed:
        named = refs.get(row.revision_id) or row

        if _is_in(text, named.model_name, named.part_name):
            found.add(row.revision_id)

    return sorted(found)


def _plates_named(session: Session, text: str) -> list[UUID]:
    """Plates of which nobody knows the parts: those prints only have a model."""
    plate_ids = session.scalars(
        select(Attempt.plate_id)
        .where(Attempt.plate_id.is_not(None), ~_HAS_CONTENTS, is_shown())
        .distinct()
    ).all()
    names = model_names_of(session, [one for one in plate_ids if one is not None])

    return sorted(plate_id for plate_id, (_, name) in names.items() if _is_in(text, name))


def _is_in(text: str, *names: str | None) -> bool:
    return any(name is not None and text.casefold() in name.casefold() for name in names)


def model_names_of(session: Session, plate_ids: Sequence[UUID]) -> dict[UUID, tuple[UUID, str]]:
    """The model of each plate. One that is gone is left out."""
    if not plate_ids:
        return {}

    models = imports.models_of_plates(session, plate_ids)
    names = {
        one.id: one.name for one in library.model_summaries(session, sorted(set(models.values())))
    }

    return {
        plate_id: (model_id, names[model_id])
        for plate_id, model_id in models.items()
        if model_id in names
    }


# --- Rows -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Around:
    """What belongs to the prints of one page, read once for all of them."""

    contents: Mapping[UUID, Sequence[AttemptContentRow]]
    revisions: Mapping[UUID, RevisionRef]
    models_of_plates: Mapping[UUID, tuple[UUID, str]]
    spools: Mapping[UUID, SpoolRef]
    costs: Mapping[UUID, AttemptCost]
    models: Mapping[UUID, str]
    pictures: Mapping[UUID, UUID | None]
    waiting: Collection[UUID]


def _around(session: Session, rows: Sequence[Attempt]) -> _Around:
    ids = [row.id for row in rows]
    contents = defaultdict(list)

    for content in session.scalars(
        select(AttemptContentRow)
        .where(AttemptContentRow.attempt_id.in_(ids))
        .order_by(AttemptContentRow.revision_id)
    ):
        contents[content.attempt_id].append(content)

    revision_ids = {one.revision_id for found in contents.values() for one in found}
    plate_ids = {
        row.plate_id for row in rows if row.plate_id is not None and row.id not in contents
    }
    spool_ids = {
        line.spool_id
        for row in rows
        for line in as_usage(row.usage_lines)
        if line.spool_id is not None
    }

    revisions = library.revision_refs(session, sorted(revision_ids))
    models_of_plates = model_names_of(session, sorted(plate_ids))
    model_ids = {ref.model_id for ref in revisions.values()}
    model_ids |= {model_id for model_id, _ in models_of_plates.values()}

    model_ids |= {row.logged_model_id for row in rows if row.logged_model_id is not None}
    models = library.model_summaries(session, sorted(model_ids))

    return _Around(
        contents=contents,
        revisions=revisions,
        models_of_plates=models_of_plates,
        costs=spools.attempt_costs(
            session, [row.id for row in rows if row.usage_confirmed], exact=True
        ),
        models={model.id: model.name for model in models},
        pictures={model.id: picture_of_model(model) for model in models},
        spools={
            stock.spool_id: spool_ref(stock)
            for stock in (spools.list_stock(session, sorted(spool_ids)) if spool_ids else ())
        },
        waiting=set(
            session.scalars(
                to_confirm(include_missing_results=True)
                .with_only_columns(Attempt.id)
                .where(Attempt.id.in_(ids))
            )
        ),
    )


def _as_rows(session: Session, rows: Sequence[Attempt]) -> list[PrintRow]:
    around = _around(session, rows)

    return [_as_row(session, row, around) for row in rows]


def _as_row(session: Session, attempt: Attempt, around: _Around) -> PrintRow:
    contents = around.contents.get(attempt.id, ())
    named = [around.revisions.get(one.revision_id) or one for one in contents]
    model_id, model_name = _model_of(attempt, contents, around)
    length_s, is_minimum = length_of(attempt)
    used_g, used_is_minimum = used_by(attempt)
    good = [one.good for one in contents if one.good is not None]
    spool_ids = [line.spool_id for line in as_usage(attempt.usage_lines) if line.spool_id]
    cost = around.costs.get(attempt.id)

    return PrintRow(
        attempt_id=attempt.id,
        name=attempt.label,
        model_id=model_id,
        model_name=model_name,
        plate_id=attempt.plate_id,
        part_names=list(dict.fromkeys(one.part_name for one in named if one.part_name)),
        end=end_view(attempt),
        started_at=attempt.started_at,
        duration_s=length_s,
        duration_is_minimum=is_minimum,
        reported=AttemptState(attempt.state),
        result=None if attempt.owner_result is None else OwnerResult(attempt.owner_result),
        good=sum(good) if good and len(good) == len(contents) else None,
        copies=sum(one.copies for one in contents) if contents else None,
        does_not_fit=any(one.fit in (FitResult.POOR_FIT, FitResult.FAILED) for one in contents),
        needs_you=attempt.id in around.waiting,
        # Only asked for the few that carry the mark, so a page stays a few queries.
        is_possibly_the_same=attempt.possible_duplicate
        and bool(same_print.open_questions(session, attempt)),
        used_g=used_g,
        used_is_minimum=used_is_minimum,
        cost=None if cost is None else cost.known_cost,
        cost_is_minimum=cost is not None and cost.is_minimum,
        picture_file_id=None if model_id is None else around.pictures.get(model_id),
        spools=[around.spools[one] for one in dict.fromkeys(spool_ids) if one in around.spools],
        is_demo=attempt.simulated,
        is_by_hand=is_by_hand(attempt),
        is_imported=attempt.origin == AttemptOrigin.IMPORTED,
    )


def _model_of(
    attempt: Attempt, contents: Sequence[AttemptContentRow], around: _Around
) -> tuple[UUID | None, str | None]:
    for one in contents:
        ref = around.revisions.get(one.revision_id)

        if ref is not None:
            return ref.model_id, ref.model_name

    # The model is gone: its name of that time is all there is.
    if contents:
        return None, contents[0].model_name

    if attempt.plate_id is None:
        model_id = attempt.logged_model_id
        if model_id is not None and model_id in around.models:
            return model_id, around.models[model_id]
        return None, None

    return around.models_of_plates.get(attempt.plate_id, (None, None))


def picture_of_model(model: ModelSummary) -> UUID | None:
    """For ``/files/{id}/thumbnail``. None while there is no picture to show."""
    return model.preview_file_id if model.preview_state is PreviewState.READY else None


def length_of(attempt: Attempt) -> tuple[int | None, bool]:
    """How long it took, and whether that is "at least": the start or the end wasn't seen."""
    if attempt.elapsed_s is not None:
        return attempt.elapsed_s, False

    if attempt.started_at is None or attempt.ended_after is None:
        return None, False

    return int((attempt.ended_after - attempt.started_at).total_seconds()), True


def used_by(attempt: Attempt) -> tuple[Decimal | None, bool]:
    """The grams that are booked, and whether that is "at least". Nothing known is None."""
    if attempt.history_grams is not None:
        return attempt.history_grams, False

    lines = as_usage(attempt.usage_lines)
    known = [
        grams
        for line in lines
        if (grams := line.grams if line.grams is not None else line.after_weigh_in_g or None)
        is not None
    ]

    if not known:
        return None, False

    has_unknown = any(line.grams is None for line in lines) or not attempt.settlement_complete

    return sum(known, Decimal(0)), has_unknown
