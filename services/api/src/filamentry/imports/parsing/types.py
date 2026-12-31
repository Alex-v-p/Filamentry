"""The result of reading one file. Everything not found in the file is None, never a default."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict

from filamentry.core.quantities import Grams, Seconds


class ImportKind(StrEnum):
    PROJECT = "project"  # 3MF with meshes and slicer settings
    SLICED_EXPORT = "sliced_export"  # 3MF with estimates or toolpaths; may have no meshes
    PLAIN_MESH = "plain_mesh"  # STL, or 3MF without slicer data
    GCODE = "gcode"  # comment lines only; commands are never interpreted
    UNKNOWN = "unknown"


class FileContainer(StrEnum):
    """What the file is, by its content. Only a project can be the project of a plate."""

    STL = "stl"
    PROJECT_3MF = "project_3mf"
    SLICED_3MF = "sliced_3mf"
    GCODE = "gcode"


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
    # What a phone can show (D2, "The 3D view"); a model above it gets a light preview.
    max_preview_triangles: int = 300_000
    max_thumbnail_pixels: int = 16_000_000
    max_xml_depth: int = 64
    max_compression_ratio: int = 200
    max_placed_components: int = 5_000
    # How far a plate file inside a 3MF is searched for its first command.
    max_comment_bytes: int = 64 * 1024 * 1024
    timeout_s: int = 180
    memory_bytes: int = 2 * 1024 * 1024 * 1024


class ParseProblem(BaseModel):
    """Something to show the owner. The original file is kept in every case."""

    model_config = ConfigDict(frozen=True)

    code: str  # stable, for example "too_complex_to_preview"
    message: str


class ParsedMoment(BaseModel):
    """A date in the file. ``at`` None: only a day; without a time zone it is a local time."""

    model_config = ConfigDict(frozen=True)

    day: date
    at: datetime | None = None


class ConflictKind(StrEnum):
    PLATE_TOTAL = "plate_total"  # grams
    DURATION = "duration"  # seconds


class ConflictOrigin(StrEnum):
    """Which of the two places in the file says it."""

    SLICE_RESULTS = "slice_results"
    GCODE = "gcode"
    FILAMENT_SUM = "filament_sum"


class ConflictingValue(BaseModel):
    model_config = ConfigDict(frozen=True)

    amount: Decimal
    origin: ConflictOrigin


class ParsedConflict(BaseModel):
    """Two values for one thing. Both are kept as they are, and the owner decides."""

    model_config = ConfigDict(frozen=True)

    kind: ConflictKind
    values: tuple[ConflictingValue, ...]


class ParsedChannel(BaseModel):
    model_config = ConfigDict(frozen=True)

    channel: int
    material: str | None = None
    colour_hex: str | None = None
    grams: Grams | None = None
    metres: Decimal | None = None


type ParsedVector = tuple[Decimal, Decimal, Decimal]


class ParsedPlacement(BaseModel):
    """How some copies of an object lie on the plate."""

    model_config = ConfigDict(frozen=True)

    copies: int
    scale: ParsedVector
    # Which side of the object is down, as a direction in its own axes.
    down: ParsedVector


class ParsedPlateObject(BaseModel):
    """Objects of one name and shape. One key has several entries when their settings differ."""

    model_config = ConfigDict(frozen=True)

    key: str  # a ParsedObject.key
    copies: int
    # Empty: the file doesn't say how they lie, or their shape wasn't read.
    placements: tuple[ParsedPlacement, ...] = ()
    # "none", or a hash of the painted triangles or of the layer heights.
    painted_supports: str | None = None
    painted_colours: str | None = None
    height_profile: str | None = None
    # The compared settings that are different from those of the plate.
    settings: dict[str, str] | None = None


class ParsedFilament(BaseModel):
    """A filament slot of the project, for a plate."""

    model_config = ConfigDict(frozen=True)

    channel: int
    material: str | None = None
    colour_hex: str | None = None
    settings: dict[str, str] = {}
    # False: the file doesn't say whether this plate uses it.
    is_used: bool = True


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
    fingerprint: str | None = None  # as placed, so with its scale
    # The shape without the scale it has on the plate, and that scale.
    mesh_fingerprint: str | None = None
    scale: ParsedVector | None = None
    size_x: Decimal | None = None
    size_y: Decimal | None = None
    size_z: Decimal | None = None
    triangle_count: int | None = None


class ParsedPlate(BaseModel):
    model_config = ConfigDict(frozen=True)

    slicer_plate_id: str
    name: str | None = None
    contents_incomplete: bool = False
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
    conflicts: tuple[ParsedConflict, ...] = ()
    # "probably_missing": a .gcode with several filaments leaves out what a colour change takes.
    colour_change_waste: Literal["probably_missing"] | None = None
    # The compared print settings, by the keys of ``figures/rows.py``. A key that isn't there: the
    # file doesn't name it.
    settings: dict[str, str] = {}
    filaments: tuple[ParsedFilament, ...] = ()
    # What the slice names with another value than the project, or that the project doesn't name.
    sliced_settings: dict[str, str] = {}
    sliced_filaments: tuple[ParsedFilament, ...] = ()
    sliced_at: ParsedMoment | None = None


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
    container: FileContainer | None = None
    saved_at: ParsedMoment | None = None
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
