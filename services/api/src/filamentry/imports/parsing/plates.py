"""Combines what the layout, the slice results and the G-code say about each plate."""

from dataclasses import dataclass, field
from decimal import Decimal

from filamentry.imports.parsing.config3mf import (
    LayoutPlate,
    ProjectSettings,
    SliceEntry,
)
from filamentry.imports.parsing.gcode import GcodeSummary, used_filaments
from filamentry.imports.parsing.objects import Objects
from filamentry.imports.parsing.plate_settings import (
    HEIGHT_RANGES_KEY,
    filament_settings,
    named_settings,
    project_defaults,
)
from filamentry.imports.parsing.types import (
    ConflictingValue,
    ConflictKind,
    ConflictOrigin,
    ParsedChannel,
    ParsedConflict,
    ParsedFilament,
    ParsedPlate,
    ParseProblem,
)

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
    # The numbers of the items on the plate, one per copy.
    items: list[int] = field(default_factory=list)
    # The filament slots of those items, as far as the project says it.
    used_slots: set[int] = field(default_factory=set)
    # As text to compare; None when the file can't say it.
    height_ranges: str | None = None


def grams_differ(one: Decimal, other: Decimal) -> bool:
    """The one tolerance for two totals: 0.1 g or 0.5 %, whichever is larger."""
    return abs(one - other) > max(_GRAMS_TOLERANCE, max(one, other) * _GRAMS_TOLERANCE_SHARE)


def _conflict(kind: ConflictKind, *values: tuple[Decimal | int, ConflictOrigin]) -> ParsedConflict:
    return ParsedConflict(
        kind=kind,
        values=tuple(
            ConflictingValue(amount=Decimal(amount), origin=origin) for amount, origin in values
        ),
    )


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

    channels = _plate_channels(entry, gcode, settings)
    slice_slots = (
        {channel.channel for channel in entry.channels if channel.grams} if entry else set()
    )
    has_gcode_amounts = any(
        channel.grams is not None and channel.grams > 0 and channel.channel not in slice_slots
        for channel in gcode.channels
    )
    figures = _figures(entry, gcode, channels, has_gcode_amounts=has_gcode_amounts)

    plate_settings = _plate_settings(sources.layout, settings, sources.height_ranges)
    plate_objects, names = objects.on_plate(sources.items, plate_settings)
    filaments = _filaments(sources, settings, channels, bool(plate_objects))
    from_gcode_only = entry is None and sources.gcode is not None
    without_waste = from_gcode_only or (has_gcode_amounts and figures.total_grams is None)

    return ParsedPlate(
        slicer_plate_id=sources.plate_id,
        name=sources.layout.name if sources.layout else None,
        contents_incomplete=bool(sources.layout and sources.layout.incomplete),
        object_names=() if sources.layout and sources.layout.incomplete else names,
        objects=() if sources.layout and sources.layout.incomplete else plate_objects,
        has_slice=entry is not None or sources.gcode is not None,
        channels=tuple(channels),
        total_grams=figures.total_grams,
        duration_s=figures.duration_s,
        has_printable_payload=gcode.has_commands,
        payload_sha256=gcode.sha256,
        conflicts=tuple(figures.conflicts),
        colour_change_waste=(
            "probably_missing" if without_waste and used_filaments(channels) >= 2 else None
        ),
        settings=plate_settings,
        filaments=filaments,
        sliced_settings={
            key: value for key, value in gcode.settings.items() if plate_settings.get(key) != value
        },
        sliced_filaments=_sliced_filaments(channels, gcode, filaments),
        sliced_at=gcode.sliced_at,
    )


def estimate_problems(plate: ParsedPlate, *, label: str) -> list[ParseProblem]:
    """Explain missing figures for plates that were actually sliced or estimated."""
    problems = []
    if plate.duration_s is None:
        problems.append(
            ParseProblem(
                code="slicer_time_unknown",
                message=f"The file does not give a usable print time for {label}.",
            )
        )

    missing = [channel.channel for channel in plate.channels if channel.grams is None]
    if missing:
        slots = ", ".join(map(str, missing))
        filament = "filament" if len(missing) == 1 else "filaments"
        problems.append(
            ParseProblem(
                code="slicer_grams_unknown",
                message=f"The file does not give usable grams for {filament} {slots} on {label}.",
            )
        )
    elif not plate.channels and plate.total_grams is None:
        problems.append(
            ParseProblem(
                code="slicer_grams_unknown",
                message=f"The file does not give a usable amount in grams for {label}.",
            )
        )

    return problems


