"""Adding, describing and finding spools."""

import re
import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import asdict, fields, replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import NO_UNDO, ActivityEvent, Actor
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.ids import new_id
from filamentry.core.quantities import format_decimal
from filamentry.core.text import visible_text
from filamentry.spools import history, history_text, tares, weighing
from filamentry.spools.administration import (
    NewReading,
    NewSpool,
    SpoolDescription,
    SpoolDetails,
    SpoolFilter,
)
from filamentry.spools.books import SpoolBook, load_book, load_books
from filamentry.spools.contracts import DemoSpool, SpoolStock
from filamentry.spools.free_filament_types import FreeFilament
from filamentry.spools.inputs import exact_grams, grams_change
from filamentry.spools.models import CodeCounter, Spool, Tare
from filamentry.spools.preferences import get_preferences
from filamentry.spools.stock import (
    current_tares,
    lock_spool,
    mark_stock_changed,
    refuse_retired,
    to_stock,
)

_DESCRIPTION_FIELDS = tuple(field.name for field in fields(SpoolDescription))

# A plan was matched on these, so changing one makes an earlier preview outdated.
_FIELDS_A_PLAN_USES = {"material", "colour_name", "colour_hex", "brand", "finish", "family"}

# What the history says beside the old and the new value.
_UNITS = {"price": "€", "bought_net_g": "g", "tare_g": "g"}

_COLOUR_HEX = re.compile(r"#[0-9a-f]{6}")
_HIGHEST_PRICE = Decimal(10) ** 8


# --- Reading ------------------------------------------------------------------------------------


def list_stock(
    session: Session,
    spool_ids: Sequence[UUID] | None = None,
    *,
    demo_now: datetime | None = None,
) -> list[SpoolStock]:
    """Current balances of the spools in use (not retired), or of the given spools.

    Ordered by code. Given IDs that do not exist are left out. ``demo_now`` is the clock of the
    recorded demo; without it, sample spools never have an old reading.
    """
    if spool_ids is None:
        spool_ids = session.scalars(select(Spool.id).where(Spool.retired_at.is_(None))).all()

    books = load_books(session, spool_ids, demo_now=demo_now)

    return [to_stock(book) for book in books.values()]


def low_stock(session: Session) -> list[SpoolStock]:
    """Spools in use with a known amount at or below the owner's limit."""
    limit_g = get_preferences(session).low_stock_g

    if limit_g is None:
        return []

    return [
        stock for stock in list_stock(session) if stock.net_g is not None and stock.net_g <= limit_g
    ]


def get_spool(
    session: Session, spool_id: UUID, *, demo_now: datetime | None = None
) -> SpoolDetails:
    book = load_book(session, spool_id, demo_now=demo_now)

    return _details(book, current_tares(session, [spool_id]))


def spool_amounts(
    session: Session, spool_ids: Collection[UUID], *, demo_now: datetime | None = None
) -> dict[UUID, tuple[SpoolDetails, FreeFilament]]:
    """Details and free amounts from the same books, for a known set of spools."""
    if not spool_ids:
        return {}

    books = load_books(session, spool_ids, demo_now=demo_now)
    tares_by_spool = current_tares(session, spool_ids)

    return {
        spool_id: (_details(book, tares_by_spool), book.free) for spool_id, book in books.items()
    }


def find_spools(
    session: Session, spool_filter: SpoolFilter, *, limit: int, offset: int
) -> tuple[list[SpoolDetails], int]:
    """One page of spools, ordered by code, and how many there are in total."""
    query = select(Spool.id)

    if not spool_filter.include_retired:
        query = query.where(Spool.retired_at.is_(None))
    if spool_filter.material:
        query = query.where(func.lower(Spool.material) == spool_filter.material.strip().lower())
    if spool_filter.low_stock_only:
        query = query.where(Spool.id.in_([stock.spool_id for stock in low_stock(session)]))
    if spool_filter.text and (text := spool_filter.text.strip()):
        searched = (Spool.code, Spool.label, Spool.material, Spool.colour_name, Spool.brand)
        query = query.where(or_(*(column.icontains(text, autoescape=True) for column in searched)))

    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = session.scalars(query.order_by(Spool.code).limit(limit).offset(offset)).all()
    saved_tares = current_tares(session, page)

    return [_details(book, saved_tares) for book in load_books(session, page).values()], total


def _details(book: SpoolBook, saved_tares: dict[UUID, Tare]) -> SpoolDetails:
    spool = book.spool
    reading = book.reading
    saved_tare = saved_tares.get(spool.id)

    return SpoolDetails(
        stock=to_stock(book),
        description=_description(spool),
        gross_g=None if reading is None else reading.gross_g,
        tare_g=None if reading is None or reading.tare is None else reading.tare.tare_g,
        saved_tare_g=None if saved_tare is None else saved_tare.tare_g,
        expected_leftover_g=book.free.expected_left_g,
        over_reserved_g=book.free.short_g,
        weighed_holds_g=book.free.listed_g - book.free.reserved_g,
        retired_at=spool.retired_at,
        created_at=spool.created_at,
        version=spool.version,
        tare_is_guess=saved_tare is not None and saved_tare.is_guess,
        tare_copied_from=None if saved_tare is None else saved_tare.copied_from_label,
        label_printed_at=spool.label_printed_at,
    )


