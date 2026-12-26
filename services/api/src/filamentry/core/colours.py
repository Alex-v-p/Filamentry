"""One name for every filament colour, so that colours are compared by name and never by code."""

import re
from functools import lru_cache

# The 12 swatches of the design (board P6.10); the web app offers the same ones.
SWATCHES = {
    "Black": "#2A2D2B",
    "White": "#F7F7F4",
    "Grey": "#8C918E",
    "Red": "#C2362C",
    "Orange": "#E0682A",
    "Yellow": "#E3B92F",
    "Green": "#3E7D4E",
    "Sage": "#93AD8C",
    "Blue": "#34699F",
    "Purple": "#6C4E91",
    "Brown": "#76523A",
    "Natural": "#E7DFC9",
}

_HEX = re.compile(r"#?([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?")
# The white point of daylight (D65), which sRGB colours are defined for.
_WHITE = (0.95047, 1.0, 1.08883)

type _Lab = tuple[float, float, float]


def colour_name(name: str | None, hex_code: str | None) -> str | None:
    """The name as given, else the name of the nearest swatch. None when both are unknown.

    ``hex_code`` is ``#1a2b3c``, also without the ``#`` or with an opacity behind it, as slicers
    write it.
    """
    if name and name.strip():
        return " ".join(name.split())

    match = _HEX.fullmatch((hex_code or "").strip())

    return nearest_swatch(match.group(1).lower()) if match else None


@lru_cache(maxsize=1024)
def nearest_swatch(digits: str) -> str:
    """The swatch at the smallest distance in CIELAB, where distance is what the eye sees."""
    colour = _lab(digits)

    return min(SWATCHES, key=lambda name: _distance(colour, _lab(SWATCHES[name][1:])))


def _distance(first: _Lab, second: _Lab) -> float:
    return sum((one - other) ** 2 for one, other in zip(first, second, strict=True))


def _lab(digits: str) -> _Lab:
    red, green, blue = (_linear(int(digits[start : start + 2], 16)) for start in (0, 2, 4))
    # From light per colour of the screen to CIE XYZ, relative to white.
    x = _curve((0.4124564 * red + 0.3575761 * green + 0.1804375 * blue) / _WHITE[0])
    y = _curve((0.2126729 * red + 0.7151522 * green + 0.0721750 * blue) / _WHITE[1])
    z = _curve((0.0193339 * red + 0.1191920 * green + 0.9503041 * blue) / _WHITE[2])

    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def _linear(value: int) -> float:
    """The amount of light that a value of 0 to 255 stands for in sRGB."""
    share = value / 255

    return share / 12.92 if share <= 0.04045 else ((share + 0.055) / 1.055) ** 2.4


def _curve(share: float) -> float:
    """How bright an amount of light looks. Near black it is a straight line."""
    return share ** (1 / 3) if share > (6 / 29) ** 3 else share / (3 * (6 / 29) ** 2) + 4 / 29
