"""Small shared rules: how estimates are stored, compared and summed."""

import re
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from pathlib import PurePosixPath
from typing import Any

from filamentry.core.quantities import format_decimal
from filamentry.core.text import visible_text
from filamentry.imports.contracts import ChannelRequirement, ConflictValue, EstimateConflict
from filamentry.imports.models import Estimate
from filamentry.imports.parsing.types import ParsedPlate

# Slicers round each channel on its own, so a total may differ slightly from their sum.
GRAM_TOLERANCE = Decimal("0.1")

_MODEL_SUFFIXES = (".gcode.3mf", ".3mf", ".stl", ".gcode")


def channel_to_json(channel: ChannelRequirement) -> dict[str, Any]:
    return {
        "channel": channel.channel,
        "material": channel.material,
        "colour_name": channel.colour_name,
        "colour_hex": channel.colour_hex,
        "grams": None if channel.grams is None else format_decimal(channel.grams),
    }


def conflicts_from_json(data: Sequence[dict[str, Any]]) -> tuple[EstimateConflict, ...]:
    return tuple(
        EstimateConflict(
            kind=one["kind"],
            values=tuple(
                ConflictValue(Decimal(value["amount"]), value["origin"]) for value in one["values"]
            ),
        )
        for one in data
    )


def open_conflicts(row: Estimate) -> dict[str, bool]:
    """For the figures rule: about which of the two the file still disagrees with itself."""
    kinds = {data["kind"] for data in row.conflicts}

    return {
        "has_conflict": "plate_total" in kinds,
        "has_time_conflict": "duration" in kinds,
    }


def shown_figures(
    row: Estimate, *, with_left_out: bool = False
) -> tuple[tuple[ChannelRequirement, ...], Decimal | None, int | None]:
    """Channels, total and seconds. What two places in the file disagree about is unknown.

    A colour that the owner left out of the figures isn't a missing amount, so it is only given
    ``with_left_out``.
    """
    kinds = {data["kind"] for data in row.conflicts}
    counted = tuple(channel_from_json(one) for one in row.channels if not one.get("not_used"))
    channels = tuple(channel_from_json(one) for one in row.channels) if with_left_out else counted
    total = total_of(row.total_grams, counted)

    # These amounts leave out what the colour changes take, so they are never added up.
    if row.colour_change_waste is not None:
        total = None

    if "plate_total" in kinds:
        channels = tuple(replace(one, grams=None) for one in channels)
        total = None

    return channels, total, None if "duration" in kinds else row.duration_s


def channel_from_json(data: dict[str, Any]) -> ChannelRequirement:
    grams = data.get("grams")

    return ChannelRequirement(
        channel=data["channel"],
        material=data.get("material"),
        colour_name=data.get("colour_name"),
        colour_hex=data.get("colour_hex"),
        grams=None if grams is None else Decimal(grams),
    )


def total_of(total: Decimal | None, channels: Sequence[ChannelRequirement]) -> Decimal | None:
    """The stated total, or the channel sum when all are known. Neither counts when it is 0."""
    if total:
        return total

    known = [channel.grams for channel in channels if channel.grams is not None]

    if not channels or len(known) != len(channels):
        return None

    # A plate cannot use nothing: a total or a sum of 0 g is unknown, not a figure.
    return sum(known, Decimal(0)) or None


def total_in_file(plate: ParsedPlate) -> Decimal | None:
    """What the file says that the plate takes. Amounts that leave out the colour-change waste are
    never added up."""
    if plate.colour_change_waste is not None or plate.conflicts:
        return None

    channels = [
        ChannelRequirement(one.channel, one.material, None, one.colour_hex, one.grams)
        for one in plate.channels
    ]

    return total_of(plate.total_grams, channels)


def total_conflict(total: Decimal | None, channels: Sequence[ChannelRequirement]) -> str | None:
    """A message when the plate total and its channels disagree. Neither is changed."""
    channel_sum = total_of(None, channels)

    if total is None or channel_sum is None or abs(total - channel_sum) <= GRAM_TOLERANCE:
        return None

    return (
        f"The plate total is {format_decimal(total)} g but the materials add up to "
        f"{format_decimal(channel_sum)} g."
    )


def has_figures(plate: ParsedPlate) -> bool:
    return (
        plate.total_grams is not None
        or plate.duration_s is not None
        or any(channel.grams is not None for channel in plate.channels)
    )


def file_stem(file_name: str) -> str:
    """The name without folders and the model or slice extension, unless that leaves nothing."""
    name = PurePosixPath(file_name).name

    for suffix in _MODEL_SUFFIXES:
        if name.lower().endswith(suffix):
            stem = name[: -len(suffix)]

            return stem if visible_text(stem) else name

    return PurePosixPath(name).stem or name


def normalised_name(value: str) -> str:
    """For comparing names: lower case words without punctuation or a file extension."""
    return " ".join(re.findall(r"[a-z0-9]+", file_stem(value).lower()))


def object_stem(object_name: str) -> str:
    """The part an object is a copy of: "rail_2", "rail (3)" and "rail.stl" are all "rail"."""
    name = re.sub(r"\.(stl|3mf|obj|step|stp)$", "", object_name.strip(), flags=re.IGNORECASE)
    name = re.sub(r"(?i)([ _-]+copy)?([ _-]*(\(\d+\)|#\d+)|[_-]\d+)$", "", name)

    return name.strip(" _-") or object_name.strip()


def plate_key(slicer_plate_id: str) -> str:
    """Plate numbers for matching: "01" and "1" are the same plate of one project."""
    return slicer_plate_id.lstrip("0") or "0"