def _description(spool: Spool) -> SpoolDescription:
    values: dict[str, Any] = {name: getattr(spool, name) for name in _DESCRIPTION_FIELDS}

    return SpoolDescription(**values)


# --- Adding and describing ----------------------------------------------------------------------


def add_spool(
    session: Session, actor: Actor, new: NewSpool, *, demo: DemoSpool | None = None
) -> UUID:
    """Adds one physical spool with a new short code. Without a reading its amount is unknown.

    ``demo`` is only for loading the sample data; no route gives it.
    """
    return add_spool_with_event(session, actor, new, demo=demo)[0]


def add_spool_with_event(
    session: Session, actor: Actor, new: NewSpool, *, demo: DemoSpool | None = None
) -> tuple[UUID, UUID]:
    """The committed spool ID and the activity entry that can take it back."""
    description = _cleaned(new.description)

    if new.reading is not None and new.reading.tare_g is not None and new.tare_g is not None:
        raise InvalidInputError("Give the empty weight once: with the reading or on its own.")

    if demo is None:
        code = _next_code(session, description)
    else:
        code = _fixed_code(session, description, demo.code)

    if description.label is None:
        # A typed name can already be the next code. The counter lock serializes quick adds.
        while session.scalar(
            select(Spool.id).where(
                Spool.retired_at.is_(None), func.lower(Spool.label) == code.lower()
            )
        ):
            code = _next_code(session, description)
        description = replace(description, label=code)

    spool = Spool(
        id=(demo.spool_id if demo else None) or new_id(),
        **asdict(description),
        code=code,
        stock_revision=1,
        simulated=demo is not None,
    )
    save_with_unique_label(session, spool)

    reading = None

    if new.tare_g is not None:
        tares.add_tare(session, spool.id, new.tare_g, reason=None, copied_from=new.tare_copied_from)
    if new.reading is not None:
        reading = weighing.save_reading(
            session, spool, new.reading, tare_copied_from=new.tare_copied_from
        )

    net_g = load_book(session, spool.id).free.net_g
    words = history_text.spool_added(actor, spool, reading)
    event_id = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="spool.added",
            target_type="spool",
            target_id=spool.id,
            target_label=spool.label,
            sentence=words.sentence,
            detail=words.detail,
            items=words.items,
            changes={"net_g": grams_change(None, net_g)},
            occurred_at=demo.added_at if demo else None,
            sample=demo is not None,
            undo=NO_UNDO
            if demo
            else history.while_unchanged(
                history.exists(spool.id),
                history.in_use(spool.id),
                history.place(spool.id),
                history.anchor(spool.id),
                history.empty_weight(spool.id),
                *(history.described(spool.id, field) for field in _DESCRIPTION_FIELDS),
            ),
        ),
    )

    return spool.id, event_id


def update_spool(
    session: Session,
    actor: Actor,
    spool_id: UUID,
    description: SpoolDescription,
    *,
    version_read: int,
    reading: NewReading | None = None,
) -> UUID | None:
    """Replaces the description. The code stays, because it is printed on the spool's label."""
    spool = lock_spool(session, spool_id)
    spool.check_version(version_read)
    before = asdict(_description(spool))
    after = asdict(_cleaned(description))
    after["label"] = after["label"] or spool.code
    changed = {name for name in _DESCRIPTION_FIELDS if before[name] != after[name]}

    if reading and reading.gross_g is None and reading.rough_net_g is None:
        if reading.tare_g is not None:
            refuse_retired(spool)
            saved_tare = current_tares(session, [spool.id]).get(spool.id)
            before["tare_g"] = saved_tare.tare_g if saved_tare else None
            after["tare_g"] = reading.tare_g
            if before["tare_g"] != reading.tare_g or (saved_tare and saved_tare.is_guess):
                changed.add("tare_g")
        reading = None

    if not changed:
        if reading is None:
            return None
        return weighing.record_reading(session, actor, spool_id, reading).event_id

    restated = None
    if "tare_g" in changed:
        restated = tares.restate_readings(
            session, load_book(session, spool.id), after["tare_g"], reason=None
        )

    for name in changed - {"tare_g"}:
        setattr(spool, name, after[name])
    save_with_unique_label(session, spool)

    if changed & _FIELDS_A_PLAN_USES:
        mark_stock_changed(session, [spool.id])

    in_order = [name for name in (*_DESCRIPTION_FIELDS, "tare_g") if name in changed]
    words = history_text.spool_described(
        actor,
        spool,
        {name: before[name] for name in in_order},
        {name: after[name] for name in in_order},
    )
    values = [history.described(spool.id, name) for name in in_order if name != "tare_g"]
    facts: dict[str, Any] = {}
    ends = history.changed(*values)
    if restated is not None:
        facts = {"tare_id": str(restated.tare_id), "tares_before": restated.tares_before}
        values.extend((history.empty_weight(spool.id), history.anchor(spool.id)))
        ends |= restated.ends_undo
        mark_stock_changed(session, [spool.id])
    elif reading is not None:
        refuse_retired(spool)
        before_tare = current_tares(session, [spool.id]).get(spool.id)
        saved, result = weighing.save_with_warning(session, load_book(session, spool.id), reading)
        facts = weighing.reading_facts(session, saved, before_tare)
        facts["weight_only"] = True
        values.append(history.correction_of(saved.id))
        if result.is_latest:
            ends[history.anchor(spool.id)] = history.NEWER_AMOUNT
        if "tare_id" in facts:
            values.append(history.empty_weight(spool.id))
            ends |= history.changed(history.empty_weight(spool.id))

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="spool.updated",
            facts=facts,
            target_type="spool",
            target_id=spool.id,
            target_label=spool.label,
            sentence=words.sentence,
            detail=words.detail,
            items=words.items,
            changes={
                name: change(_loggable(before[name]), _loggable(after[name]), _UNITS.get(name))
                for name in in_order
            },
            undo=history.while_unchanged(*values),
            ends_undo=ends,
        ),
    )


