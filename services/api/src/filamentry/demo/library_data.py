"""The sample library: 13 models and 3 archived ones.

The five models of docs/handover/fixtures/catalogue.json are as they are there, and the plates of
the enclosure are those of plates.csv; its parts come from docs/design/D10-data.md. The others are
those of docs/design/D1.md, with everything it says about them.

ASSUMPTION(demo-seed): D1 counts makers, sources, licences and tags over all models without saying
which model has which. They are divided here so that every count comes out. The days on which models
were added are chosen too: the "Two-piece sample" in Incoming has to be newer than its twin, so it
stands just before it under "Last opened first".
"""

from decimal import Decimal

from filamentry.core.colours import SWATCHES
from filamentry.demo.data import (
    DemoFile,
    DemoModel,
    DemoPart,
    DemoPlate,
    DemoPrint,
    DemoRevision,
)
from filamentry.library.contracts import Filament, FitResult, PartKind, PrintOutcome, SizeMm


def _filament(material: str, colour: str) -> Filament:
    return Filament(material, colour, SWATCHES[colour])


def _size(x: int, y: int, z: int) -> SizeMm:
    return SizeMm(Decimal(x), Decimal(y), Decimal(z))


def _box(name: str, x: int, y: int, z: int) -> DemoFile:
    size = _size(x, y, z)

    return DemoFile(name, box=size, size=size)


BLACK_PETG = _filament("PETG", "Black")
WHITE_PETG = _filament("PETG", "White")
SAGE_PLA = _filament("PLA", "Sage")

MAKER = "Noordwerk"


# --- Files that are packaged with the app -------------------------------------------------------

# Two half-shells each; the reduced slicer projects hold two tetrahedra.
SLEEVE_A = DemoFile("sleeve-a.stl", "sleeve-a.stl", size=_size(25, 27, 18), triangles=776)
SLEEVE_B = DemoFile("sleeve-b.stl", "sleeve-b.stl", size=_size(25, 27, 12), triangles=776)
UNSLICED = DemoFile("unsliced.3mf", "unsliced.3mf", size=_size(3, 3, 3), triangles=8)
PARTIAL = DemoFile("partial.3mf", "partial.3mf", size=_size(3, 3, 3), triangles=8)
ESTIMATED = DemoFile("estimated.3mf", "estimated.3mf", size=_size(3, 3, 3), triangles=8)


# --- The NAS enclosure --------------------------------------------------------------------------


def _white(grams: str) -> tuple[tuple[str, str, str], ...]:
    return (("PETG", "White", grams),)


def _black(grams: str) -> tuple[tuple[str, str, str], ...]:
    return (("PETG", "Black", grams),)


def _plate(
    number: str,
    name: str,
    channels: tuple[tuple[str, str, str], ...],
    duration_s: int,
    contents: dict[str | None, int],
) -> DemoPlate:
    return DemoPlate(name, channels, contents, duration_s, number=number, from_slicer=True)


ENCLOSURE_PARTS = (
    DemoPart("Frame", 1, PartKind.NEEDED, WHITE_PETG),
    DemoPart("Drive rail", 8, PartKind.NEEDED, WHITE_PETG),
    DemoPart("Rear sleeve", 1, PartKind.NEEDED, BLACK_PETG),
    DemoPart("Front hood", 1, PartKind.NEEDED, BLACK_PETG),
    DemoPart("Grille", 1, PartKind.NEEDED, BLACK_PETG),
    DemoPart("Lower panel", 1, PartKind.NEEDED, BLACK_PETG),
    DemoPart("Upper panel", 1, PartKind.NEEDED, BLACK_PETG),
    DemoPart("Clip test", 1, PartKind.TEST, BLACK_PETG),
    DemoPart("Sleeve test", 1, PartKind.TEST, BLACK_PETG),
    DemoPart("Four-bay gauge", 1, PartKind.TEST, WHITE_PETG),
    DemoPart("Nut holder", 1, PartKind.OPTIONAL, WHITE_PETG),
)

