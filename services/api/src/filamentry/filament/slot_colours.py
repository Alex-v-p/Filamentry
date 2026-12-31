"""Whether the printer reports another colour in a slot than the spool there has (D4, H11.10).

Colours are compared by name, never by code: a white spool of #F7F7F4 is the #FFFFFF that the
printer reports.
"""

import re

from filamentry.core.colours import SWATCHES, colour_name
from filamentry.spools.contracts import SpoolStock

_CODE = re.compile(r"#?[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?")
_SWATCH_NAMES = {name.casefold(): name for name in SWATCHES}


def reported_name(colour: str | None) -> str | None:
    """Of what the printer says: a name, or a code like most of them do."""
    if colour is None:
        return None

    is_code = _CODE.fullmatch(colour.strip()) is not None
    name = colour_name(None, colour) if is_code else colour_name(colour, None)

    return None if name is None else _SWATCH_NAMES.get(name.casefold(), name)


def spool_colour(stock: SpoolStock) -> str | None:
    """The swatch of the spool; one with a name of the owner's own has the swatch of its code."""
    swatch = _SWATCH_NAMES.get((stock.colour_name or "").strip().casefold())

    return swatch or colour_name(None, stock.colour_hex) or colour_name(stock.colour_name, None)


def is_another_colour(stock: SpoolStock, reported: str | None) -> bool:
    """False while either one is unknown."""
    colour = spool_colour(stock)

    return reported is not None and colour is not None and reported.casefold() != colour.casefold()