def _loggable(value: Any) -> Any:
    return format_decimal(value) if isinstance(value, Decimal) else value


def _cleaned(description: SpoolDescription) -> SpoolDescription:
    """Trimmed, with blank optional fields as unknown."""
    texts: dict[str, Any] = {
        name: visible_text(value) if isinstance(value, str) else value
        for name, value in asdict(description).items()
    }

    if texts["colour_hex"] is not None:
        texts["colour_hex"] = texts["colour_hex"].lower()

        if not _COLOUR_HEX.fullmatch(texts["colour_hex"]):
            raise InvalidInputError("Write the colour value as # and six digits, like #1a2b3c.")

    cleaned = SpoolDescription(**texts)
    _check_purchase(cleaned)

    return cleaned


def _check_purchase(description: SpoolDescription) -> None:
    price = description.price
    bought_net_g = description.bought_net_g

    if price is not None:
        in_range = price.is_finite() and 0 <= price < _HIGHEST_PRICE

        if not in_range or price != price.quantize(Decimal("0.01")):
            raise InvalidInputError("The price must be 0 or more, with at most 2 decimals.")

    if bought_net_g is not None and exact_grams(bought_net_g, "bought amount") <= 0:
        raise InvalidInputError("The bought amount must be more than 0 g.")


def _next_code(session: Session, description: SpoolDescription) -> str:
    """The next number for the letter. A simultaneous request waits here and gets the one after."""
    letter = _code_letter(description)
    number = session.execute(
        insert(CodeCounter)
        .values(letter=letter, last_number=1)
        .on_conflict_do_update(
            index_elements=[CodeCounter.letter],
            set_={"last_number": CodeCounter.last_number + 1},
        )
        .returning(CodeCounter.last_number)
    ).scalar_one()

    return f"{letter}-{number:02d}"


def _fixed_code(session: Session, description: SpoolDescription, code: str) -> str:
    """The code of a sample spool, or the next free one when a spool of the owner has it."""
    letter, _, number = code.partition("-")
    # The counter goes past it, so the owner's next spool never gets this code. Setting it first
    # also makes a simultaneous request for the same letter wait.
    session.execute(
        insert(CodeCounter)
        .values(letter=letter, last_number=int(number))
        .on_conflict_do_update(
            index_elements=[CodeCounter.letter],
            set_={"last_number": func.greatest(CodeCounter.last_number, int(number))},
        )
    )
    is_taken = session.scalar(select(Spool.id).where(Spool.code == code)) is not None

    return _next_code(session, description) if is_taken else code


def _code_letter(description: SpoolDescription) -> str:
    """The first letter of the colour's name: Black is B, Écru is E.

    U when the colour is unknown or its name starts with something else.
    """
    first = unicodedata.normalize("NFKD", (description.colour_name or "").strip()).upper()[:1]

    return first if "A" <= first <= "Z" else "U"


def save_with_unique_label(session: Session, spool: Spool) -> None:
    label = spool.label

    try:
        with session.begin_nested():
            session.add(spool)
            session.flush()
    except IntegrityError as error:
        if "uq_spools_spools_label_in_use" not in str(error.orig):
            raise

        raise ConflictError(
            f"Another spool in use is already called {label}.", code="label_in_use"
        ) from error
