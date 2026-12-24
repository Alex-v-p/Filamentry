"""The bytes of the sample files: a few are packaged, the others are plain boxes made here."""

import io
import struct
import zipfile
from importlib.resources import files
from itertools import product
from typing import BinaryIO

from filamentry.demo.data import DemoFile
from filamentry.library.contracts import SizeMm

# The corners of a box as (x, y, z) of 0 or 1, and its twelve triangles seen from outside.
_CORNERS = tuple(product((0, 1), repeat=3))
_TRIANGLES = (
    *((0, 2, 6), (0, 6, 4)),  # bottom
    *((1, 5, 7), (1, 7, 3)),  # top
    *((0, 4, 5), (0, 5, 1)),  # front
    *((2, 3, 7), (2, 7, 6)),  # back
    *((0, 1, 3), (0, 3, 2)),  # left
    *((4, 6, 7), (4, 7, 5)),  # right
)

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="model" '
    'ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
    "</Types>"
)
_RELATIONS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
    'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
    "</Relationships>"
)


def open_file(file: DemoFile, part_names: tuple[str, ...]) -> BinaryIO:
    """The same bytes every time, so that loading the demo twice stores nothing new.

    ``part_names`` are those of the model: a file without a box of its own has one per part.
    """
    if file.packaged is not None:
        return io.BytesIO(files("filamentry.demo").joinpath("files", file.packaged).read_bytes())

    if file.drawing_bytes is not None:
        return io.BytesIO(_drawing(file.drawing_bytes))

    return io.BytesIO(_stl(file.box) if file.box is not None else _boxes_3mf(part_names))


def _drawing(length: int) -> bytes:
    """The outside of a STEP file. Filamentry keeps these without reading them."""
    head = b"ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\n"
    tail = b"ENDSEC;\nEND-ISO-10303-21;\n"

    return head + b" " * (length - len(head) - len(tail)) + tail


def _stl(size: SizeMm) -> bytes:
    sides = (float(size.x), float(size.y), float(size.z))
    corners = [
        tuple(part * side for part, side in zip(corner, sides, strict=True)) for corner in _CORNERS
    ]
    triangles = [
        # The normal may be left zero: a reader works it out from the order of the corners.
        struct.pack("<12fH", 0, 0, 0, *corners[a], *corners[b], *corners[c], 0)
        for a, b, c in _TRIANGLES
    ]

    return (
        b"Filamentry sample box".ljust(80, b" ")
        + struct.pack("<I", len(triangles))
        + b"".join(triangles)
    )


def _boxes_3mf(names: tuple[str, ...]) -> bytes:
    """One box of a centimetre per part, in a row. It holds nothing that a printer can run."""
    vertices = "".join(f'<vertex x="{x * 10}" y="{y * 10}" z="{z * 10}"/>' for x, y, z in _CORNERS)
    triangles = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in _TRIANGLES)
    mesh = f"<mesh><vertices>{vertices}</vertices><triangles>{triangles}</triangles></mesh>"
    objects = "".join(
        f'<object id="{number}" type="model" name="{name}">{mesh}</object>'
        for number, name in enumerate(names, start=1)
    )
    items = "".join(
        f'<item objectid="{number}" transform="1 0 0 0 1 0 0 0 1 {(number - 1) * 15} 0 0"/>'
        for number in range(1, len(names) + 1)
    )
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<model unit="millimeter" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
        f"<resources>{objects}</resources><build>{items}</build></model>"
    )
    packed = io.BytesIO()

    with zipfile.ZipFile(packed, "w") as archive:
        for path, text in (
            ("[Content_Types].xml", _CONTENT_TYPES),
            ("_rels/.rels", _RELATIONS),
            ("3D/3dmodel.model", model),
        ):
            # A fixed date, because the bytes are what makes it the same file.
            archive.writestr(zipfile.ZipInfo(path, (2026, 1, 15, 0, 0, 0)), text)

    return packed.getvalue()
