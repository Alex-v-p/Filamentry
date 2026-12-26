"""What a model needs: which of its plates count, and where their grams come from."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.catalogue.gram_filter import total_needed
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import EstimateState, NewPlate, PlateContent
from filamentry.imports.models import Estimate, Plate
from filamentry.library import service as library
from filamentry.library.contracts import NewPart, PartKind, PrintOutcome
from filamentry.library.models import Revision
from filamentry.planner import service as planner
from filamentry.planner.contracts import (
    CannotJudgeCode,
    GramsSource,
    MaterialState,
    MaterialVerdict,
    ModelNeeds,
)
from tests.test_catalogue_support import (
    BLACK,
    PRINTED_AT,
    WHITE,
    MadeLibrary,
    MadeModel,
    made_library,
)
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


def test_a_needed_part_on_no_plate_has_no_estimate(
    made_library: MadeLibrary, rack: MadeModel
) -> None:
    made_library.plate(rack, "1", {BLACK: "10"}, "Gauge")

    needs = needs_of(made_library, rack)
    [verdict] = planner.check_needs(made_library.session, [needs], loaded_only=False)

    assert needs.parts_without_plate == 1
    assert verdict.reason is not None
    assert verdict.reason.code is CannotJudgeCode.NO_ESTIMATE


def test_figures_for_an_older_revision_do_not_count(
    made_library: MadeLibrary, session: Session
) -> None:
    sleeve = made_library.add("Sleeve", BLACK)
    made_library.plate(sleeve, "1", {BLACK: "30"})
    [only] = library.parts_of(session, sleeve.model_id)
    newer = made_library.revise(only.part_id, "2")

    # The plate holds the revision in use (D3, E9), and its figures are from the one before.
    needs = needs_of(made_library, sleeve)
    [plate] = needs.plates
    assert (plate.estimate_state, needs.parts_without_plate) == (EstimateState.OLD, 0)
    [verdict] = planner.check_needs(session, [needs], loaded_only=False)
    assert verdict.reason is not None and verdict.reason.code is CannotJudgeCode.OLD_ESTIMATE

    made_library.plate(sleeve, "2", {BLACK: "12"}, contents=(PlateContent(newer, 1),))
    states = [plate.estimate_state for plate in needs_of(made_library, sleeve).plates]
    assert states == [EstimateState.OLD, EstimateState.CURRENT]


def test_a_needed_part_without_a_revision_is_not_left_out_silently(
    made_library: MadeLibrary, session: Session
) -> None:
    box = made_library.add("Box", BLACK, parts={"Lid": PartKind.NEEDED})
    library.add_part(session, OWNER, NewPart(box.model_id, "Bottom"))
    made_library.plate(box, "1", {BLACK: "10"}, "Lid")
    add_spool(session, "Black A", 500)

    needs = needs_of(made_library, box)
    [verdict] = planner.check_needs(session, [needs], loaded_only=False)

    assert needs.parts_without_plate == 1
    assert not total_needed(needs).is_complete
    assert verdict.state is MaterialState.CANNOT_JUDGE


def _archive_only_revision(made_library: MadeLibrary, model: MadeModel, part: str) -> None:
    revision = made_library.session.get_one(Revision, model.revisions[part])
    library.update_revision(
        made_library.session,
        OWNER,
        revision.id,
        version=revision.version,
        label=revision.label,
        notes=None,
        archived=True,
    )


@pytest.mark.parametrize("is_on_a_plate", [True, False])
def test_a_needed_part_of_which_the_only_revision_is_archived_has_no_plate(
    made_library: MadeLibrary, is_on_a_plate: bool
) -> None:
    box = made_library.add("Box", BLACK, parts={"Lid": PartKind.NEEDED, "Bottom": PartKind.NEEDED})
    made_library.plate(box, "1", {BLACK: "10"}, "Lid")

    if is_on_a_plate:
        made_library.plate(box, "2", {BLACK: "10"}, "Bottom")

    _archive_only_revision(made_library, box, "Bottom")

    needs = needs_of(made_library, box)
    verdict = _verdict_with_enough_filament(made_library, needs)

    assert [plate.parts[0].name for plate in needs.plates] == ["Lid"]
    assert needs.parts_without_plate == 1
    assert not total_needed(needs).is_complete
    assert (verdict.state, verdict.plates_fitting) == (MaterialState.CANNOT_JUDGE, None)


@pytest.mark.parametrize("part", ["Gauge", "Clip"])
def test_a_plate_with_an_archived_test_or_optional_part_is_not_printed(
    made_library: MadeLibrary, rack: MadeModel, part: str
) -> None:
    """The model needs neither of them, so the rest can still be told."""
    made_library.plate(rack, "1", {BLACK: "10"}, "Frame")
    made_library.plate(rack, "2", {BLACK: "10"}, part)
    _archive_only_revision(made_library, rack, part)

    needs = needs_of(made_library, rack)
    verdict = _verdict_with_enough_filament(made_library, needs)

    assert [plate.parts[0].name for plate in needs.plates] == ["Frame"]
    assert needs.parts_without_plate == 0
    assert (verdict.state, verdict.plates_fitting) == (MaterialState.FITS, 1)


def test_a_needed_part_beside_an_archived_optional_one_needs_a_new_slice(
    made_library: MadeLibrary, rack: MadeModel
) -> None:
    made_library.plate(rack, "1", {BLACK: "10"}, "Frame", "Clip")
    _archive_only_revision(made_library, rack, "Clip")

    needs = needs_of(made_library, rack)

    assert (needs.plates, needs.parts_without_plate) == ((), 1)


# --- Plates of which not everything is known -----------------------------------------------------


def _verdict_with_enough_filament(made_library: MadeLibrary, needs: ModelNeeds) -> MaterialVerdict:
    add_spool(made_library.session, "Black A", 900)
    [verdict] = planner.check_needs(made_library.session, [needs], loaded_only=False)

    return verdict


def _add_unknown_object(made_library: MadeLibrary, plate_id: UUID) -> None:
    """The plate also holds something that nobody linked to a part yet."""
    plate = made_library.session.get_one(Plate, plate_id)
    plate.unassigned_objects = ["Object 2"]
    made_library.session.flush()


def test_a_missing_piece_may_be_the_unlinked_object_so_nobody_can_tell(
    made_library: MadeLibrary,
) -> None:
    feet = made_library.add("Plant pot feet", BLACK, quantity=3)
    plate_id = made_library.plate(feet, "1", {BLACK: "10"})
    _add_unknown_object(made_library, plate_id)

    needs = needs_of(made_library, feet)
    verdict = _verdict_with_enough_filament(made_library, needs)

    # Printing it three times is one way, but it may hold all three already.
    assert [plate.times for plate in needs.plates] == [1]
    assert needs.parts_without_plate == 1
    assert not total_needed(needs).is_complete
    assert (verdict.state, verdict.plates_fitting) == (MaterialState.CANNOT_JUDGE, None)


def test_a_part_without_a_revision_is_missing_also_beside_a_plate_with_unknown_contents(
    made_library: MadeLibrary, session: Session
) -> None:
    box = made_library.add("Box", BLACK, parts={"Lid": PartKind.NEEDED})
    library.add_part(session, OWNER, NewPart(box.model_id, "Bottom"))
    made_library.plate(box, "1", {BLACK: "10"}, "Lid")
    made_library.plate(box, "2", {BLACK: "10"}, contents=())

    needs = needs_of(made_library, box)
    verdict = _verdict_with_enough_filament(made_library, needs)

    assert needs.parts_without_plate == 1
    assert not total_needed(needs).is_complete
    assert verdict.state is MaterialState.CANNOT_JUDGE


def test_a_model_with_nothing_linked_on_its_plate_cannot_be_told(
    made_library: MadeLibrary,
) -> None:
    comb = made_library.add("Comb", BLACK)
    made_library.plate(comb, "1", {BLACK: "10"}, contents=())

    verdict = _verdict_with_enough_filament(made_library, needs_of(made_library, comb))

    assert verdict.state is MaterialState.CANNOT_JUDGE


def test_an_unlinked_object_changes_nothing_when_every_needed_piece_is_found(
    made_library: MadeLibrary,
) -> None:
    comb = made_library.add("Comb", BLACK)
    plate_id = made_library.plate(comb, "1", {BLACK: "10"})
    _add_unknown_object(made_library, plate_id)

    needs = needs_of(made_library, comb)

    assert total_needed(needs).is_complete
    assert _verdict_with_enough_filament(made_library, needs).state is MaterialState.FITS


# --- How many pieces ------------------------------------------------------------------------------


def test_a_plate_with_one_piece_of_a_set_of_3_is_needed_three_times(
    made_library: MadeLibrary, session: Session
) -> None:
    feet = made_library.add("Plant pot feet", BLACK, quantity=3)
    made_library.plate(feet, "1", {BLACK: "10"})
    add_spool(session, "Black A", 20)

    needs = needs_of(made_library, feet)
    [verdict] = planner.check_needs(session, [needs], loaded_only=False)

    assert [plate.times for plate in needs.plates] == [3]
    assert total_needed(needs).known_g == Decimal(30)
    assert verdict.state is MaterialState.DOES_NOT_FIT


@pytest.mark.parametrize(
    ("copies", "times", "parts_without_plate"),
    [
        ((2,), [2], 0),
        ((3,), [1], 0),
        ((1, 2), [1, 1], 0),
        # Which of the two is printed again isn't known.
        ((1, 1), [1, 1], 1),
    ],
)
def test_the_pieces_on_the_plates_are_compared_with_the_set(
    made_library: MadeLibrary, copies: tuple[int, ...], times: list[int], parts_without_plate: int
) -> None:
    feet = made_library.add("Plant pot feet", BLACK, quantity=3)

    for number, count in enumerate(copies, start=1):
        contents = (PlateContent(feet.revisions[None], count),)
        made_library.plate(feet, str(number), {BLACK: "10"}, contents=contents)

    needs = needs_of(made_library, feet)

    assert [plate.times for plate in needs.plates] == times
    assert needs.parts_without_plate == parts_without_plate
    assert total_needed(needs).is_complete is (parts_without_plate == 0)


def test_a_plate_with_several_parts_counts_as_often_as_the_part_that_needs_it_most(
    made_library: MadeLibrary, session: Session
) -> None:
    kit = made_library.add("Kit", BLACK, parts={"Rail": PartKind.NEEDED, "Cap": PartKind.NEEDED})
    [rail] = [one for one in library.parts_of(session, kit.model_id) if one.name == "Rail"]
    library.update_part(session, OWNER, rail.part_id, quantity=3)
    made_library.plate(kit, "1", {BLACK: "10"}, "Rail", "Cap")

    needs = needs_of(made_library, kit)

    assert [plate.times for plate in needs.plates] == [3]
    assert total_needed(needs).known_g == Decimal(30)
    assert (needs.short_parts, needs.pieces_not_counted) == ((), 0)


def test_too_few_pieces_on_several_plates_name_the_first_short_part_and_count_the_rest(
    made_library: MadeLibrary, session: Session
) -> None:
    kit = made_library.add("Kit", BLACK, parts={"Rail": PartKind.NEEDED, "Cap": PartKind.NEEDED})

    for one in library.parts_of(session, kit.model_id):
        if one.name in ("Rail", "Cap"):
            library.update_part(session, OWNER, one.part_id, quantity=3)

    made_library.plate(kit, "1", {BLACK: "10"}, "Rail", "Cap")
    made_library.plate(kit, "2", {BLACK: "10"}, "Rail", "Cap")

    needs = needs_of(made_library, kit)

    assert [(part.name, part.pieces_held, part.pieces_needed) for part in needs.short_parts] == [
        ("Rail", 2, 3),
        ("Cap", 2, 3),
    ]
    assert needs.pieces_not_counted == 2
    total = total_needed(needs)
    assert (total.known_g, total.pieces_not_counted, total.is_complete) == (Decimal(20), 2, False)


def test_a_model_with_only_one_part_gives_no_part_name(made_library: MadeLibrary) -> None:
    feet = made_library.add("Plant pot feet", BLACK, quantity=3)
    made_library.plate(feet, "1", {BLACK: "10"})
    made_library.plate(feet, "2", {BLACK: "10"})

    [short] = needs_of(made_library, feet).short_parts

    assert (short.name, short.pieces_held, short.pieces_needed) == (None, 2, 3)


def test_a_short_part_is_named_beside_an_optional_part(
    made_library: MadeLibrary, session: Session
) -> None:
    kit = made_library.add("Kit", BLACK, parts={"Rail": PartKind.NEEDED, "Clip": PartKind.OPTIONAL})
    [rail] = [one for one in library.parts_of(session, kit.model_id) if one.name == "Rail"]
    library.update_part(session, OWNER, rail.part_id, quantity=3)
    made_library.plate(kit, "1", {BLACK: "10"}, "Rail")
    made_library.plate(kit, "2", {BLACK: "10"}, "Rail")

    [short] = needs_of(made_library, kit).short_parts

    assert short.name == "Rail"


def test_a_needed_plate_is_not_printed_again_for_an_optional_part(
    made_library: MadeLibrary, session: Session, rack: MadeModel
) -> None:
    [clip] = [one for one in library.parts_of(session, rack.model_id) if one.name == "Clip"]
    library.update_part(session, OWNER, clip.part_id, quantity=2)
    made_library.plate(rack, "1", {BLACK: "10"}, "Frame", "Clip")

    assert [plate.times for plate in needs_of(made_library, rack).plates] == [1]


# --- Where the grams come from --------------------------------------------------------------------


def test_the_estimate_of_a_plate_goes_before_a_print(made_library: MadeLibrary) -> None:
    comb = made_library.add("Comb", ("PLA", "Orange"))
    made_library.printed(comb, "17")
    made_library.plate(comb, "1", {("PLA", "Orange"): "18"}, source=Provenance.MANUAL)

    assert needed_grams(needs_of(made_library, comb)) == [(GramsSource.ENTERED, Decimal(18))]


def test_without_an_estimate_the_last_good_print_counts_per_copy(
    made_library: MadeLibrary,
) -> None:
    """12.7 g needs 17 g with its spare."""
    sleeve = made_library.add("Sleeve", BLACK)
    made_library.printed(sleeve, "25.4", copies=2)
    add_spool(made_library.session, "Black A", 17)

    needs = needs_of(made_library, sleeve)
    [verdict] = planner.check_needs(made_library.session, [needs], loaded_only=False)

    assert needed_grams(needs) == [(GramsSource.LAST_PRINT, Decimal("12.7"))]
    assert (verdict.state, verdict.plates_fitting) == (MaterialState.FITS, 1)


def test_grams_of_the_last_print_name_no_plate_although_the_file_has_one(
    made_library: MadeLibrary,
) -> None:
    """A verdict that names a plate asks for its colour, and this one has no estimate."""
    sleeve = made_library.add("Sleeve", ("PETG", None))
    made_library.printed(sleeve, "12.7")
    imports.create_plate(
        made_library.session,
        OWNER,
        NewPlate(
            model_id=sleeve.model_id,
            name="Plate 1",
            contents=(PlateContent(sleeve.revisions[None], 1),),
        ),
    )

    needs = needs_of(made_library, sleeve)
    [verdict] = planner.check_needs(made_library.session, [needs], loaded_only=False)

    assert needed_grams(needs) == [(GramsSource.LAST_PRINT, Decimal("12.7"))]
    assert verdict.reason is not None
    assert (verdict.reason.code, verdict.reason.plate) == (CannotJudgeCode.NO_COLOUR, None)


def test_a_failed_print_after_a_good_one_changes_nothing(made_library: MadeLibrary) -> None:
    sleeve = made_library.add("Sleeve", BLACK)
    made_library.printed(sleeve, "12.7")
    made_library.printed(
        sleeve, "3", outcome=PrintOutcome.FAILED, finished_at=PRINTED_AT + timedelta(days=1)
    )

    needs = needs_of(made_library, sleeve)

    assert needed_grams(needs) == [(GramsSource.LAST_PRINT, Decimal("12.7"))]


def test_a_set_takes_the_grams_of_all_its_pieces(made_library: MadeLibrary) -> None:
    feet = made_library.add("Plant pot feet", ("PLA", "Sage"), quantity=3)
    made_library.printed(feet, "10", copies=2)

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
    rail = made_library.add("Drive rail", WHITE)
    made_library.printed(rail, **details)  # type: ignore[arg-type]

    assert needs_of(made_library, rail).plates == ()


def test_grams_of_two_colours_are_never_divided_by_guess(made_library: MadeLibrary) -> None:
    label = made_library.add("Label", BLACK, WHITE)
    made_library.printed(label, "12")

    assert needs_of(made_library, label).plates == ()


def test_a_listed_filament_with_0_g_is_not_needed(made_library: MadeLibrary) -> None:
    comb = made_library.add("Comb", BLACK)
    made_library.plate(comb, "1", {BLACK: "18", WHITE: "0"})

    [plate] = needs_of(made_library, comb).plates

    assert [one.colour_name for one in plate.filaments] == ["Black"]


@pytest.mark.parametrize(("stated", "counts"), [("40", "40"), ("15", "20")])
def test_the_higher_figure_counts_when_the_total_and_the_filament_disagree(
    made_library: MadeLibrary, session: Session, stated: str, counts: str
) -> None:
    comb = made_library.add("Comb", BLACK)
    made_library.plate(comb, "1", {BLACK: "20"})
    session.scalars(select(Estimate)).one().total_grams = Decimal(stated)
    session.flush()

    assert needed_grams(needs_of(made_library, comb)) == [(GramsSource.SLICER, Decimal(counts))]
