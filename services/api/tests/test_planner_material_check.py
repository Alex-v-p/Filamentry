""" "Fits filament on hand", without a database (docs/design/D1.md, "Filters").

The spools and models are those of the demo at 18:16: "Two-tone label" prints from Black A and White
with unknown grams, slot 3 is empty and nobody set slot 4.
"""

from dataclasses import replace
from decimal import Decimal
from itertools import count
from uuid import UUID, uuid5

import pytest
from sqlalchemy.orm import Session

from filamentry.imports.contracts import EstimateState
from filamentry.planner import service as planner
from filamentry.planner.contracts import (
    CannotJudgeCode,
    FilamentNeed,
    GramsSource,
    MaterialState,
    MaterialVerdict,
    ModelNeeds,
    PartRef,
    PlateNeed,
    PlateRef,
    PrintRef,
    ShortPart,
    SlotRef,
    SpoolRef,
)
from filamentry.planner.engine.meter import Meter
from filamentry.planner.material_check import judge
from filamentry.planner.on_hand import OnHand, SpoolOnHand
from filamentry.printer.contracts import PrintEnd
from filamentry.spools.contracts import SlotKind
from tests.filament_scene import Scene, enclosure_scene

FITS, CANNOT_JUDGE, DOES_NOT_FIT = (
    MaterialState.FITS,
    MaterialState.CANNOT_JUDGE,
    MaterialState.DOES_NOT_FIT,
)
SPACE = UUID("019b76da-a800-7000-8000-00000000cafe")
LABEL = PrintRef(uuid5(SPACE, "label"), "Two-tone label", PrintEnd.RUNNING)
SLOT_4 = SlotRef(SlotKind.FEEDER, 4)


def named(name: str) -> UUID:
    return uuid5(SPACE, name)


# --- The demo -----------------------------------------------------------------------------------


def spool(
    label: str,
    free: str | None,
    *,
    material: str = "PETG",
    at_most: str | None = None,
    used_by: PrintRef | None = None,
    is_loaded: bool = False,
) -> SpoolOnHand:
    """``free`` None: never weighed. With ``used_by`` it is what the spool has at most."""
    amount = None if free is None else Decimal(free)

    return SpoolOnHand(
        ref=SpoolRef(named(label), label, None),
        material=material,
        colour_name=label.split()[0],
        free_g=amount if used_by is None else Decimal(0),
        at_most_g=amount if at_most is None else Decimal(at_most),
        is_loaded=is_loaded,
        used_by=used_by,
    )


SPOOLS = (
    spool("Black A", "192", used_by=LABEL, is_loaded=True),
    spool("Black B", "158"),
    spool("Black C", "176"),
    spool("Black D", "164"),
    spool("White", "584", used_by=LABEL, is_loaded=True),
    spool("Orange 1", "612", material="PLA"),
    spool("Sage 1", None, material="PLA"),
)
DEMO = OnHand(SPOOLS)
LOADED = OnHand(SPOOLS, unknown_slots=(SLOT_4,), loaded_only=True)


def with_spool(on_hand: OnHand, label: str, **changes: object) -> OnHand:
    return replace(
        on_hand,
        spools=tuple(
            replace(one, **changes) if one.ref.label == label else one  # type: ignore[arg-type]
            for one in on_hand.spools
        ),
    )


def plate(
    number: str,
    *colours: tuple[str | None, str | None, str | None],
    optional: str | None = None,
    state: EstimateState | None = EstimateState.CURRENT,
    waste_missing: bool = False,
) -> PlateNeed:
    """Colours as (material, colour, grams). ``optional`` names the optional part on it."""
    filaments = tuple(
        FilamentNeed(channel, material, colour, None, None if grams is None else Decimal(grams))
        for channel, (material, colour, grams) in enumerate(colours, start=1)
    )

    return PlateNeed(
        plate=PlateRef(named(f"plate {number}"), f"Plate {number}", number),
        is_optional=optional is not None,
        parts=() if optional is None else (PartRef(named(optional), optional),),
        filaments=filaments,
        source=GramsSource.SLICER if filaments else None,
        estimate_state=state if filaments else None,
        waste_missing=waste_missing,
    )


