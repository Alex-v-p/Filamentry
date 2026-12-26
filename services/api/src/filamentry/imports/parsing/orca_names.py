"""The slicer's names for the print settings that are compared ("What is compared" in D3).

ASSUMPTION(orca-setting-names): these are OrcaSlicer's names as far as the source shows, for a 3MF
and for the notes of a .gcode. Nobody has opened a real export yet. A setting can have several
names, the present one first, so that a renamed setting stays the same setting.

The keys on the left are those of ``figures/rows.py``.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum


class ValueKind(StrEnum):
    NUMBER = "number"  # "0.20" is "0.2"
    SHARE = "share"  # "15" is "15 %"
    SWITCH = "switch"  # "1" is on
    TEXT = "text"  # capitals don't count


@dataclass(frozen=True)
class SlicerSetting:
    kind: ValueKind
    names: tuple[str, ...]


def _numbers(*names: str) -> SlicerSetting:
    return SlicerSetting(ValueKind.NUMBER, names)


def _text(*names: str) -> SlicerSetting:
    return SlicerSetting(ValueKind.TEXT, names)


def _switch(*names: str) -> SlicerSetting:
    return SlicerSetting(ValueKind.SWITCH, names)


# Of the whole plate, or of one object on it.
SETTINGS: Mapping[str, SlicerSetting] = {
    "printer": _text("printer_model"),
    "nozzle": _numbers("nozzle_diameter"),
    "layer_height": _numbers("layer_height"),
    "first_layer_height": _numbers("initial_layer_print_height", "initial_layer_height"),
    "walls": _numbers("wall_loops"),
    "top_layers": _numbers("top_shell_layers"),
    "bottom_layers": _numbers("bottom_shell_layers"),
    "infill": SlicerSetting(ValueKind.SHARE, ("sparse_infill_density",)),
    "infill_pattern": _text("sparse_infill_pattern"),
    "supports": _switch("enable_support"),
    "support_type": _text("support_type"),
    "support_angle": _numbers("support_threshold_angle"),
    "support_plate_only": _switch("support_on_build_plate_only"),
    "brim": _text("brim_type"),
    "brim_width": _numbers("brim_width"),
    "raft_layers": _numbers("raft_layers"),
    "speed_outer_wall": _numbers("outer_wall_speed"),
    "speed_inner_wall": _numbers("inner_wall_speed"),
    "speed_infill": _numbers("sparse_infill_speed"),
    "speed_solid_infill": _numbers("internal_solid_infill_speed"),
    "speed_top": _numbers("top_surface_speed"),
    "speed_first_layer": _numbers("initial_layer_speed"),
    "speed_first_layer_infill": _numbers("initial_layer_infill_speed"),
    "speed_travel": _numbers("travel_speed"),
    "line_width": _numbers("line_width"),
    "line_width_outer_wall": _numbers("outer_wall_line_width"),
    "line_width_inner_wall": _numbers("inner_wall_line_width"),
    "line_width_infill": _numbers("sparse_infill_line_width"),
    "line_width_solid_infill": _numbers("internal_solid_infill_line_width"),
    "line_width_top": _numbers("top_surface_line_width"),
    "line_width_first_layer": _numbers("initial_layer_line_width"),
    "line_width_support": _numbers("support_line_width"),
    "flow": _numbers("print_flow_ratio"),
    "ironing": _text("ironing_type"),
    "ironing_flow": _numbers("ironing_flow"),
    "ironing_spacing": _numbers("ironing_spacing"),
    "ironing_speed": _numbers("ironing_speed"),
    "prime_tower": _switch("enable_prime_tower"),
    "prime_tower_width": _numbers("prime_tower_width"),
    "prime_tower_volume": _numbers("prime_volume"),
    "print_order": _text("print_sequence"),
}

# One value per filament slot.
FILAMENT_SETTINGS: Mapping[str, SlicerSetting] = {
    "flow": _numbers("filament_flow_ratio"),
    "volume_speed": _numbers("filament_max_volumetric_speed"),
}

LISTED_NAMES = frozenset(
    name for setting in (*SETTINGS.values(), *FILAMENT_SETTINGS.values()) for name in setting.names
)

# Which filament slot an object or one of its parts is printed with, numbered from 1.
EXTRUDER = "extruder"

# Paint on the triangles of an object, by the attribute of a triangle.
PAINTED_SUPPORTS = ("paint_supports",)
PAINTED_COLOURS = ("paint_color", "mmu_segmentation")

# Layer heights that change over the height of an object.
HEIGHT_PROFILES = "Metadata/layer_heights_profile.txt"
HEIGHT_RANGES = "Metadata/layer_config_ranges.xml"
