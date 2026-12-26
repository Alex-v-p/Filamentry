"""Combines what the layout, the slice results and the G-code say about each plate."""

from dataclasses import dataclass, field
from decimal import Decimal

from filamentry.imports.parsing.config3mf import (
    LayoutPlate,
    ProjectSettings,
    SliceEntry,
)
from filamentry.imports.parsing.gcode import GcodeSummary
from filamentry.imports.parsing.objects import Objects
from filamentry.imports.parsing.types import ParsedChannel, ParsedPlate

_GRAMS_TOLERANCE = Decimal("0.1")
_GRAMS_TOLERANCE_SHARE = Decimal("0.005")
_SECONDS_TOLERANCE = 60


@dataclass
class PlateSources:
    """Everything found for one plate id; any of it may be missing."""

    plate_id: str
    layout: LayoutPlate | None = None
    entry: SliceEntry | None = None
    gcode: GcodeSummary | None = None
    # Object keys on the plate, one per copy.
    object_keys: list[str] = field(default_factory=list)


def _grams_differ(one: Decimal, other: Decimal) -> bool:
    return abs(one - other) > max(_GRAMS_TOLERANCE, one * _GRAMS_TOLERANCE_SHARE)


def _channel_sum(channels: list[ParsedChannel]) -> Decimal | None:
    """None unless every channel says how much it used."""
    grams = [channel.grams for channel in channels if channel.grams is not None]

    if not channels or len(grams) != len(channels):
        return None

    return sum(grams, Decimal(0)) or None


def _without_impossible_zeros(channels: list[ParsedChannel]) -> list[ParsedChannel]:
    """A slice uses something: if every filament says 0 g, the file does not say which."""
    if any(channel.grams != 0 for channel in channels):
        return channels

    return [channel.model_copy(update={"grams": None}) for channel in channels]


def _slot_value(values: tuple[str | None, ...], slot: int) -> str | None:
    return values[slot] if 0 <= slot < len(values) else None


def _with_settings(channel: ParsedChannel, settings: ProjectSettings) -> ParsedChannel:
    """Fills what the slice result leaves out from the job's filament slots."""
    slot = channel.channel - 1
    changes: dict[str, str] = {}

    material = _slot_value(settings.materials, slot)
    colour = _slot_value(settings.colours, slot)

    if channel.material is None and material:
        changes["material"] = material

    if channel.colour_hex is None and colour:
        changes["colour_hex"] = colour

    return channel.model_copy(update=changes)


def build_plate(sources: PlateSources, settings: ProjectSettings, objects: Objects) -> ParsedPlate:
    """A plate's total and its channels describe the same material: compared, never added."""
    entry = sources.entry
    gcode = sources.gcode or GcodeSummary()
    conflicts: list[str] = []

    channels = list(entry.channels if entry and entry.channels else gcode.channels)
    channels = [_with_settings(channel, settings) for channel in channels]
    channels = _without_impossible_zeros(channels)
    total = entry.total_grams if entry else None
    duration = entry.duration_s if entry else None
    summed = _channel_sum(channels)

    if total is None:
        total = gcode.total_grams
    elif gcode.total_grams is not None and _grams_differ(total, gcode.total_grams):
        conflicts.append(
            f"The slice results say {total} g but the G-code says {gcode.total_grams} g."
        )

    if total is not None and summed is not None and _grams_differ(total, summed):
        conflicts.append(f"The plate total is {total} g but its filaments add up to {summed} g.")

    if duration is None:
        duration = gcode.duration_s
    elif gcode.duration_s is not None and abs(duration - gcode.duration_s) > _SECONDS_TOLERANCE:
        conflicts.append(
            f"The slice results say {duration} s but the G-code says {gcode.duration_s} s."
        )

    if total is None:
        total = summed

    # A stated total without one of its filaments is not the plate's total.
    unknown = [str(channel.channel) for channel in channels if channel.grams is None]

    if unknown:
        total = None
        conflicts.append(
            f"No grams for filament {', '.join(unknown)}, so the plate total is unknown."
        )

    plate_objects, names = objects.on_plate(sources.object_keys)

    return ParsedPlate(
        slicer_plate_id=sources.plate_id,
        name=sources.layout.name if sources.layout else None,
        object_names=names,
        objects=plate_objects,
        has_slice=entry is not None or sources.gcode is not None,
        channels=tuple(channels),
        total_grams=total,
        duration_s=duration,
        has_printable_payload=gcode.has_commands,
        payload_sha256=gcode.sha256,
        conflicts=tuple(conflicts),
    )