def model(*plates: PlateNeed, has_file: bool = True, without_plate: int = 0) -> ModelNeeds:
    return ModelNeeds(named("model"), True, has_file, plates, without_plate)


def black(grams: str) -> tuple[str, str, str]:
    return ("PETG", "Black", grams)


def white(grams: str) -> tuple[str, str, str]:
    return ("PETG", "White", grams)


ENCLOSURE_PLATES = (
    plate("01", black("21.54")),
    plate("02", white("47.68")),
    plate("03", white("41.71")),
    plate("04", white("287.40")),
    plate("05", black("133.14")),
    plate("06", black("135.23")),
    plate("07", white("41.71")),
    plate("08", white("41.71")),
    plate("09", white("41.71")),
    plate("10", black("146.48")),
    plate("11", black("143.16")),
    plate("12", white("29.10"), optional="Nut holder"),
)
ENCLOSURE = model(*ENCLOSURE_PLATES)
SLEEVE = model(plate("1", black("12.7")))
TWO_PIECE = model(plate("1", black("12.50")), plate("2", black("15"), white("5")))
COMB = model(plate("1", ("PLA", "Orange", "18")))
HOOK = model(plate("1", ("PLA", "Sage", "31")))
HUB = model(plate("1", ("PLA", "Blue", "46")))
TRAY = model(plate("1", ("PLA", "Red", "58")))
NO_FILE = model(has_file=False)
NO_ESTIMATE = model(without_plate=1)

DEMO_MODELS = {
    "NAS enclosure": ENCLOSURE,
    "Split Ethernet sleeve": SLEEVE,
    "Cable comb": COMB,
    "Headphone hook": HOOK,
    "Fan guard": NO_FILE,
    "Spool hub adapter": HUB,
    "NAS drive rail": NO_FILE,
    "Four-bay gauge": NO_ESTIMATE,
    "Filament shelf label": NO_ESTIMATE,
    "Two-piece sample": TWO_PIECE,
    "Hex bit tray": TRAY,
    "Plant pot feet": NO_ESTIMATE,
    "Two-piece sample in Incoming": TWO_PIECE,
}


def ask(needs: ModelNeeds, on_hand: OnHand = DEMO) -> MaterialVerdict:
    return judge(needs, on_hand, Meter(10**7))


def in_sections(on_hand: OnHand) -> tuple[set[str], set[str], set[str]]:
    states = {name: ask(needs, on_hand).state for name, needs in DEMO_MODELS.items()}

    return (
        {name for name, state in states.items() if state is FITS},
        {name for name, state in states.items() if state is CANNOT_JUDGE},
        {name for name, state in states.items() if state is DOES_NOT_FIT},
    )


# --- The 13 models of the demo ------------------------------------------------------------------


def test_free_filament_without_a_plan_gives_2_9_and_2() -> None:
    fits, _, does_not_fit = in_sections(DEMO)

    assert fits == {"Cable comb", "Split Ethernet sleeve"}
    assert does_not_fit == {"Spool hub adapter", "Hex bit tray"}


def test_only_spools_in_the_printer_without_a_plan_gives_0_10_and_3() -> None:
    fits, cannot_judge, does_not_fit = in_sections(LOADED)

    assert fits == set()
    assert len(cannot_judge) == 10
    assert does_not_fit == {"NAS enclosure", "Spool hub adapter", "Hex bit tray"}


