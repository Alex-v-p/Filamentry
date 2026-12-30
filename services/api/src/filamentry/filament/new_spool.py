"""What the form for a new spool starts with (D4, "Add a spool")."""

import re
import unicodedata
from decimal import Decimal
from itertools import count, product
from string import ascii_uppercase

from sqlalchemy.orm import Session

from filamentry.filament.reading import MOST_SPOOLS
from filamentry.filament.schemas_actions import FilamentLeft
from filamentry.filament.schemas_spool import NewSpoolStart, SimilarEmptyWeight
from filamentry.spools import service as spools
from filamentry.spools.administration import SpoolDetails, SpoolFilter

_LONGEST_NAME = 60


def new_spool_start(
    session: Session, *, colour: str | None, material: str | None, brand: str | None
) -> NewSpoolStart:
    found, _ = spools.find_spools(
        session, SpoolFilter(include_retired=True), limit=MOST_SPOOLS, offset=0
    )

    return NewSpoolStart(
        name=_free_name(found, colour),
        expected_code=_expected_code(found, colour),
        empty_weight=_similar_empty_weight(found, material, brand),
    )


def filament_left(gross_g: Decimal, tare_g: Decimal) -> FilamentLeft:
    """The weight on the scale less the empty spool."""
    net_g = spools.less_empty_spool(gross_g, tare_g)

    return FilamentLeft(net_g=net_g if net_g >= 0 else None)


def _free_name(found: list[SpoolDetails], colour: str | None) -> str | None:
    """The colour with the next free letter: "Black E", after Z comes AA. None: no colour yet."""
    called = " ".join((colour or "").split())

    if not called:
        return None

    taken = {one.stock.label.casefold() for one in found if one.retired_at is None}

    return next(
        name
        for length in count(1)
        for letters in product(ascii_uppercase, repeat=length)
        if (name := _with_letters(called, "".join(letters))).casefold() not in taken
    )


def _with_letters(called: str, letters: str) -> str:
    return f"{called[: _LONGEST_NAME - len(letters) - 1]} {letters}"


def _expected_code(found: list[SpoolDetails], colour: str | None) -> str:
    """ASSUMPTION(expected-code): ``spools`` keeps the counter to itself, so this follows the codes
    there are. After deleting the newest spool of a letter the real one is higher."""
    first = unicodedata.normalize("NFKD", (colour or "").strip()).upper()[:1]
    letter = first if first and first in ascii_uppercase else "U"
    numbers = [
        int(match.group(1))
        for one in found
        if (match := re.fullmatch(rf"{letter}-(\d+)", one.stock.code or ""))
    ]

    return f"{letter}-{max(numbers, default=0) + 1:02d}"


def _similar_empty_weight(
    found: list[SpoolDetails], material: str | None, brand: str | None
) -> SimilarEmptyWeight | None:
    """Of the last added spool with the same material and brand, else the same material."""
    if not material:
        return None

    weighed = [
        one
        for one in sorted(found, key=lambda one: one.created_at, reverse=True)
        if one.saved_tare_g is not None
        and (one.stock.material or "").casefold() == material.strip().casefold()
    ]
    wanted = (brand or "").strip().casefold()
    same_brand = [one for one in weighed if wanted and (one.stock.brand or "").casefold() == wanted]
    similar = next(iter([*same_brand, *weighed]), None)

    if similar is None or similar.saved_tare_g is None:
        return None

    return SimilarEmptyWeight(tare_g=similar.saved_tare_g, label=similar.stock.label)
