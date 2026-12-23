"""The result of reading one file. Everything not found in the file is None, never a default."""

from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from filamentry.core.quantities import Grams, Seconds


class ImportKind(StrEnum):
    PROJECT = "project"  # 3MF with meshes and slicer settings
    SLICED_EXPORT = "sliced_export"  # 3MF with estimates or toolpaths; may have no meshes
    PLAIN_MESH = "plain_mesh"  # STL, or 3MF without slicer data
    GCODE = "gcode"  # comment lines only; commands are never interpreted
    UNKNOWN = "unknown"


class ParseLimits(BaseModel):
    """Defaults that fit a real 12-plate project. Decompressed bytes are counted while reading."""

    model_config = ConfigDict(frozen=True)

    max_file_bytes: int = 1024 * 1024 * 1024
    max_entries: int = 10_000
    max_total_bytes: int = 4 * 1024 * 1024 * 1024
    max_xml_bytes: int = 1024 * 1024 * 1024
    # Measured in the development container through read_file: a binary STL of 10 million triangles
    # took 37 s and 0.7 GiB, a 3MF of 4 million took 44 s and 0.3 GiB.
    max_unique_triangles: int = 10_000_000
    max_placed_triangles: int = 30_000_000
    max_component_depth: int = 10
    max_preview_triangles: int = 200_000
    max_thumbnail_pixels: int = 16_000_000
    max_xml_depth: int = 64
    max_compression_ratio: int = 200
    max_placed_components: int = 5_000
    timeout_s: int = 180
    memory_bytes: int = 2 * 1024 * 1024 * 1024


class ParseProblem(BaseModel):
    """Something to show the owner. The original file is kept in every case."""

    model_config = ConfigDict(frozen=True)

    code: str  # stable, for example "too_complex_to_preview"
    message: str


class ParsedChannel(BaseModel):
    model_config = ConfigDict(frozen=True)

    channel: int
    material: str | None = None
    colour_hex: str | None = None
    grams: Grams | None = None
    metres: Decimal | None = None


class ParsedPlateObject(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str  # a ParsedObject.key
    copies: int


class ParsedObject(BaseModel):
    """One separately printed object of the file, so that parts can be proposed.

    Objects with the same name and shape are one entry; their number shows per plate.
    Sizes and fingerprint are None when the file holds no mesh for it (or it is too complex).
    """

    model_config = ConfigDict(frozen=True)

    # The name. A later object (in file order) with the same name and another shape gets a shape
    # suffix, and an unnamed object is keyed by its shape. So renaming, reordering same-named
    # objects or changing a suffixed or unnamed shape gives another key: match on name and
    # fingerprint as well.
    key: str
    name: str | None = None
    fingerprint: str | None = None
    size_x: Decimal | None = None
    size_y: Decimal | None = None
    size_z: Decimal | None = None
    triangle_count: int | None = None


class ParsedPlate(BaseModel):
    model_config = ConfigDict(frozen=True)

    slicer_plate_id: str
    name: str | None = None
    object_names: tuple[str, ...] = ()
    objects: tuple[ParsedPlateObject, ...] = ()
    # False in a sliced export that lists the plate without holding its slice: "not in this file".
    has_slice: bool = False
    channels: tuple[ParsedChannel, ...] = ()
    total_grams: Grams | None = None
    # Whether purge, priming and support are in the grams. None: the file does not say.
    grams_include_waste: bool | None = None
    duration_s: Seconds | None = None
    # True only for a payload with real commands. A comment-only test file is not printable.
    has_printable_payload: bool = False
    payload_sha256: str | None = None
    conflicts: tuple[str, ...] = ()


class ParsedGeometry(BaseModel):
    """Bounding box in the file's own units, all placed instances included."""

    model_config = ConfigDict(frozen=True)

    size_x: Decimal
    size_y: Decimal
    size_z: Decimal
    unit: str | None  # "mm", "inch", ... or None: STL does not say
    triangle_count: int
    component_names: tuple[str, ...]
    # Equal for the same triangles, whatever the settings, names or plate positions are.
    fingerprint: str


class ParsedFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: ImportKind
    geometry: ParsedGeometry | None = None
    plates: tuple[ParsedPlate, ...] = ()
    objects: tuple[ParsedObject, ...] = ()
    printer_model: str | None = None
    nozzle_mm: Decimal | None = None
    bed_type: str | None = None
    layer_height_mm: Decimal | None = None
    authoring_tool: str | None = None  # wrote the project
    estimate_tool: str | None = None  # calculated the estimates
    metadata: dict[str, str] = {}  # title, designer, licence, description: plain text, as data
    preview_file: str | None = None  # GLB, relative to the output folder
    preview_simplified: bool = False
    thumbnail_file: str | None = None  # re-encoded WebP, relative to the output folder
    problems: tuple[ParseProblem, ...] = ()


class ParseRefused(Exception):
    """The file cannot be read safely. ``code`` is stable, the message is for the owner."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