def test_c47_the_reasons_with_only_spools_in_the_printer() -> None:
    comb = ask(COMB, LOADED)
    assert comb.reason is not None
    assert comb.reason.code is CannotJudgeCode.SLOT_UNKNOWN
    assert comb.reason.slot == SLOT_4
    assert (comb.reason.material, comb.reason.colour_name) == ("PLA", "Orange")
    assert comb.reason.needed_g == 23

    enclosure = ask(ENCLOSURE, LOADED).shortfall
    assert enclosure is not None and enclosure.plate is not None and enclosure.spool is not None
    assert (enclosure.plate.number, enclosure.spool.label) == ("06", "Black A")
    assert (enclosure.short_g, enclosure.at_least) == (Decimal(132), True)
    assert ask(ENCLOSURE, LOADED).other_spool_has_enough


def test_c47_slot_4_set_to_empty() -> None:
    empty = replace(LOADED, unknown_slots=())

    comb = ask(COMB, empty)
    assert comb.state is DOES_NOT_FIT
    assert comb.other_spool_has_enough
    assert comb.shortfall is not None
    assert (comb.shortfall.spool, comb.shortfall.needed_g) == (None, Decimal(23))

    # Sage 1 isn't in the printer, so that it was never weighed is no reason any more.
    assert ask(HOOK, empty).state is DOES_NOT_FIT
    assert not ask(HOOK, empty).other_spool_has_enough


def test_c47_slot_4_set_to_orange() -> None:
    orange = with_spool(replace(LOADED, unknown_slots=()), "Orange 1", is_loaded=True)

    assert ask(COMB, orange).state is FITS
    assert ask(HOOK, orange).state is DOES_NOT_FIT


def test_a_spool_that_was_never_weighed_goes_before_the_unknown_slot() -> None:
    reason = ask(HOOK, LOADED).reason

    assert reason is not None and reason.spool is not None
    assert (reason.code, reason.spool.label) == (CannotJudgeCode.NEVER_WEIGHED, "Sage 1")
    assert reason.is_only_spool


def test_one_unknown_slot_cannot_hold_two_spools() -> None:
    two_colours = model(plate("1", ("PLA", "Orange", "18"), ("PETG", "Black", "160")))
    on_hand = with_spool(LOADED, "Black A", is_loaded=False)

    assert ask(two_colours, on_hand).state is DOES_NOT_FIT

    more = replace(on_hand, unknown_slots=(SLOT_4, SlotRef(SlotKind.EXTERNAL, None)))
    reason = ask(two_colours, more).reason

    assert reason is not None
    assert (reason.code, reason.slot) == (CannotJudgeCode.SLOT_UNKNOWN, SLOT_4)


BLUE_PLATE = plate("1", ("PETG", "Blue", "10"))
RED_PLATE = plate("2", ("PETG", "Red", "10"))


@pytest.mark.parametrize(
    ("plates", "code", "colour"),
    [
        # Blue was weighed, so what is unknown about it is the slot, and the print that uses it.
        ((BLUE_PLATE, RED_PLATE), CannotJudgeCode.SLOT_UNKNOWN, "Blue"),
        ((RED_PLATE, BLUE_PLATE), CannotJudgeCode.NEVER_WEIGHED, "Red"),
    ],
)
def test_the_reason_is_about_the_filament_of_the_plate_that_fails(
    plates: tuple[PlateNeed, ...], code: CannotJudgeCode, colour: str
) -> None:
    """Any two of the three unknowns are enough here, and none of them is by itself."""
    on_hand = OnHand(
        (
            spool("Red A", None, is_loaded=True),
            spool("Blue A", "100", used_by=LABEL, is_loaded=True),
            spool("Red B", "100"),
            spool("Blue B", "100"),
        ),
        unknown_slots=(SLOT_4,),
        loaded_only=True,
    )

    reason = ask(model(*plates), on_hand).reason

    assert reason is not None
    assert (reason.code, reason.colour_name) == (code, colour)


