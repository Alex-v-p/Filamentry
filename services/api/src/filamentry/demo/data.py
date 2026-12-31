"""The shapes of the sample data, and the clock it is written on."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from filamentry.core.settings import get_settings
from filamentry.library.contracts import Filament, FitResult, PartKind, PrintOutcome, SizeMm

PRINTER = "Centauri Carbon 2"

# Every sample item has the same ID each time it is loaded.
_NAMESPACE = UUID("6f3c1f0e-52a4-5c0b-9c39-5a2f5a1f0d11")


def fixed_id(name: str) -> UUID:
    return uuid5(_NAMESPACE, name)


def at(local: str) -> datetime:
    """A local time of the recording, such as "2026-01-15 18:16", read in the app's time zone."""
    return datetime.fromisoformat(local).replace(tzinfo=ZoneInfo(get_settings().timezone))


@dataclass(frozen=True)
class DemoFile:
    """A file under ``files/``, or a box of this size that stands for a real design."""

    name: str
    packaged: str | None = None
    box: SizeMm | None = None
    # What the file measures. None: it doesn't say its unit, or is never measured.
    size: SizeMm | None = None
    triangles: int = 12
    # A drawing instead of a model, this large.
    drawing_bytes: int | None = None


@dataclass(frozen=True)
class DemoRevision:
    label: str
    added: str
    notes: str | None = None
    fit: FitResult = FitResult.UNTESTED
    files: tuple[DemoFile, ...] = ()


@dataclass(frozen=True)
class DemoPrint:
    revision: str
    finished: str
    material: str
    colour: str
    grams: str | None
    outcome: PrintOutcome = PrintOutcome.SUCCESS
    copies: int = 1


@dataclass(frozen=True)
class DemoPlate:
    name: str
    # Per colour in slicer order: material, colour and grams (None when unknown).
    channels: tuple[tuple[str, str, str | None], ...]
    # Copies per part; None is the only part of a simple model.
    contents: Mapping[str | None, int] = field(default_factory=lambda: {None: 1})
    duration_s: int | None = None
    number: str | None = None
    from_slicer: bool = False


@dataclass(frozen=True)
class DemoPart:
    name: str
    quantity: int
    kind: PartKind
    filament: Filament


@dataclass(frozen=True)
class DemoModel:
    key: str
    name: str
    added: str
    collection: str | None = None
    opened: str | None = None
    archived: str | None = None
    is_favourite: bool = False

    description: str | None = None
    notes: str | None = None
    is_own: bool = False  # designed by the owner, instead of the next three
    creator: str | None = None
    origin: str | None = None
    licence: str | None = None
    link: str | None = None

    tags: tuple[str, ...] = ()
    accepted_from_ai: tuple[str, ...] = ()
    added_by_ai: tuple[str, ...] = ()
    suggested: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()

    filaments: tuple[Filament, ...] = ()
    # Nobody sliced it: the owner said what it is printed in.
    filaments_entered: bool = False
    quantity: int = 1  # of the only part
    parts: tuple[DemoPart, ...] = ()  # empty: a simple model
    revisions: tuple[DemoRevision, ...] = ()  # the same for each of ``parts``
    files: tuple[DemoFile, ...] = ()  # of the whole model
    plates: tuple[DemoPlate, ...] = ()
    prints: tuple[DemoPrint, ...] = ()


@dataclass(frozen=True)
class DemoSpoolData:
    code: str
    label: str
    material: str
    colour: str
    added: str
    gross_g: Decimal | None = None  # None: never weighed
    tare_g: Decimal | None = None
