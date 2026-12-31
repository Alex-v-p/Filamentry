"""What the reader found about a plate, in the shape that the figures rule compares."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from decimal import Decimal
from typing import NamedTuple
from uuid import UUID

from filamentry.core.colours import colour_name
from filamentry.imports.contracts import FilamentChoice
from filamentry.imports.figures.facts import (
    FigureSet,
    Line,
    Moment,
    Origin,
    Placement,
    PlateFacts,
    PlateFilament,
    PlateObject,
)
from filamentry.imports.parsing.types import (
    ConflictKind,
    FileContainer,
    ImportKind,
    ParsedFilament,
    ParsedFile,
    ParsedMoment,
    ParsedObject,
    ParsedPlate,
    ParsedPlateObject,
)
from filamentry.imports.values import has_figures


class PartLink(NamedTuple):
    part: str
    revision: str


type Links = Mapping[str, PartLink]  # by object key

_ORIGINS = {
    FileContainer.PROJECT_3MF: Origin.PROJECT_3MF,
    FileContainer.SLICED_3MF: Origin.SLICED_3MF,
    FileContainer.GCODE: Origin.GCODE,
}
_ORIGINS_OF_KIND = {
    ImportKind.SLICED_EXPORT: Origin.SLICED_3MF,
    ImportKind.GCODE: Origin.GCODE,
}


def origin_of(parsed: ParsedFile) -> Origin:
    """What kind of file it is, as a source of figures."""
    if parsed.container in _ORIGINS:
        return _ORIGINS[parsed.container]

    return _ORIGINS_OF_KIND.get(parsed.kind, Origin.PROJECT_3MF)


def can_be_project(parsed: ParsedFile) -> bool:
    """A 3MF with its shapes, or with shapes that were too detailed to read."""
    return origin_of(parsed) is Origin.PROJECT_3MF and holds_shape(parsed)


def holds_shape(parsed: ParsedFile) -> bool:
    return parsed.geometry is not None or shape_was_not_read(parsed)


def shape_was_not_read(parsed: ParsedFile) -> bool:
    return any(problem.code == "too_complex_to_preview" for problem in parsed.problems)


@dataclass(frozen=True)
class JoiningFile:
    """A file that was read, as far as a plate needs to know it."""

    parsed: ParsedFile
    model_file_id: UUID
    stored_file_id: UUID
    batch_id: UUID | None
    links: Links  # which part and revision each of its objects is
    # Revisions that the owner named for this file.
    given_to: frozenset[UUID] = frozenset()
    named_parts: Mapping[str, str] = field(default_factory=dict)  # their parts, by revision
    # A new version of the project that the plate comes from.
    is_same_project_again: bool = False
    # The whole project of a model with several parts came again: changes made here go.
    is_whole_project: bool = False
    has_one_part: bool = False
    # Its figures are for another filament than the plate has. None: for the plate's own.
    for_filaments: tuple[FilamentChoice, ...] | None = None

    @property
    def content(self) -> str:
        return str(self.stored_file_id)

    @property
    def unread_in(self) -> str | None:
        """Its content, when it has shapes that were too detailed to read."""
        return self.content if shape_was_not_read(self.parsed) else None

    @property
    def part_of(self) -> dict[str, str]:
        """The part of every revision that the file is about."""
        return {**{link.revision: link.part for link in self.links.values()}, **self.named_parts}


# --- A plate --------------------------------------------------------------------------------------


def plate_facts(
    parsed: ParsedFile, plate: ParsedPlate, *, content: str, links: Links
) -> PlateFacts:
    """The plate as the project in the file has it."""
    return PlateFacts(
        objects=_objects(parsed, plate, content, links),
        leaves_objects_out=bool(parsed.objects) and not plate.objects,
        filaments=_filaments(plate.filaments),
        settings=plate.settings,
        content=f"{content}#{plate.slicer_plate_id}",
        has_project=can_be_project(parsed),
    )


def sliced_facts(
    parsed: ParsedFile, plate: ParsedPlate, *, content: str, links: Links
) -> PlateFacts:
    """The plate that the figures in the file were made for.

    When the file keeps the settings used for slicing apart from those of the project, those
    count; a value that they don't name is that of the project.
    """
    project = plate_facts(parsed, plate, content=content, links=links)
    is_as_sliced = not _differs_from_project(plate)

    return PlateFacts(
        objects=project.objects if holds_shape(parsed) else _named_objects(plate, links),
        leaves_objects_out=project.leaves_objects_out,
        filaments=_filaments(plate.sliced_filaments) or project.filaments,
        settings={**plate.settings, **plate.sliced_settings},
        content=project.content if is_as_sliced else None,
        has_project=project.has_project,
    )


def _differs_from_project(plate: ParsedPlate) -> bool:
    """A value that the project doesn't name isn't another value."""
    if any(key in plate.settings for key in plate.sliced_settings):
        return True

    slots = {one.channel: one for one in plate.filaments}

    return any(
        (known := slots.get(one.channel)) is not None
        and (_filament(known).material, _filament(known).colour, known.settings)
        != (_filament(one).material, _filament(one).colour, one.settings)
        for one in plate.sliced_filaments
    )


def _filaments(filaments: Sequence[ParsedFilament]) -> tuple[PlateFilament, ...] | None:
    return tuple(_filament(one) for one in filaments) or None


def _filament(one: ParsedFilament) -> PlateFilament:
    return PlateFilament(
        material=one.material,
        colour=colour_name(None, one.colour_hex),
        channel=one.channel,
        settings=one.settings,
        is_used=one.is_used,
    )


def _objects(
    parsed: ParsedFile, plate: ParsedPlate, content: str, links: Links
) -> tuple[PlateObject, ...] | None:
    if not plate.objects:
        return None

    described = {entry.key: entry for entry in parsed.objects}
    unread_in = content if shape_was_not_read(parsed) else None

    return tuple(
        _object(entry, described.get(entry.key), unread_in, links.get(entry.key))
        for entry in plate.objects
    )


def _object(
    entry: ParsedPlateObject,
    described: ParsedObject | None,
    unread_in: str | None,
    link: PartLink | None,
) -> PlateObject:
    placed_shape = described.fingerprint if described else None
    placements = tuple(
        Placement(one.copies, one.scale, one.down, placed_shape) for one in entry.placements
    )

    return PlateObject(
        placements=placements or (Placement(entry.copies, placed_shape=placed_shape),),
        shape=(described.mesh_fingerprint or placed_shape) if described else None,
        unread_in=unread_in,
        part=link.part if link else None,
        revision=link.revision if link else None,
        name=entry.key,
        painted_supports=entry.painted_supports,
        painted_colours=entry.painted_colours,
        height_profile=entry.height_profile,
        settings=entry.settings,
    )


def _named_objects(plate: ParsedPlate, links: Links) -> tuple[PlateObject, ...] | None:
    """A sliced file without shapes that names its objects only tells how many there are.

    That is only used when every object is known to be a part, because names alone can mislead.
    """
    if not plate.objects or any(entry.key not in links for entry in plate.objects):
        return None

    return tuple(
        PlateObject(
            (Placement(entry.copies, scale=None),),
            part=links[entry.key].part,
            revision=links[entry.key].revision,
            name=entry.key,
        )
        for entry in plate.objects
    )


def shape_of_object(entry: ParsedObject, *, unread_in: str | None = None) -> PlateObject:
    """An object of a file without plates, such as an STL: its side isn't known."""
    return PlateObject(
        (Placement(1, entry.scale or (Decimal(1),) * 3, None, entry.fingerprint),),
        shape=entry.mesh_fingerprint or entry.fingerprint,
        unread_in=unread_in if entry.fingerprint is None else None,
        name=entry.key,
    )


