"""Adding, describing, finding and retiring spools, and the module's settings."""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import asdict, fields
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor, LinkedItem, Wording
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.quantities import format_decimal
from filamentry.core.text import visible_text
from filamentry.spools import history, history_text, slots, tares, weighing
from filamentry.spools.administration import (
    NewSpool,
    SpoolDescription,
    SpoolDetails,
    SpoolFilter,
    SpoolPreferences,
)
from filamentry.spools.contracts import DemoSpool, SlotKind, SpoolStock
from filamentry.spools.history_format import out_of_slot
from filamentry.spools.inputs import exact_grams, grams_change
from filamentry.spools.models import CodeCounter, SlotInterval, Spool, SpoolSettings, Tare
from filamentry.spools.stock import (
    SpoolBook,
    current_tares,
    load_book,
    load_books,
    lock_spool,
    mark_stock_changed,
    to_stock,
)

# ASSUMPTION(low-stock-threshold): the handover names no number, so the owner starts at 100 g.
DEFAULT_LOW_STOCK_G = Decimal(100)
_SETTINGS_ID = 1

_DESCRIPTION_FIELDS = tuple(field.name for field in fields(SpoolDescription))

# A plan was matched on these, so changing one makes an earlier preview outdated.
_FIELDS_A_PLAN_USES = {"material", "colour_name", "colour_hex", "brand", "finish", "family"}

# What the history says beside the old and the new value.
_UNITS = {"price": "€", "bought_net_g": "g"}

_COLOUR_HEX = re.compile(r"#[0-9a-f]{6}")
_HIGHEST_PRICE = Decimal(10) ** 8


# --- Reading ------------------------------------------------------------------------------------


def list_stock(session: Session, spool_ids: Sequence[UUID] | None = None) -> list[SpoolStock]:
    """Current balances of the spools in use (not retired), or of the given spools.

    Ordered by code. Given IDs that do not exist are left out.
    """
    if spool_ids is None:
        spool_ids = session.scalars(select(Spool.id).where(Spool.retired_at.is_(None))).all()

    return [to_stock(book) for book in load_books(session, spool_ids).values()]


def low_stock(session: Session) -> list[SpoolStock]:
    """Spools in use with a known amount at or below the owner's limit."""
    limit_g = get_preferences(session).low_stock_g

    if limit_g is None:
        return []

    return [
        stock for stock in list_stock(session) if stock.net_g is not None and stock.net_g <= limit_g
    ]


def get_spool(session: Session, spool_id: UUID) -> SpoolDetails:
    return _details(load_book(session, spool_id), current_tares(session, [spool_id]))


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
        expected_leftover_g=book.balance.expected_leftover_g,
        over_reserved_g=book.balance.over_reserved_g,
        weighed_holds_g=book.balance.weighed_holds_g,
        retired_at=spool.retired_at,
        created_at=spool.created_at,
        version=spool.version,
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
    description = _cleaned(new.description)

    if new.reading is not None and new.reading.tare_g is not None and new.tare_g is not None:
        raise InvalidInputError("Give the empty weight once: with the reading or on its own.")

    if demo is None:
        code = _next_code(session, description)
    else:
        code = _fixed_code(session, description, demo.code)

    spool = Spool(**asdict(description), code=code, stock_revision=1, simulated=demo is not None)
    _save_with_unique_label(session, spool)

    reading = None

    if new.tare_g is not None:
        tares.add_tare(session, spool.id, new.tare_g, reason=None)
    if new.reading is not None:
        reading = weighing.save_reading(session, spool, new.reading)

    net_g = load_book(session, spool.id).balance.net_g
    words = history_text.spool_added(actor, spool, reading)
    activity.record(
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
        ),
    )

    return spool.id


def update_spool(
    session: Session,
    actor: Actor,
    spool_id: UUID,
    description: SpoolDescription,
    *,
    version_read: int,
) -> None:
    """Replaces the description. The code stays, because it is printed on the spool's label."""
    spool = lock_spool(session, spool_id)
    spool.check_version(version_read)
    before = asdict(_description(spool))
    after = asdict(_cleaned(description))
    changed = {name for name in _DESCRIPTION_FIELDS if before[name] != after[name]}

    if not changed:
        return

    for name in changed:
        setattr(spool, name, after[name])
    _save_with_unique_label(session, spool)

    if changed & _FIELDS_A_PLAN_USES:
        mark_stock_changed(session, [spool.id])

    in_order = [name for name in _DESCRIPTION_FIELDS if name in changed]
    words = history_text.spool_described(
        actor,
        spool,
        {name: before[name] for name in in_order},
        {name: after[name] for name in in_order},
    )
    values = [history.described(spool.id, name) for name in in_order]
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="spool.updated",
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
            ends_undo=history.changed(*values),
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

    if texts["label"] is None or texts["material"] is None:
        raise InvalidInputError("A spool needs a label and a material.")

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
    """The first letter of the colour, else of the material: Black is B, Écru is E."""
    for source in (description.colour_name, description.material):
        plain = unicodedata.normalize("NFKD", source or "").upper()

        for character in plain:
            if "A" <= character <= "Z":
                return character

    return "X"


