"""The 26 things that are compared: "What is compared" in docs/design/D3.md, in its order.

``Row`` is the number and the code of a row; the web app makes the words. Rows 1 to 4, 15, 17, 19
and 22 belong to the objects on the plate, rows 7, 8 and 23 and part of 21 to the filaments. The
others are print settings, and those are stored under the keys below.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum

type Settings = Mapping[str, str]


class Row(IntEnum):
    SHAPE = 1
    SCALE = 2
    DIRECTION = 3
    COPIES = 4
    PRINTER = 5
    NOZZLE = 6
    MATERIAL = 7
    COLOUR = 8
    LAYER_HEIGHT = 9
    WALLS = 10
    TOP_BOTTOM_LAYERS = 11
    INFILL = 12
    INFILL_PATTERN = 13
    SUPPORTS = 14
    PAINTED_SUPPORTS = 15
    BRIM_RAFT = 16
    PAINTED_COLOURS = 17
    SPEEDS = 18
    OBJECT_SETTINGS = 19
    LINE_WIDTH = 20
    FLOW = 21
    HEIGHT_PROFILE = 22
    VOLUME_SPEED = 23
    IRONING = 24
    PRIME_TOWER = 25
    PRINT_ORDER = 26

    @property
    def code(self) -> str:
        return self.name.lower()


# What a file without a shape can't hold. Together these are "the shape", never listed one by one.
SHAPE_ROWS = frozenset(
    {
        Row.SHAPE,
        Row.SCALE,
        Row.DIRECTION,
        Row.COPIES,
        Row.PAINTED_SUPPORTS,
        Row.PAINTED_COLOURS,
        Row.OBJECT_SETTINGS,
        Row.HEIGHT_PROFILE,
    }
)

# What belongs to the filament, so it isn't compared when another material is chosen (I278).
FILAMENT_ROWS = frozenset({Row.SPEEDS, Row.FLOW, Row.VOLUME_SPEED})

HEIGHT_RANGES = "height_ranges"

ON = "on"
OFF = "off"


@dataclass(frozen=True)
class SettingKey:
    """One stored value of a row, and when it is really used."""

    key: str
    row: Row
    # The value only matters while this other key isn't one of ``unused_values``.
    switch: str | None = None
    unused_values: frozenset[str] = frozenset()


def _keys(row: Row, *names: str) -> list[SettingKey]:
    return [SettingKey(name, row) for name in names]


def _switched(row: Row, switch: str, unused: set[str], *names: str) -> list[SettingKey]:
    return [SettingKey(name, row, switch, frozenset(unused)) for name in names]


SETTING_KEYS: tuple[SettingKey, ...] = (
    *_keys(Row.PRINTER, "printer"),
    *_keys(Row.NOZZLE, "nozzle"),
    *_keys(Row.LAYER_HEIGHT, "layer_height", "first_layer_height", HEIGHT_RANGES),
    *_keys(Row.WALLS, "walls"),
    *_keys(Row.TOP_BOTTOM_LAYERS, "top_layers", "bottom_layers"),
    *_keys(Row.INFILL, "infill"),
    *_switched(Row.INFILL_PATTERN, "infill", {"0"}, "infill_pattern"),
    *_keys(Row.SUPPORTS, "supports"),
    *_switched(
        Row.SUPPORTS, "supports", {OFF}, "support_type", "support_angle", "support_plate_only"
    ),
    *_keys(Row.BRIM_RAFT, "brim", "raft_layers"),
    *_switched(Row.BRIM_RAFT, "brim", {"no_brim"}, "brim_width"),
    *_keys(
        Row.SPEEDS,
        "speed_outer_wall",
        "speed_inner_wall",
        "speed_infill",
        "speed_solid_infill",
        "speed_top",
        "speed_first_layer",
        "speed_first_layer_infill",
        "speed_travel",
    ),
    *_keys(
        Row.LINE_WIDTH,
        "line_width",
        "line_width_outer_wall",
        "line_width_inner_wall",
        "line_width_infill",
        "line_width_solid_infill",
        "line_width_top",
        "line_width_first_layer",
        "line_width_support",
    ),
    *_keys(Row.FLOW, "flow"),
    *_keys(Row.IRONING, "ironing"),
    *_switched(
        Row.IRONING, "ironing", {"no ironing"}, "ironing_flow", "ironing_spacing", "ironing_speed"
    ),
    *_keys(Row.PRIME_TOWER, "prime_tower"),
    *_switched(Row.PRIME_TOWER, "prime_tower", {OFF}, "prime_tower_width", "prime_tower_volume"),
    *_keys(Row.PRINT_ORDER, "print_order"),
)

ROW_OF_KEY: Mapping[str, Row] = {entry.key: entry.row for entry in SETTING_KEYS}

# Values of a filament, stored with that filament.
FILAMENT_FLOW = "flow"
FILAMENT_VOLUME_SPEED = "volume_speed"
FILAMENT_KEYS: Mapping[str, Row] = {
    FILAMENT_FLOW: Row.FLOW,
    FILAMENT_VOLUME_SPEED: Row.VOLUME_SPEED,
}


def is_unused(entry: SettingKey, settings: Settings) -> bool:
    """A pattern without infill or a support type without supports isn't used, so isn't missing."""
    return entry.switch is not None and settings.get(entry.switch) in entry.unused_values