def test_a_reason_about_another_plate_than_the_one_that_fails_first() -> None:
    """The one unknown slot can help Red or Blue. Only weighing Red A solves both."""
    on_hand = OnHand(
        (spool("Red A", None, is_loaded=True), spool("Red B", "100"), spool("Blue B", "100")),
        unknown_slots=(SLOT_4,),
        loaded_only=True,
    )

    for plates in ((RED_PLATE, BLUE_PLATE), (BLUE_PLATE, RED_PLATE)):
        reason = ask(model(*plates), on_hand).reason

        assert reason is not None and reason.spool is not None
        assert (reason.code, reason.spool.label) == (CannotJudgeCode.NEVER_WEIGHED, "Red A")


def test_slots_that_the_printer_never_reported_can_hold_every_spool() -> None:
    two_colours = model(plate("1", ("PLA", "Orange", "18"), black("100")))
    unreported = OnHand(SPOOLS, loaded_only=True, has_unreported_slots=True)

    reason = ask(two_colours, unreported).reason

    assert reason is not None
    assert (reason.code, reason.slot) == (
        CannotJudgeCode.SLOT_UNKNOWN,
        SlotRef(SlotKind.UNKNOWN, None),
    )
    # No slot can hold a spool that doesn't exist.
    assert ask(HUB, unreported).state is DOES_NOT_FIT


# --- Each spool is judged on its own ------------------------------------------------------------


def free(**amounts: str) -> OnHand:
    """Spools that nothing else uses, by label with an underscore."""
    return OnHand(tuple(spool(label.replace("_", " "), grams) for label, grams in amounts.items()))


FIVE_SPOOLS = free(Black_A="192", Black_B="158", Black_C="176", Black_D="164", White="584")


def test_plates_1_to_11_fit_and_the_nut_holder_is_16_g_short() -> None:
    verdict = ask(ENCLOSURE, FIVE_SPOOLS)

    assert verdict.state is FITS
    assert [part.name for part in verdict.left_out_optional] == ["Nut holder"]
    assert (verdict.plates_fitting, verdict.plates_total) == (11, 12)
    optional_shortfall = verdict.left_out_shortfall
    assert optional_shortfall is not None
    assert optional_shortfall.plate is not None and optional_shortfall.spool is not None
    assert (optional_shortfall.plate.number, optional_shortfall.spool.label) == ("12", "White")
    assert optional_shortfall.short_g == Decimal(16)

    needed = model(*ENCLOSURE_PLATES[:11], replace(ENCLOSURE_PLATES[11], is_optional=False))
    shortfall = ask(needed, FIVE_SPOOLS).shortfall

    assert shortfall is not None and shortfall.plate is not None and shortfall.spool is not None
    assert (shortfall.plate.number, shortfall.spool.label) == ("12", "White")
    assert (shortfall.short_g, shortfall.at_least) == (Decimal(16), False)


def test_an_optional_plate_can_be_short_across_two_channels_sharing_one_spool() -> None:
    needs = model(
        plate("01", white("5")),
        plate("02", black("10"), black("10"), optional="Nut holder"),
    )

    verdict = ask(needs, free(Black_A="14", White="50"))

    assert verdict.state is FITS
    shortfall = verdict.left_out_shortfall
    assert shortfall is not None and shortfall.spool is not None
    assert (shortfall.spool.label, shortfall.short_g) == ("Black A", Decimal(14))


def test_two_whites_of_292_g_are_not_one_of_584_g() -> None:
    on_hand = free(
        Black_A="192", Black_B="158", Black_C="176", Black_D="164", White_1="292", White_2="292"
    )
    verdict = ask(model(*ENCLOSURE_PLATES[:11]), on_hand)

    assert verdict.state is DOES_NOT_FIT
    assert verdict.shortfall is not None and verdict.shortfall.plate is not None
    assert (verdict.shortfall.plate.number, verdict.shortfall.short_g) == ("04", Decimal(22))


def test_every_colour_has_its_own_spare() -> None:
    """15 g and 5 g reserve 20 and 9 g, never 25 together."""
    two_colours = model(plate("1", black("15"), white("5")))

    assert ask(two_colours, free(Black_A="20", White="9")).state is FITS
    assert ask(two_colours, free(Black_A="19", White="9")).state is DOES_NOT_FIT
    assert ask(two_colours, free(Black_A="20", White="8")).state is DOES_NOT_FIT