ENCLOSURE_PLATES = (
    _plate(
        "01",
        "Clip and sleeve tests",
        _black("21.54"),
        7791,
        {"Clip test": 1, "Sleeve test": 1},
    ),
    _plate("02", "Short four-bay gauge", _white("47.68"), 10344, {"Four-bay gauge": 1}),
    _plate("03", "First rail pair", _white("41.71"), 9253, {"Drive rail": 2}),
    _plate("04", "Frame", _white("287.40"), 74409, {"Frame": 1}),
    _plate("05", "Rear sleeve", _black("133.14"), 26215, {"Rear sleeve": 1}),
    _plate("06", "Front hood and grille", _black("135.23"), 25644, {"Front hood": 1, "Grille": 1}),
    _plate("07", "Second rail pair", _white("41.71"), 9250, {"Drive rail": 2}),
    _plate("08", "Third rail pair", _white("41.71"), 9250, {"Drive rail": 2}),
    _plate("09", "Fourth rail pair", _white("41.71"), 9250, {"Drive rail": 2}),
    _plate("10", "Lower panel", _black("146.48"), 50306, {"Lower panel": 1}),
    _plate("11", "Upper panel", _black("143.16"), 44165, {"Upper panel": 1}),
    _plate("12", "Optional nut holder", _white("29.10"), 14527, {"Nut holder": 1}),
)

SAMPLE_PLATES = (
    DemoPlate(
        "Plate 1", (("PETG", "Black", "12.50"),), duration_s=1800, number="1", from_slicer=True
    ),
    DemoPlate(
        "Plate 2",
        (("PETG", "Black", "15"), ("PETG", "White", "5")),
        duration_s=3600,
        number="2",
        from_slicer=True,
    ),
)


def _entered(material: str, colour: str, grams: str) -> tuple[DemoPlate, ...]:
    """One plate with the grams that the owner typed."""
    return (DemoPlate("Plate 1", ((material, colour, grams),)),)


# --- The models, in the order of "Last opened first" --------------------------------------------