def _plate_channels(
    entry: SliceEntry | None, gcode: GcodeSummary, settings: ProjectSettings
) -> list[ParsedChannel]:
    """Use slice amounts first and keep any additional slots reported by the G-code."""
    channels = {channel.channel: channel for channel in entry.channels} if entry else {}

    for channel in gcode.channels:
        sliced = channels.get(channel.channel)

        if sliced is None or sliced.grams == 0:
            channels[channel.channel] = channel
        else:
            channels[channel.channel] = sliced.model_copy(
                update={
                    key: getattr(channel, key)
                    for key in ("grams", "metres", "material", "colour_hex")
                    if getattr(sliced, key) is None
                }
            )

    found = [_with_settings(channel, settings) for channel in channels.values()]
    used = [channel for channel in found if channel.grams != 0]
    stated_total = (
        entry.total_grams if entry and entry.total_grams is not None else gcode.total_grams
    )

    if stated_total is not None and len(used) == 1 and used[0].grams is None:
        found = [
            channel.model_copy(update={"grams": stated_total}) if channel == used[0] else channel
            for channel in found
        ]

    return sorted(_without_impossible_zeros(found), key=lambda channel: channel.channel)


@dataclass
class _Figures:
    total_grams: Decimal | None
    duration_s: int | None
    conflicts: list[ParsedConflict]


def _figures(
    entry: SliceEntry | None,
    gcode: GcodeSummary,
    channels: list[ParsedChannel],
    *,
    has_gcode_amounts: bool,
) -> _Figures:
    conflicts: list[ParsedConflict] = []
    total = entry.total_grams if entry else None
    duration = entry.duration_s if entry else None
    summed = _channel_sum(channels)
    # With several filaments the notes leave out what the colour changes take, so their total isn't
    # another view of the same grams.
    of_gcode = gcode.total_grams if used_filaments(channels) < 2 else None

    if total is None:
        total = of_gcode
    elif of_gcode is not None and grams_differ(total, of_gcode):
        conflicts.append(
            _conflict(
                ConflictKind.PLATE_TOTAL,
                (total, ConflictOrigin.SLICE_RESULTS),
                (of_gcode, ConflictOrigin.GCODE),
            )
        )

    if total is not None and summed is not None and grams_differ(total, summed):
        conflicts.append(
            _conflict(
                ConflictKind.PLATE_TOTAL,
                (total, ConflictOrigin.SLICE_RESULTS if entry else ConflictOrigin.GCODE),
                (summed, ConflictOrigin.FILAMENT_SUM),
            )
        )

    if duration is None:
        duration = gcode.duration_s
    elif gcode.duration_s is not None and abs(duration - gcode.duration_s) > _SECONDS_TOLERANCE:
        conflicts.append(
            _conflict(
                ConflictKind.DURATION,
                (duration, ConflictOrigin.SLICE_RESULTS),
                (gcode.duration_s, ConflictOrigin.GCODE),
            )
        )

    # When any amount comes only from multi-filament G-code, the sum might omit waste.
    can_sum = (entry is not None and not has_gcode_amounts) or used_filaments(channels) < 2

    if total is None and can_sum:
        total = summed

    # A stated total without one of its filaments is not the plate's total.
    if any(channel.grams is None for channel in channels):
        total = None

    return _Figures(total, duration, conflicts)


# --- Print settings -------------------------------------------------------------------------------


def _plate_settings(
    layout: LayoutPlate | None, project: ProjectSettings, height_ranges: str | None
) -> dict[str, str]:
    settings = project_defaults(project.raw)

    if layout is not None:
        settings |= named_settings(layout.settings)

    # A project that names print settings, and no height ranges, has none.
    if height_ranges is not None and settings:
        settings[HEIGHT_RANGES_KEY] = height_ranges

    return settings


def _filaments(
    sources: PlateSources,
    project: ProjectSettings,
    channels: list[ParsedChannel],
    has_objects: bool,
) -> tuple[ParsedFilament, ...]:
    """The slots of the project, and which of them this plate surely uses."""
    slots = max(len(project.materials), len(project.colours))
    own_settings = filament_settings(project.raw, slots)
    sliced = {channel.channel for channel in channels if channel.grams != 0}
    used = sliced or (sources.used_slots if has_objects else set())

    return tuple(
        ParsedFilament(
            channel=number,
            material=_slot_value(project.materials, number - 1),
            colour_hex=_slot_value(project.colours, number - 1),
            settings=own_settings[number - 1],
            is_used=number in used,
        )
        for number in range(1, slots + 1)
        # The slice names all it used, so the other slots say nothing about this plate.
        if not sliced or number in sliced
    )


def _sliced_filaments(
    channels: list[ParsedChannel],
    gcode: GcodeSummary,
    of_project: tuple[ParsedFilament, ...],
) -> tuple[ParsedFilament, ...]:
    """What the figures were made with: the slice, and the project for what it doesn't name."""
    known = {one.channel: one for one in of_project}
    filaments = []

    for channel in channels:
        if channel.grams == 0:
            continue

        slot = channel.channel - 1
        of_slice = gcode.filament_settings[slot] if slot < len(gcode.filament_settings) else {}
        before = known.get(channel.channel)
        filaments.append(
            ParsedFilament(
                channel=channel.channel,
                material=channel.material,
                colour_hex=channel.colour_hex,
                settings={**(before.settings if before else {}), **of_slice},
            )
        )

    return tuple(filaments)