def test_plates_that_share_a_spool_use_it_up_together() -> None:
    twice = model(plate("1", black("12.7")), plate("2", black("12.7")))

    assert ask(twice, free(Black_A="34")).state is FITS
    verdict = ask(twice, free(Black_A="33"))
    assert verdict.state is DOES_NOT_FIT
    assert verdict.shortfall is not None and verdict.shortfall.plate is not None
    assert (verdict.shortfall.plate.number, verdict.shortfall.short_g) == ("2", Decimal(1))


def test_material_and_colour_must_both_match_without_capitals() -> None:
    assert ask(model(plate("1", ("petg", "BLACK", "10"))), free(Black_A="100")).state is FITS
    assert ask(model(plate("1", ("PLA", "Black", "10"))), free(Black_A="100")).state is DOES_NOT_FIT


def test_c10_little_left_is_told_and_a_better_division_goes_first() -> None:
    barely = ask(SLEEVE, free(Black_A="18")).least_left
    assert barely is not None
    assert (barely.spool.label, barely.free_g, barely.needed_g, barely.left_g) == (
        "Black A",
        Decimal(18),
        Decimal(17),
        Decimal(1),
    )

    roomy = ask(SLEEVE, free(Black_A="18", Black_B="158")).least_left
    assert roomy is not None
    assert (roomy.spool.label, roomy.left_g) == ("Black B", Decimal(141))


def test_the_tightest_spool_of_several_colours_is_named() -> None:
    left = ask(
        model(plate("1", black("15"), white("5"))), free(Black_A="100", White="30")
    ).least_left

    assert left is not None
    assert (left.spool.label, left.left_g) == ("White", Decimal(21))


# --- A print outside the plan holds a spool -----------------------------------------------------


def in_use(free_elsewhere: str, at_most: str = "18") -> OnHand:
    return OnHand((spool("Black A", at_most, used_by=LABEL), spool("Black C", free_elsewhere)))


def test_another_spool_with_enough_is_simply_used() -> None:
    assert ask(SLEEVE, in_use("17")).state is FITS


def test_c10_the_spool_in_use_could_have_had_enough() -> None:
    reason = ask(SLEEVE, in_use("14")).reason

    assert reason is not None and reason.spool is not None
    assert (reason.code, reason.spool.label) == (CannotJudgeCode.SPOOL_IN_USE, "Black A")
    assert (reason.needed_g, reason.print) == (Decimal(17), LABEL)


def test_c10_the_shortfall_is_that_of_the_best_spool_that_can_be_used_now() -> None:
    on_hand = OnHand(
        (
            spool("Black A", "18", used_by=LABEL),
            spool("Black B", "8"),
            spool("Black C", "14"),
            spool("Black D", "6"),
            spool("White", "19", used_by=LABEL),
        )
    )
    shortfall = ask(TWO_PIECE, on_hand).shortfall

    assert shortfall is not None and shortfall.plate is not None and shortfall.spool is not None
    assert (shortfall.plate.number, shortfall.spool.label) == ("2", "Black C")
    assert (shortfall.short_g, shortfall.at_least) == (Decimal(6), False)


def test_c10_the_only_spool_is_in_use_so_it_is_at_least_that_short() -> None:
    needed = model(*(replace(one, is_optional=False) for one in ENCLOSURE_PLATES))
    shortfall = ask(needed, with_spool(FIVE_SPOOLS, "White", free_g=Decimal(0), used_by=LABEL))
    assert shortfall.shortfall is not None and shortfall.shortfall.plate is not None

    assert shortfall.state is DOES_NOT_FIT
    assert (shortfall.shortfall.plate.number, shortfall.shortfall.short_g) == ("12", Decimal(16))
    assert shortfall.shortfall.at_least


