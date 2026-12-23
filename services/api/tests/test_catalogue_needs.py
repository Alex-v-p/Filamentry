"""What a model needs: which of its plates count, and where their grams come from."""

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.imports.contracts import PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import PartKind, PrintOutcome
from filamentry.planner import service as planner
from filamentry.planner.contracts import (
    CannotJudgeCode,
    GramsSource,
    MaterialState,
    ModelNeeds,
)
from tests.test_catalogue_support import BLACK, WHITE, MadeLibrary, MadeModel, made_library, printed
from tests.test_spools_support import add_spool

__all__ = ["made_library"]

pytestmark = pytest.mark.postgres


def needs_of(made_library: MadeLibrary, model: MadeModel) -> ModelNeeds:
    return planner.model_needs(made_library.session, [model.model_id])[model.model_id]


def needed_grams(needs: ModelNeeds) -> list[tuple[GramsSource | None, Decimal | None]]:
    return [(plate.source, plate.total_g) for plate in needs.plates]


# --- Which plates ---------------------------------------------------------------------------------


@pytest.fixture
def rack(made_library: MadeLibrary) -> MadeModel:
    """Needs a frame; has a test print and an optional clip."""
    return made_library.add(
        "Rack",
        BLACK,
        parts={"Frame": PartKind.NEEDED, "Gauge": PartKind.TEST, "Clip": PartKind.OPTIONAL},
    )


def test_only_a_plate_with_nothing_but_optional_parts_can_be_left_out(
    made_library: MadeLibrary, rack: MadeModel
) -> None:
    made_library.plate(rack, "1", {BLACK: "10"}, "Frame", "Clip")
    made_library.plate(rack, "2", {BLACK: "10"}, "Gauge")
    made_library.plate(rack, "3", {BLACK: "10"}, "Clip")

    needs = needs_of(made_library, rack)

    assert [plate.is_optional for plate in needs.plates] == [False, False, True]
    assert [part.name for part in needs.plates[2].parts] == ["Clip"]
    assert needs.parts_without_plate == 0


def test_a_plate_with_unknown_contents_is_needed(
    made_library: MadeLibrary, rack: MadeModel
) -> None:
    made_library.plate(rack, "1", {BLACK: "10"}, contents=())

    needs = needs_of(made_library, rack)

    assert [plate.is_optional for plate in needs.plates] == [False]
    # The frame can be on it, so nobody can say that it is missing.
    assert needs.parts_without_plate == 0


def test_a_needed_part_on_no_plate_has_no_estimate(
    made_library: MadeLibrary, rack: MadeModel
) -> None:
    made_library.plate(rack, "1", {BLACK: "10"}, "Gauge")

    needs = needs_of(made_library, rack)
    [verdict] = planner.check_needs(made_library.session, [needs], loaded_only=False)

    assert needs.parts_without_plate == 1
    assert verdict.reason is not None
    assert verdict.reason.code is CannotJudgeCode.NO_ESTIMATE


def test_a_plate_with_an_older_revision_does_not_count(
    made_library: MadeLibrary, session: Session
) -> None:
    sleeve = made_library.add("Sleeve", BLACK)
    made_library.plate(sleeve, "1", {BLACK: "30"})
    [only] = library.parts_of(session, sleeve.model_id)
    newer = made_library.revise(only.part_id, "2")

    needs = needs_of(made_library, sleeve)
    assert (needs.plates, needs.parts_without_plate) == ((), 1)

    made_library.plate(sleeve, "2", {BLACK: "12"}, contents=(PlateContent(newer, 1),))
    assert needed_grams(needs_of(made_library, sleeve)) == [(GramsSource.SLICER, Decimal(12))]


# --- Where the grams come from --------------------------------------------------------------------


def test_the_estimate_of_a_plate_goes_before_a_print(made_library: MadeLibrary) -> None:
    comb = made_library.add("Comb", ("PLA", "Orange"), good_prints=1)
    comb.last_print = printed(comb, "17")
    made_library.plate(comb, "1", {("PLA", "Orange"): "18"}, source=Provenance.MANUAL)

    assert needed_grams(needs_of(made_library, comb)) == [(GramsSource.ENTERED, Decimal(18))]


def test_without_an_estimate_the_last_good_print_counts_per_copy(
    made_library: MadeLibrary,
) -> None:
    """12.7 g needs 17 g with its spare."""
    sleeve = made_library.add("Sleeve", BLACK, good_prints=1)
    sleeve.last_print = printed(sleeve, "25.4", copies=2)
    add_spool(made_library.session, "Black A", 17)

    needs = needs_of(made_library, sleeve)
    [verdict] = planner.check_needs(made_library.session, [needs], loaded_only=False)

    assert needed_grams(needs) == [(GramsSource.LAST_PRINT, Decimal("12.7"))]
    assert (verdict.state, verdict.plates_fitting) == (MaterialState.FITS, 1)


def test_a_set_takes_the_grams_of_all_its_pieces(made_library: MadeLibrary) -> None:
    feet = made_library.add("Plant pot feet", ("PLA", "Sage"), quantity=3, good_prints=1)
    feet.last_print = printed(feet, "10", copies=2)

    assert needed_grams(needs_of(made_library, feet)) == [(GramsSource.LAST_PRINT, Decimal(15))]


@pytest.mark.parametrize(
    "details",
    [
        {"grams": "12.7", "copies": None},
        {"grams": None},
        {"grams": "23.1", "outcome": PrintOutcome.FAILED},
        {"grams": "23.1", "outcome": PrintOutcome.CANCELLED},
        # Partly good.
        {"grams": "23.1", "copies": 2, "copies_failed": 1},
    ],
)
def test_a_print_that_says_too_little_leaves_the_grams_unknown(
    made_library: MadeLibrary, details: dict[str, object]
) -> None:
    rail = made_library.add("Drive rail", WHITE, good_prints=1)
    rail.last_print = printed(rail, **details)  # type: ignore[arg-type]

    assert needs_of(made_library, rail).plates == ()


def test_grams_of_two_colours_are_never_divided_by_guess(made_library: MadeLibrary) -> None:
    label = made_library.add("Label", BLACK, WHITE, good_prints=1)
    label.last_print = printed(label, "12")

    assert needs_of(made_library, label).plates == ()


def test_a_listed_filament_with_0_g_is_not_needed(made_library: MadeLibrary) -> None:
    comb = made_library.add("Comb", BLACK)
    made_library.plate(comb, "1", {BLACK: "18", WHITE: "0"})

    [plate] = needs_of(made_library, comb).plates

    assert [one.colour_name for one in plate.filaments] == ["Black"]
