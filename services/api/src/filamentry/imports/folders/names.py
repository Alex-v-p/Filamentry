"""What the name of a file in a folder says: its stem and its version ("Grouping" in D3)."""

import re
from collections.abc import Collection
from pathlib import PurePosixPath

from filamentry.imports import gcode_names
from filamentry.imports.values import file_stem

_DATE = r"\b(?:\d{4}[ .]\d{1,2}[ .]\d{1,2}|\d{1,2}[ .]\d{1,2}[ .]\d{4}|(?:19|20)\d{6})\b"
_SIZE = r"\b\d+(?:[.,]\d+)?\s?mm\b"
_VERSION = r"\b[vr]\d+(?:\.\d+)*\b"
_COPY = r"\(\d+\)"
_PLATE = r"\bplate ?\d+\b"
_WORDS = r"\b(?:left|right|l|r|gcode|final|draft)\b"
_LEFT_OUT = re.compile("|".join([_DATE, _SIZE, _VERSION, _COPY, _PLATE, _WORDS]))
# "knob-2": a number of its own at the end, short enough to be a version.
_NUMBER_AT_END = re.compile(r"(?<=\S) \d{1,2}$")
_NUMBERED = re.compile(r"(?<![^\W_])[vr](\d{1,4})(?:\.\d+)*(?![^\W_])", re.IGNORECASE)


def base_of(path: str, materials: Collection[str] = ()) -> str:
    """The part of the name that names the design; of OrcaSlicer's own pattern ``{model}``."""
    name = PurePosixPath(path).name
    stem = file_stem(name)
    # ECC2_{nozzle}_{model}_{filament}_{layer height}_{time}: before the file is read its name is
    # all that says how the filament is called.
    parts = stem.split("_")
    guess = {parts[-3]} if len(parts) >= 6 else set()

    return gcode_names.model_in_name(name, materials or guess) or stem


def _spaced(name: str) -> str:
    return " ".join(re.sub(r"[-_]+", " ", name).split())


def stem_of(path: str, materials: Collection[str] = ()) -> str:
    """Files in one folder with the same stem are one model. Lower case, with spaces."""
    whole = _spaced(base_of(path, materials)).casefold()
    rest = " ".join(_LEFT_OUT.sub(" ", whole).split()).strip(" .,")
    rest = _NUMBER_AT_END.sub("", rest).strip(" .,")

    # A name of nothing but a size or a version is all there is.
    return rest or whole


def shown_name(stem: str) -> str:
    """ "grommet" is "Grommet"."""
    return (stem[:1].upper() + stem[1:])[:120]


def version_in(path: str) -> int | None:
    """Only "v" or "r" with a number makes a revision by itself."""
    found = _NUMBERED.search(base_of(path))

    return int(found[1]) if found else None


def without_version(path: str) -> str:
    """To see whether two names differ in nothing but that version."""
    return _spaced(_NUMBERED.sub(" ", base_of(path))).casefold()
