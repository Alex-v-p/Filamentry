"""The slicer's own parts of a 3MF: project settings, plate layout and slice results.

The names follow what OrcaSlicer writes. Everything is optional: another slicer, or another
version, may leave any of it out.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from filamentry.imports.parsing.archive import Archive
from filamentry.imports.parsing.assembly import ObjectNames
from filamentry.imports.parsing.orca_names import EXTRUDER
from filamentry.imports.parsing.plate_settings import RawSettings, is_listed
from filamentry.imports.parsing.safe_xml import XmlBudget, stream_xml
from filamentry.imports.parsing.types import ParsedChannel
from filamentry.imports.parsing.values import (
    clean_text,
    to_colour,
    to_decimal,
    to_positive_decimal,
    to_seconds,
    to_used_grams,
)

PROJECT_SETTINGS = "Metadata/project_settings.config"
MODEL_SETTINGS = "Metadata/model_settings.config"
SLICE_INFO = "Metadata/slice_info.config"

# Stored with the settings of a part that isn't printed itself, such as a modifier.
PART_KIND = "part kind"

MAX_PLATES = 500
MAX_CHANNELS = 64
MAX_PLATE_ITEMS = 10_000
_MAX_SETTINGS_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class ProjectSettings:
    printer_model: str | None = None
    nozzle_mm: Decimal | None = None
    bed_type: str | None = None
    layer_height_mm: Decimal | None = None
    materials: tuple[str | None, ...] = ()  # one per filament slot
    colours: tuple[str | None, ...] = ()
    # As written in the file; ``plate_settings`` reads what is compared.
    raw: RawSettings = field(default_factory=dict)


@dataclass
class LayoutPlate:
    plate_id: str = ""
    name: str | None = None
    gcode_file: str | None = None
    incomplete: bool = False
    instances: list[tuple[str, int]] = field(default_factory=list)  # (object id, instance)
    settings: dict[str, str] = field(default_factory=dict)


@dataclass
class ModelSettings:
    names: ObjectNames = field(default_factory=ObjectNames)
    plates: list[LayoutPlate] = field(default_factory=list)
    # Listed settings and the filament slot, per object id and per (object id, part id).
    object_settings: dict[str, dict[str, str]] = field(default_factory=dict)
    part_settings: dict[tuple[str, str], dict[str, str]] = field(default_factory=dict)
    incomplete: bool = False


@dataclass
class SliceEntry:
    plate_id: str = ""
    total_grams: Decimal | None = None
    duration_s: int | None = None
    nozzle_mm: Decimal | None = None
    channels: list[ParsedChannel] = field(default_factory=list)
    object_names: list[str | None] = field(default_factory=list)


@dataclass
class SliceInfo:
    tool: str | None = None
    entries: list[SliceEntry] = field(default_factory=list)
    incomplete: bool = False


def read_project_settings(archive: Archive) -> ProjectSettings | None:
    """None when the file has no settings or they cannot be read."""
    if PROJECT_SETTINGS not in archive:
        return None

    data = archive.read(PROJECT_SETTINGS, _MAX_SETTINGS_BYTES)

    if data is None:
        return None

    try:
        settings = json.loads(data, parse_int=str, parse_float=str)
    except ValueError, RecursionError:
        return None

    if not isinstance(settings, dict):
        return None

    # The job's own filament settings; the printer's default profile is deliberately not read.
    return ProjectSettings(
        printer_model=clean_text(settings.get("printer_model")),
        nozzle_mm=to_positive_decimal(_first(settings.get("nozzle_diameter"))),
        bed_type=clean_text(settings.get("curr_bed_type")),
        layer_height_mm=to_positive_decimal(_first(settings.get("layer_height"))),
        materials=_per_slot(settings.get("filament_type"), clean_text),
        colours=_per_slot(settings.get("filament_colour"), to_colour),
        raw={name: value for name, value in settings.items() if is_listed(name)},
    )


def _first(value: object) -> object:
    return value[0] if isinstance(value, list) and value else value


def _per_slot(value: object, convert: Callable[[object], str | None]) -> tuple[str | None, ...]:
    if not isinstance(value, list):
        return ()

    return tuple(convert(item) for item in value[:MAX_CHANNELS])


class _ModelSettingsReader:
    def __init__(self) -> None:
        self.objects: dict[str, str] = {}
        self.parts: dict[tuple[str, str], str] = {}
        self.hidden: set[tuple[str, str]] = set()
        self.plates: list[LayoutPlate] = []
        self.object_settings: dict[str, dict[str, str]] = {}
        self.part_settings: dict[tuple[str, str], dict[str, str]] = {}
        self.object_id: str | None = None
        self.part_id: str | None = None
        self.plate: LayoutPlate | None = None
        self.instance: dict[str, str] | None = None
        self.incomplete = False

    def start(self, tag: str, attributes: dict[str, str]) -> None:
        if tag == "object":
            self.object_id = attributes.get("id")
        elif tag == "part" and self.object_id is not None:
            self.part_id = attributes.get("id", "")

            if attributes.get("subtype", "normal_part") != "normal_part":
                self.hidden.add((self.object_id, self.part_id))
                self._own_setting(self.object_id, PART_KIND, attributes["subtype"][:32])
        elif tag == "plate" and len(self.plates) < MAX_PLATES:
            self.plate = LayoutPlate()
        elif tag == "model_instance" and self.plate is not None:
            self.instance = {}
        elif tag == "metadata":
            self._metadata(attributes.get("key", ""), attributes.get("value", ""))

    def end(self, tag: str) -> None:
        if tag == "object":
            self.object_id = None
        elif tag == "part":
            self.part_id = None
        elif tag == "model_instance":
            self._finish_instance()
        elif tag == "plate" and self.plate is not None:
            if self.plate.plate_id:
                self.plates.append(self.plate)
            else:
                self.incomplete = True

            self.plate = None

    def _metadata(self, key: str, value: str) -> None:
        if self.instance is not None:
            self.instance[key] = value[:64]
        elif self.plate is not None:
            if key == "plater_id":
                self.plate.plate_id = clean_text(value, 32) or ""
            elif key == "plater_name":
                self.plate.name = clean_text(value)
            elif key == "gcode_file":
                self.plate.gcode_file = value or None
            elif is_listed(key):
                self.plate.settings[key] = value[:64]
        elif self.object_id is not None and (is_listed(key) or key == EXTRUDER):
            self._own_setting(self.object_id, key, value[:64])
        elif self.object_id is not None and key == "name" and (name := clean_text(value)):
            if self.part_id is None:
                self.objects[self.object_id] = name
            else:
                self.parts[(self.object_id, self.part_id)] = name

    def _own_setting(self, object_id: str, key: str, value: str) -> None:
        if self.part_id is None:
            self.object_settings.setdefault(object_id, {})[key] = value
        else:
            self.part_settings.setdefault((object_id, self.part_id), {})[key] = value

    def _finish_instance(self) -> None:
        instance = self.instance
        self.instance = None

        if instance is None or self.plate is None:
            return

        object_id = instance.get("object_id")
        number = instance.get("instance_id", "")
        if not object_id or not number.isdecimal() or len(self.plate.instances) >= MAX_PLATE_ITEMS:
            self.plate.incomplete = True
            self.incomplete = True
            return

        self.plate.instances.append((object_id, int(number)))


def read_model_settings(archive: Archive, budget: XmlBudget) -> ModelSettings:
    if MODEL_SETTINGS not in archive:
        return ModelSettings()

    reader = _ModelSettingsReader()

    with archive.open(MODEL_SETTINGS) as source:
        stream_xml(source, budget, reader.start, reader.end)

    names = ObjectNames(reader.objects, reader.parts, frozenset(reader.hidden))

    return ModelSettings(
        names, reader.plates, reader.object_settings, reader.part_settings, reader.incomplete
    )


class _SliceInfoReader:
    def __init__(self) -> None:
        self.info = SliceInfo()
        self.entry: SliceEntry | None = None

    def start(self, tag: str, attributes: dict[str, str]) -> None:
        key = attributes.get("key", "")
        value = attributes.get("value", "")

        if tag == "header_item":
            self._header(key, value)
        elif tag == "plate" and len(self.info.entries) < MAX_PLATES:
            self.entry = SliceEntry()
        elif self.entry is None:
            return
        elif tag == "metadata":
            self._metadata(self.entry, key, value)
        elif tag == "filament":
            self._filament(self.entry, attributes)
        elif tag == "object" and attributes.get("skipped") != "true":
            self._object_name(self.entry, attributes)

    def end(self, tag: str) -> None:
        if tag == "plate" and self.entry is not None:
            if self.entry.plate_id:
                self.info.entries.append(self.entry)
            else:
                self.info.incomplete = True

            self.entry = None

    def _header(self, key: str, value: str) -> None:
        version = clean_text(value, 40)

        if version is None:
            return

        if key == "OrcaSlicer-Version":
            self.info.tool = f"OrcaSlicer {version}"
        elif key == "X-BBL-Client-Version" and self.info.tool is None:
            self.info.tool = f"Slicer {version}"

    def _metadata(self, entry: SliceEntry, key: str, value: str) -> None:
        if key == "index":
            entry.plate_id = clean_text(value, 32) or ""
        elif key == "weight":
            entry.total_grams = to_positive_decimal(value)
        elif key == "prediction":
            entry.duration_s = to_seconds(value)
        elif key == "nozzle_diameters":
            entry.nozzle_mm = to_positive_decimal(value.split(",")[0])

    def _object_name(self, entry: SliceEntry, attributes: dict[str, str]) -> None:
        if len(entry.object_names) < MAX_PLATE_ITEMS:
            entry.object_names.append(clean_text(attributes.get("name")))

    def _filament(self, entry: SliceEntry, attributes: dict[str, str]) -> None:
        number = attributes.get("id", "")

        if not number.isdecimal() or len(number) > 3 or len(entry.channels) >= MAX_CHANNELS:
            return

        metres = to_decimal(attributes.get("used_m"))
        marked_used = "true" in (
            attributes.get("used_for_object"),
            attributes.get("used_for_support"),
        )
        grams = to_decimal(attributes.get("used_g"))

        # No length fed, no grams and no use mark: an unused slot, as in the G-code reader.
        if metres == 0 and grams is None and not marked_used:
            return

        entry.channels.append(
            ParsedChannel(
                channel=int(number),
                material=clean_text(attributes.get("type")),
                colour_hex=to_colour(attributes.get("color")),
                grams=to_used_grams(grams, metres, used=marked_used),
                metres=metres,
            )
        )


def read_slice_info(archive: Archive, budget: XmlBudget) -> SliceInfo:
    if SLICE_INFO not in archive:
        return SliceInfo()

    reader = _SliceInfoReader()

    with archive.open(SLICE_INFO) as source:
        stream_xml(source, budget, reader.start, reader.end)

    return reader.info