def _save_with_unique_label(session: Session, spool: Spool) -> None:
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


# --- Retiring -----------------------------------------------------------------------------------


def retire_spool(session: Session, actor: Actor, spool_id: UUID) -> None:
    """Takes a spool out of use, and out of its slot. Its history and code stay."""
    slots.lock_slots(session)
    spool = lock_spool(session, spool_id)

    if spool.retired_at is not None:
        return

    if load_book(session, spool_id).holds:
        raise ConflictError(
            f"{spool.label} still has filament reserved. Move those prints to another spool or"
            " confirm their usage first.",
            code="open_reservations",
        )

    now = utc_now()
    left_slots = slots.unload_spool(session, spool_id, now)
    spool.retired_at = now
    mark_stock_changed(session, [spool_id])
    out_of = [out_of_slot(SlotKind(slot.slot_kind), slot.channel) for slot in left_slots]
    net_g = load_book(session, spool_id).balance.net_g
    words = history_text.spool_used_up(actor, spool, net_g, out_of[-1] if out_of else None)

    _record_retirement(
        session,
        actor,
        spool,
        "spool.retired",
        sentence=words.sentence,
        detail=words.detail,
        items=words.items,
        left_slots=left_slots,
    )


def restore_spool(
    session: Session, actor: Actor, spool_id: UUID, new_label: str | None = None
) -> None:
    """Brings a used up spool back, not in a slot. ``new_label`` for when its name is taken."""
    spool = lock_spool(session, spool_id)

    if spool.retired_at is None:
        return

    spool.retired_at = None
    _save_with_unique_label(session, spool)
    mark_stock_changed(session, [spool_id])
    net_g = load_book(session, spool_id).balance.net_g
    words = history_text.spool_in_use_again(actor, spool, net_g)

    _record_retirement(
        session,
        actor,
        spool,
        "spool.restored",
        sentence=words.sentence,
        detail=words.detail,
        items=words.items,
    )


def _record_retirement(
    session: Session,
    actor: Actor,
    spool: Spool,
    action: str,
    *,
    sentence: Wording,
    detail: Wording | None,
    items: tuple[LinkedItem, ...],
    left_slots: Sequence[SlotInterval] = (),
) -> None:
    retired = spool.retired_at is not None
    in_use = history.in_use(spool.id)
    emptied = [
        history.slot_content(slot.printer_id, SlotKind(slot.slot_kind), slot.channel)
        for slot in left_slots
    ]
    left_places = [*emptied, history.place(spool.id)] if left_slots else []

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="spool",
            target_id=spool.id,
            target_label=spool.label,
            sentence=sentence,
            detail=detail,
            items=items,
            changes={"retired": change(not retired, retired)},
            # Not the slot: when that holds another spool by then, the undo leaves it alone.
            undo=history.while_unchanged(in_use),
            ends_undo=history.changed(in_use, *left_places),
        ),
    )


# --- Settings -----------------------------------------------------------------------------------


def get_preferences(session: Session) -> SpoolPreferences:
    row = session.get(SpoolSettings, _SETTINGS_ID, populate_existing=True)

    if row is None:
        return SpoolPreferences(low_stock_g=DEFAULT_LOW_STOCK_G, version=1)

    return SpoolPreferences(low_stock_g=row.low_stock_g, version=row.version)


def update_preferences(session: Session, actor: Actor, wanted: SpoolPreferences) -> None:
    """``wanted.version`` is the version that was read. ``actor`` is not recorded."""
    if wanted.low_stock_g is not None and exact_grams(wanted.low_stock_g, "low-stock limit") < 0:
        raise InvalidInputError("The low-stock limit cannot be less than 0 g.")

    # Creates the defaults first, so a simultaneous first change also meets the version check.
    now = utc_now()
    session.execute(
        insert(SpoolSettings)
        .values(
            id=_SETTINGS_ID,
            low_stock_g=DEFAULT_LOW_STOCK_G,
            version=1,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing()
    )
    row = session.scalars(
        select(SpoolSettings).with_for_update().execution_options(populate_existing=True)
    ).one()
    row.check_version(wanted.version)

    if row.low_stock_g == wanted.low_stock_g:
        return

    # No entry in the history: no screen has this setting (D9).
    row.low_stock_g = wanted.low_stock_g
    session.flush()