def test_plates_that_cannot_be_told_leave_the_number_of_plates_unknown() -> None:
    assert ask(ENCLOSURE).plates_fitting is None
    assert ask(COMB).plates_fitting == 1
    assert ask(HUB).plates_fitting == 0


def test_the_number_of_plates_counts_every_spool_also_with_only_the_loaded_ones() -> None:
    not_loaded = replace(FIVE_SPOOLS, loaded_only=True)
    verdict = ask(ENCLOSURE, not_loaded)

    assert (verdict.state, verdict.plates_fitting) == (DOES_NOT_FIT, 11)


def test_a_plate_of_two_colours_never_hides_two_plates_that_fit_together() -> None:
    """The lightest plate takes from both spools, and then neither of the others fits."""
    needs = model(
        plate("1", black("8"), white("8")), plate("2", black("20")), plate("3", white("20"))
    )

    # 12 g and 25 g with their spare.
    assert ask(needs, free(Black="25", White="25")).plates_fitting == 2
    assert ask(needs, free(Black="37", White="37")).plates_fitting == 3
    assert ask(needs, free(Black="12", White="12")).plates_fitting == 1


@pytest.mark.parametrize(("black_g", "fitting"), [("100", 5), ("60", 3)])
def test_one_plate_of_two_colours_among_many_keeps_the_number_of_plates(
    black_g: str, fitting: int
) -> None:
    one_colour = [plate(str(number), black(str(11 + number))) for number in range(1, 12)]
    two_colours = plate("12", black("5"), white("5"))
    on_hand = OnHand((spool("Black A", black_g), spool("White", "500")))

    assert ask(model(*one_colour, two_colours), on_hand).plates_fitting == fitting


def test_a_plate_that_is_needed_three_times_takes_its_grams_three_times() -> None:
    # 10 g is 14 g with its spare.
    set_of_3 = model(replace(plate("1", black("10")), times=3))

    assert ask(set_of_3, free(Black="42")).state is FITS

    verdict = ask(set_of_3, free(Black="41"))
    assert verdict.state is DOES_NOT_FIT
    assert (verdict.plates_fitting, verdict.plates_total) == (2, 3)
    assert verdict.shortfall is not None and verdict.shortfall.short_g == 1

    # Three prints of one plate still lack one estimate.
    unknown = ask(model(replace(plate("1"), times=3))).reason
    assert unknown is not None and unknown.plates == 1


def test_a_model_of_very_many_prints_is_not_worked_out() -> None:
    reason = ask(model(replace(plate("1", black("1")), times=10**9))).reason

    assert reason is not None and reason.code is CannotJudgeCode.CHECK_RAN_OUT


# --- What the file doesn't say ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("needs", "code", "plates"),
    [
        (NO_FILE, CannotJudgeCode.NO_FILE, None),
        (model(plate("1", (None, "Black", "12.5"))), CannotJudgeCode.NO_MATERIAL, 1),
        # C45: grams but no colour. Never compared with a guess, and never "doesn't fit".
        (model(plate("1", ("PETG", None, "12.5"))), CannotJudgeCode.NO_COLOUR, 1),
        (
            model(plate("1", black("1"), state=EstimateState.OLD)),
            CannotJudgeCode.OLD_ESTIMATE,
            1,
        ),
        # C37
        (
            model(plate("1", black("1"), state=EstimateState.NOT_CONFIRMED)),
            CannotJudgeCode.NOT_CONFIRMED,
            1,
        ),
        (model(plate("1"), plate("2"), plate("3", black("1"))), CannotJudgeCode.NO_ESTIMATE, 2),
        # Without any figures it isn't the colour that is missing.
        (model(plate("1", (None, None, None))), CannotJudgeCode.NO_ESTIMATE, 1),
        (model(), CannotJudgeCode.NO_ESTIMATE, 1),
        (
            model(plate("1", black("5"), ("PETG", "White", None))),
            CannotJudgeCode.INCOMPLETE_ESTIMATE,
            1,
        ),
    ],
)
def test_why_nobody_can_tell(needs: ModelNeeds, code: CannotJudgeCode, plates: int | None) -> None:
    verdict = ask(needs, FIVE_SPOOLS)

    assert verdict.state is CANNOT_JUDGE
    assert verdict.reason is not None
    assert (verdict.reason.code, verdict.reason.plates) == (code, plates)
    assert verdict.plates_fitting is None


