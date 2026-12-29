"""The compared print settings as plain values: the project's, replaced by those of the plate and
of an object on it."""

import re
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal, InvalidOperation

from filamentry.imports.parsing.archive import Archive
from filamentry.imports.parsing.orca_names import (
    FILAMENT_SETTINGS,
    HEIGHT_PROFILES,
    HEIGHT_RANGES,
    LISTED_NAMES,
    SETTINGS,
    SlicerSetting,
    ValueKind,
)
from filamentry.imports.parsing.safe_xml import XmlBudget, stream_xml
from filamentry.imports.parsing.values import clean_text

NONE = "none"
HEIGHT_RANGES_KEY = "height_ranges"

_MAX_VALUE_LENGTH = 64
_MAX_SLOTS = 64
_MAX_PROFILE_BYTES = 8 * 1024 * 1024
_MAX_RANGES = 1000
_OBJECT_PROFILE = re.compile(r"object_id=(\d{1,6})\|(.*)")
_ON = {"1", "true"}
_OFF = {"0", "false"}

type RawSettings = Mapping[str, object]


def _number(text: str) -> str | None:
    """A number in one way of writing. A share of something else keeps its "%"."""
    share = "%" if text.endswith("%") else ""

    try:
        number = Decimal(text.removesuffix("%").strip())
    except InvalidOperation:
        return None

    if not number.is_finite() or number.copy_abs() > 1_000_000:
        return None

    if number.is_zero():
        return "0"

    # Formatting a tiny exponent as a plain decimal could otherwise make a huge string.
    if number.adjusted() < -_MAX_VALUE_LENGTH:
        return None

    plain = f"{number.normalize():f}"
    return plain + share


def _one_value(setting: SlicerSetting, value: object) -> str | None:
    text = clean_text(value, _MAX_VALUE_LENGTH)

    if text is None:
        return None

    match setting.kind:
        case ValueKind.NUMBER:
            return _number(text)
        case ValueKind.SHARE:
            return _number(text.removesuffix("%"))
        case ValueKind.SWITCH:
            folded = text.casefold()

            return "on" if folded in _ON else "off" if folded in _OFF else None
        case ValueKind.TEXT:
            return text.casefold()


def _value(setting: SlicerSetting, raw: RawSettings) -> str | None:
    """A setting can be written once per nozzle. Equal ones are one value."""
    for name in setting.names:
        if name not in raw:
            continue

        written = raw[name]
        values = written[:_MAX_SLOTS] if isinstance(written, list) else [written]
        known = [_one_value(setting, value) for value in values]

        if known and None not in known:
            return ", ".join(dict.fromkeys(value for value in known if value is not None))

    return None


def named_settings(raw: RawSettings) -> dict[str, str]:
    """The compared settings that ``raw`` names, by the keys of ``figures/rows.py``."""
    return {key: value for key, setting in SETTINGS.items() if (value := _value(setting, raw))}


def project_defaults(raw: RawSettings) -> dict[str, str]:
    """As above. A project that names print settings, and no raft, has none."""
    named = named_settings(raw)

    return {"raft_layers": "0", **named} if len(named) > 2 else named


def filament_settings(raw: RawSettings, slots: int) -> list[dict[str, str]]:
    """Per filament slot what belongs to the filament."""
    per_slot: list[dict[str, str]] = [{} for _ in range(min(slots, _MAX_SLOTS))]

    for key, setting in FILAMENT_SETTINGS.items():
        written = next((raw[name] for name in setting.names if name in raw), None)
        values = written if isinstance(written, list) else []

        for slot, value in zip(per_slot, values, strict=False):
            if known := _one_value(setting, value):
                slot[key] = known

    return per_slot


def is_listed(name: str) -> bool:
    return name in LISTED_NAMES


def overrides(raw: RawSettings, of_plate: Mapping[str, str]) -> dict[str, str]:
    """What is really different on one object than on its plate."""
    return {key: value for key, value in named_settings(raw).items() if of_plate.get(key) != value}


# --- Layer heights of one object ------------------------------------------------------------------


def read_height_profiles(archive: Archive) -> dict[int, str] | None:
    """The profile per object, by its place in the file (from 1), as text to compare."""
    if HEIGHT_PROFILES not in archive:
        return {}

    data = archive.read(HEIGHT_PROFILES, _MAX_PROFILE_BYTES)

    if data is None:
        return None

    profiles = {}

    for line in data.decode("utf-8-sig", "replace").splitlines():
        line = line.strip()
        if not line:
            continue

        match = _OBJECT_PROFILE.fullmatch(line)
        if match is None:
            return None

        values = []
        for value in match.group(2).removesuffix(";").split(";"):
            number = _number(value.strip())
            if number is None:
                return None
            values.append(number)

        profiles[int(match.group(1))] = ";".join(values)

    return profiles


def read_height_ranges(archive: Archive, budget: XmlBudget) -> dict[int, str]:
    """The height ranges per object, by its place in the file (from 1), as text to compare."""
    if HEIGHT_RANGES not in archive:
        return {}

    found: dict[int, list[str]] = {}
    reader = _RangesReader(found)

    with archive.open(HEIGHT_RANGES) as source:
        stream_xml(source, budget, reader.start, reader.end, reader.text)

    return {number: " ".join(sorted(ranges)) for number, ranges in found.items() if ranges}


class _RangesReader:
    def __init__(self, found: dict[int, list[str]]) -> None:
        self.found = found
        self.object: int | None = None
        self.range = ""
        self.option: str | None = None
        self.value = ""
        self.options: list[str] = []

    def start(self, tag: str, attributes: dict[str, str]) -> None:
        if tag == "object":
            number = attributes.get("id", "")
            self.object = int(number) if number.isdecimal() and len(number) < 7 else None
        elif tag == "range":
            limits = [_number(attributes.get(name, "")) or "?" for name in ("min_z", "max_z")]
            self.range = "-".join(limits)
            self.options = []
        elif tag == "option":
            self.option = attributes.get("opt_key")
            self.value = ""

    def text(self, data: str) -> None:
        if self.option is not None and len(self.value) < _MAX_VALUE_LENGTH:
            self.value += data

    def end(self, tag: str) -> None:
        if tag == "option" and self.option is not None:
            if is_listed(self.option):
                value = _number(self.value.strip()) or self.value.strip().casefold()
                self.options.append(f"{self.option}={value}")

            self.option = None
        elif tag == "range" and self.object is not None and self.options:
            ranges = self.found.setdefault(self.object, [])

            if len(ranges) < _MAX_RANGES:
                ranges.append(f"{self.range}:{','.join(sorted(self.options))}")


def as_lists(values: Mapping[str, str], split: Callable[[str], Sequence[str]]) -> RawSettings:
    """The notes of a .gcode, in which a value per filament or nozzle is one text."""
    return {
        name: list(split(value)) if is_listed(name) else value for name, value in values.items()
    }