# --- Figures --------------------------------------------------------------------------------------


def figures_of(
    parsed: ParsedFile,
    plate: ParsedPlate,
    *,
    set_id: str,
    content: str,
    links: Links,
    zone: tzinfo,
    now: datetime,
) -> FigureSet | None:
    """The grams and time that the file has for this plate, with what they were made for."""
    if not has_figures(plate):
        return None

    sliced_at = moment_of(plate.sliced_at, zone)
    is_in_future = sliced_at is not None and _is_later(sliced_at, now, zone)
    lines = tuple(
        Line(one.channel, one.grams, one.material, colour_name(None, one.colour_hex))
        for one in plate.channels
    )

    return FigureSet(
        id=set_id,
        origin=origin_of(parsed),
        made_for=sliced_facts(parsed, plate, content=content, links=links),
        lines=lines,
        total_grams=plate.total_grams,
        duration_s=plate.duration_s,
        has_conflict=any(one.kind is ConflictKind.PLATE_TOTAL for one in plate.conflicts),
        has_time_conflict=any(one.kind is ConflictKind.DURATION for one in plate.conflicts),
        # A partial layout cannot certify the slice, even in the same file.
        holds_shape=holds_shape(parsed) and not plate.contents_incomplete,
        misses_waste=plate.colour_change_waste is not None,
        sliced_at=None if is_in_future else sliced_at,
        is_sliced_later_than_now=is_in_future,
    )


# --- Dates ----------------------------------------------------------------------------------------


def moment_of(found: ParsedMoment | None, zone: tzinfo) -> Moment | None:
    """In the time zone of the installation, unless the file names another one."""
    if found is None:
        return None

    if found.at is None:
        return Moment(found.day)

    at = found.at if found.at.tzinfo is not None else found.at.replace(tzinfo=zone)

    return moment_at(at, zone)


def moment_at(at: datetime, zone: tzinfo) -> Moment:
    return Moment(at.astimezone(zone).date(), at)


def save_date_of(parsed: ParsedFile, zone: tzinfo, now: datetime) -> Moment | None:
    """A date later than now counts as missing. That is judged once, when the file is added."""
    saved_at = moment_of(parsed.saved_at, zone)

    return None if saved_at is None or _is_later(saved_at, now, zone) else saved_at


def _is_later(moment: Moment, now: datetime, zone: tzinfo) -> bool:
    if moment.at is not None:
        return moment.at > now

    return moment.day > now.astimezone(zone).date()