def test_the_first_reason_in_the_order_of_the_design_is_given() -> None:
    needs = model(
        plate("1"),
        plate("2", black("1"), state=EstimateState.OLD),
        plate("3", ("PETG", None, "1")),
    )
    reason = ask(needs).reason

    assert reason is not None and reason.plate is not None
    assert (reason.code, reason.plate.number) == (CannotJudgeCode.NO_COLOUR, "3")


def test_an_optional_plate_without_an_estimate_counts_like_one_that_does_not_fit() -> None:
    needs = model(plate("1", black("5")), plate("2", ("PETG", None, None), optional="Clip"))
    verdict = ask(needs, FIVE_SPOOLS)

    assert verdict.state is FITS
    assert [part.name for part in verdict.left_out_optional] == ["Clip"]
    assert verdict.plates_fitting is None
    assert verdict.left_out_reason is not None
    assert verdict.left_out_reason.code is CannotJudgeCode.NO_ESTIMATE
    assert verdict.left_out_shortfall is None


def test_a_model_of_only_optional_parts_needs_them() -> None:
    needs = model(plate("1", ("PLA", "Blue", "46"), optional="Clip"))

    assert ask(needs).state is DOES_NOT_FIT


def test_missing_colour_change_waste_is_told_beside_the_verdict() -> None:
    needs = model(plate("1", black("5"), white("5"), waste_missing=True))
    verdict = ask(needs, FIVE_SPOOLS)

    assert verdict.state is FITS
    assert verdict.colour_change_waste_missing


# --- Out of time --------------------------------------------------------------------------------


def test_c46_a_check_that_runs_out_never_says_fits_or_not() -> None:
    verdict = judge(ENCLOSURE, FIVE_SPOOLS, Meter(3))

    assert verdict.state is CANNOT_JUDGE
    assert verdict.reason is not None
    assert verdict.reason.code is CannotJudgeCode.CHECK_RAN_OUT
    assert verdict.plates_fitting is None


def test_c46_a_reason_that_is_known_goes_before_running_out() -> None:
    reason = judge(NO_FILE, FIVE_SPOOLS, Meter(0)).reason

    assert reason is not None
    assert reason.code is CannotJudgeCode.NO_FILE


def test_a_hard_model_stops_when_the_clock_says_so() -> None:
    """29 plates of which two fit on a spool, on 14 spools: hopeless, but slow to prove."""
    plates = [plate(str(number), black(str(28 + number / 100))) for number in range(29)]
    spools = tuple(spool(f"Black {number}", str(100 + number / 100)) for number in range(14))
    ticks = count()
    meter = Meter(10**9, clock=lambda: next(ticks), stop_at=5)

    verdict = judge(model(*plates), OnHand(spools), meter)

    assert verdict.reason is not None
    assert verdict.reason.code is CannotJudgeCode.CHECK_RAN_OUT


# --- Which copy, and too few pieces ---------------------------------------------------------------


@pytest.mark.parametrize(("free", "copy"), [("20", 2), ("35", 3)])
def test_a_shortfall_says_which_copy_of_the_plate_falls_short(free: str, copy: int) -> None:
    three_times = model(replace(plate("1", black("10")), times=3))
    verdict = ask(three_times, OnHand((spool("Black A", free),)))

    assert verdict.shortfall is not None
    assert verdict.shortfall.copy == copy
    assert (verdict.plates_total, verdict.distinct_plates) == (3, 1)