MODELS = (
    DemoModel(
        key="enclosure",
        name="NAS enclosure",
        added="2026-01-14 19:20",
        opened="2026-01-15 18:05",
        collection="Storage",
        description="Four-bay enclosure that is printed on 12 plates.",
        is_own=True,
        tags=("sleeve",),
        parts=ENCLOSURE_PARTS,
        revisions=(DemoRevision("1", "2026-01-14 19:20"),),
        files=(DemoFile("nas-enclosure.3mf"),),
        plates=ENCLOSURE_PLATES,
    ),
    DemoModel(
        key="sleeve",
        name="Split Ethernet sleeve",
        added="2026-01-08 20:10",
        opened="2026-01-14 20:41",
        collection="Apartment",
        is_favourite=True,
        is_own=True,
        tags=("25 mm", "two halves", "PETG"),
        suggested=("cable management",),
        aliases=("wall pass-through", "muurdoorvoer", "network cable"),
        filaments=(BLACK_PETG,),
        filaments_entered=True,
        revisions=(
            DemoRevision(
                "a", "2026-01-08 20:10", "Lip did not sit flat", FitResult.POOR_FIT, (SLEEVE_A,)
            ),
            DemoRevision(
                "b", "2026-01-11 16:30", "Shorter collar", FitResult.FIT_CONFIRMED, (SLEEVE_B,)
            ),
        ),
        prints=(DemoPrint("b", "2026-01-12 21:35", "PETG", "Black", "12.7"),),
    ),
    DemoModel(
        key="comb",
        name="Cable comb, 7 slots",
        added="2025-12-10 19:00",
        opened="2026-01-13 19:05",
        collection="Workshop",
        is_own=True,
        added_by_ai=("cable",),
        filaments=(_filament("PLA", "Orange"),),
        revisions=(
            DemoRevision("1", "2025-12-10 19:00", files=(_box("cable-comb.stl", 104, 14, 18),)),
        ),
        plates=_entered("PLA", "Orange", "18"),
        prints=(
            DemoPrint("1", "2025-12-12 21:10", "PLA", "Orange", "18"),
            DemoPrint("1", "2025-12-15 20:30", "PLA", "Orange", "18"),
            DemoPrint("1", "2025-12-20 17:45", "PLA", "Orange", "18"),
        ),
    ),
    DemoModel(
        key="hook",
        name="Headphone hook",
        added="2025-11-22 14:00",
        opened="2026-01-12 18:30",
        collection="Apartment",
        is_favourite=True,
        is_own=True,
        tags=("desk",),
        filaments=(SAGE_PLA,),
        revisions=(
            DemoRevision("1", "2025-11-22 14:00", files=(_box("headphone-hook.stl", 34, 95, 60),)),
        ),
        plates=_entered("PLA", "Sage", "31"),
        prints=(
            DemoPrint("1", "2025-11-24 20:15", "PLA", "Sage", "31"),
            DemoPrint("1", "2025-11-28 19:40", "PLA", "Sage", "31"),
        ),
    ),
    DemoModel(
        key="missing",
        name="Fan guard",
        added="2026-01-06 21:00",
        opened="2026-01-10 11:20",
        collection="Storage",
        origin="link only",
        licence="unknown",
        link="https://example.invalid/guard",
        tags=("92 mm",),
        aliases=("grille",),
    ),
    DemoModel(
        key="hub",
        name="Spool hub adapter",
        added="2025-11-10 20:00",
        opened="2026-01-09 20:15",
        collection="Workshop",
        is_favourite=True,
        creator=MAKER,
        licence="CC BY 4.0",
        link="https://example.invalid/spool-hub-adapter",
        tags=("tools",),
        filaments=(_filament("PLA", "Blue"),),
        revisions=(
            DemoRevision(
                "1", "2025-11-10 20:00", files=(_box("spool-hub-adapter.stl", 80, 80, 32),)
            ),
        ),
        plates=_entered("PLA", "Blue", "46"),
        prints=(DemoPrint("1", "2025-11-14 22:05", "PLA", "Blue", "46"),),
    ),
    # The models from here on were never opened: the newest stands first.
    DemoModel(
        key="rail",
        name="NAS drive rail",
        added="2026-01-03 15:00",
        collection="Storage",
        is_own=True,
        tags=("fit test",),
        accepted_from_ai=("PETG",),
        suggested=("bracket",),
        aliases=("disk sled",),
        filaments=(WHITE_PETG,),
        filaments_entered=True,
        revisions=(
            DemoRevision("r1", "2026-01-03 15:00", fit=FitResult.FAILED),
            DemoRevision("r2", "2026-01-05 19:30"),
        ),
        prints=(DemoPrint("r1", "2026-01-04 18:20", "PETG", "White", "23.1", PrintOutcome.FAILED),),
    ),
    DemoModel(
        key="gauge",
        name="Four-bay gauge",
        added="2026-01-02 16:00",
        collection="Storage",
        is_own=True,
        suggested=("holder",),
        filaments=(WHITE_PETG,),
        revisions=(
            DemoRevision("1", "2026-01-02 16:00", files=(_box("four-bay-gauge.stl", 108, 34, 20),)),
        ),
    ),
    DemoModel(
        key="label",
        name="Filament shelf label",
        added="2025-12-30 11:00",
        collection="Workshop",
        is_own=True,
        suggested=("small",),
        filaments=(BLACK_PETG, WHITE_PETG),
        revisions=(
            DemoRevision("1", "2025-12-30 11:00", files=(_box("shelf-label.stl", 80, 26, 3),)),
        ),
        plates=(DemoPlate("Plate 1", (("PETG", "Black", None), ("PETG", "White", None))),),
    ),
    DemoModel(
        key="other",
        name="Two-piece sample",
        added="2025-12-29 10:00",
        collection="Incoming",
        origin="duplicate reference",
        filaments=(BLACK_PETG, WHITE_PETG),
        revisions=(DemoRevision("import1", "2025-12-29 10:00", files=(ESTIMATED,)),),
        plates=SAMPLE_PLATES,
    ),
    DemoModel(
        key="demo",
        name="Two-piece sample",
        added="2025-12-28 10:00",
        collection="Parser tests",
        origin="generated",
        tags=("two plates",),
        suggested=("pyramid",),
        filaments=(BLACK_PETG, WHITE_PETG),
        revisions=(
            DemoRevision("v1", "2025-12-28 10:00", files=(UNSLICED,)),
            DemoRevision("v2", "2025-12-28 10:10", files=(PARTIAL,)),
            DemoRevision("v3", "2025-12-28 10:20", files=(ESTIMATED,)),
        ),
        plates=SAMPLE_PLATES,
    ),
    DemoModel(
        key="bits",
        name="Hex bit tray",
        added="2025-10-30 20:00",
        collection="Workshop",
        creator=MAKER,
        licence="CC BY-NC 4.0",
        link="https://example.invalid/hex-bit-tray",
        tags=("tools",),
        filaments=(_filament("PLA", "Red"),),
        revisions=(
            DemoRevision("1", "2025-10-30 20:00", files=(_box("hex-bit-tray.stl", 110, 50, 30),)),
        ),
        plates=_entered("PLA", "Red", "58"),
        prints=(DemoPrint("1", "2025-11-02 19:15", "PLA", "Red", "58"),),
    ),
    DemoModel(
        key="feet",
        name="Plant pot feet",
        added="2025-10-08 20:00",
        collection="Apartment",
        creator=MAKER,
        licence="CC BY-SA 4.0",
        link="https://example.invalid/plant-pot-feet",
        accepted_from_ai=("plants",),
        filaments=(SAGE_PLA,),
        quantity=3,
        # The file doesn't say its unit, so the size is unknown.
        revisions=(
            DemoRevision(
                "1",
                "2025-10-08 20:00",
                files=(DemoFile("plant-pot-feet.stl", box=_size(30, 30, 15)),),
            ),
        ),
        prints=(DemoPrint("1", "2025-10-11 21:50", "PLA", "Sage", None, copies=3),),
    ),
)

ARCHIVED = (
    DemoModel(
        key="nut",
        name="Hex nut tray",
        added="2025-12-14 13:00",
        archived="2026-01-02 17:30",
        is_own=True,
        filaments=(_filament("PLA", "White"),),
        revisions=(
            DemoRevision("1", "2025-12-14 13:00", files=(_box("hex-nut-tray.stl", 60, 40, 12),)),
        ),
        prints=(DemoPrint("1", "2025-12-16 20:00", "PLA", "White", "14"),),
    ),
    DemoModel(
        key="first-sleeve",
        name="Cable sleeve, first try",
        added="2025-12-08 19:00",
        archived="2025-12-20 18:15",
        notes="Too long for the skirting board.",
        is_own=True,
        tags=("sleeve", "25 mm"),
        filaments=(BLACK_PETG,),
        revisions=(DemoRevision("1", "2025-12-08 19:00", files=(SLEEVE_A,)),),
        files=(DemoFile("sleeve-draft.step", drawing_bytes=412_000),),
        prints=(DemoPrint("1", "2025-12-09 21:00", "PETG", "Black", "15.2"),),
    ),
    DemoModel(
        key="clip",
        name="Desk fan clip",
        added="2025-12-01 20:00",
        archived="2025-12-08 21:00",
        link="https://example.invalid/desk-fan-clip",
    ),
)