def test_a_plate_that_is_printed_once_has_no_copy() -> None:
    verdict = ask(model(plate("1", black("10"))), OnHand((spool("Black A", "1"),)))

    assert verdict.shortfall is not None
    assert verdict.shortfall.copy is None
    assert (verdict.plates_total, verdict.distinct_plates) == (1, 1)


def _two_rails_of_3() -> ModelNeeds:
    """Two plates with one rail each, so nobody knows which one to print again."""
    rails = ShortPart(named("rail"), "Drive rail", pieces_held=2, pieces_needed=3)
    needs = model(plate("1", black("10")), plate("2", black("10")), without_plate=1)

    return replace(needs, short_parts=(rails,), pieces_not_counted=1)


def test_with_too_few_pieces_nobody_can_tell_and_the_part_is_named() -> None:
    verdict = ask(_two_rails_of_3(), OnHand((spool("Black A", "900"),)))

    assert verdict.state is CANNOT_JUDGE
    assert verdict.plates_fitting is None
    assert verdict.reason is not None
    assert verdict.reason.code is CannotJudgeCode.TOO_FEW_PIECES
    assert verdict.reason.part_name == "Drive rail"
    assert (verdict.reason.pieces_held, verdict.reason.pieces_needed) == (2, 3)


def test_with_too_few_pieces_it_does_not_fit_when_every_plate_once_has_not_enough() -> None:
    # 2 x ceil(10 x 1.08 + 3) = 28 g
    verdict = ask(_two_rails_of_3(), OnHand((spool("Black A", "27"),)))

    assert verdict.state is DOES_NOT_FIT
    assert verdict.shortfall is not None
    assert verdict.shortfall.short_g == Decimal(1)


def test_with_too_few_pieces_an_unweighed_spool_keeps_it_open() -> None:
    verdict = ask(_two_rails_of_3(), OnHand((spool("Black A", None),)))

    assert verdict.reason is not None
    assert verdict.reason.code is CannotJudgeCode.TOO_FEW_PIECES


def test_a_missing_estimate_goes_before_too_few_pieces() -> None:
    needs = replace(_two_rails_of_3(), plates=(plate("1", black("10")), plate("2")))
    verdict = ask(needs, OnHand((spool("Black A", "900"),)))

    assert verdict.reason is not None
    assert verdict.reason.code is CannotJudgeCode.NO_ESTIMATE
    assert verdict.reason.plates == 1


# --- What the spools give ------------------------------------------------------------------------


def _black(scene: Scene, grams: str) -> MaterialVerdict:
    needs = model(plate("1", black(grams)))
    [verdict] = planner.check_needs(scene.session, [needs], loaded_only=False)

    return verdict


@pytest.mark.postgres
def test_what_the_plan_reserved_is_not_there_for_another_model(session: Session) -> None:
    """Black A has 18 g besides its plan, B 8 g and C 14 g. 13 g of filament takes 18 g."""
    scene = enclosure_scene(session)

    fitting = _black(scene, "13")
    assert fitting.least_left is not None
    assert (fitting.least_left.spool.label, fitting.least_left.left_g) == ("Black A", Decimal(0))
    assert _black(scene, "14").state is DOES_NOT_FIT


@pytest.mark.postgres
def test_a_print_in_the_way_is_named_and_leaves_open_whether_it_fits(session: Session) -> None:
    scene = enclosure_scene(session)
    label = scene.start_print("Two-tone label", 1, 2)

    reason = _black(scene, "13").reason
    assert reason is not None and reason.print is not None
    assert reason.code is CannotJudgeCode.SPOOL_IN_USE
    assert (reason.print.attempt_id, reason.print.name) == (label.id, "Two-tone label")

    scene.end(label)
    scene.confirm(label, {"Black A": "3", "White": "3"})
    # 15 g is left besides the plan.
    assert _black(scene, "11").state is FITS
    assert _black(scene, "12").state is DOES_NOT_FIT
