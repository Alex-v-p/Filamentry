"""What is on a plate and what its figures were made for, through the service functions."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest

from filamentry.activity.contracts import OWNER
from filamentry.imports import service
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    FilamentChoice,
    LastPrint,
    NewPlate,
    NotPlannable,
    PlanFigures,
    PlateChange,
    PlateContent,
)
from filamentry.imports.figures.facts import ShapeAnswer
from filamentry.imports.models import Plate
from filamentry.imports.parsing.types import ParsedFilament, ParsedFile
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewPart, NewRevision
from tests.test_activity_sentences_support import the_entry, written_out
from tests.test_imports_figures_story import CURRENT, OLD, Story, gcode, on, stl, story, three_mf
from tests.test_imports_support import channel, fake_reader, importer, library_notes

__all__ = ["fake_reader", "importer", "library_notes", "story"]

pytestmark = pytest.mark.postgres

COULDNT_COMPARE = EstimateState.COULDNT_COMPARE
INCOMPLETE = EstimateState.INCOMPLETE
BLACK = ChannelRequirement(1, "PETG", "Black", None, Decimal("12.5"))
WHITE = ChannelRequirement(2, "PETG", "White", None, Decimal(5))


# --- Helpers --------------------------------------------------------------------------------------


def new_part(story: Story, name: str) -> tuple[UUID, UUID]:
    """A part of the model with its first revision."""
    assert story.model_id is not None
    part_id = story.do(library.add_part, OWNER, NewPart(story.model_id, name))

    return part_id, story.do(library.add_revision, OWNER, NewRevision(part_id, "1"))


def plate_by_hand(
    story: Story, copies: int | None = 1, channels: tuple[ChannelRequirement, ...] = (BLACK,)
) -> UUID:
    """One part, and a plate with typed figures. ``copies`` None: nobody said what is on it.

    Returns the revision.
    """
    created = story.do(library.create_model, OWNER, NewModel("Hook"))
    story.model_id = created.model_id
    story.do(library.rename_part, OWNER, created.part_id, "Hook")
    revision_id: UUID = story.do(library.add_revision, OWNER, NewRevision(created.part_id, "1"))
    contents = () if copies is None else (PlateContent(revision_id, copies),)
    new = NewPlate(created.model_id, "Plate 1", contents, channels=channels, duration_s=3600)
    story.do(service.create_plate, OWNER, new)

    return revision_id


def set_contents(story: Story, *contents: tuple[UUID, int]) -> None:
    plate_id = story.plate.plate_id
    wanted = [PlateContent(revision_id, copies) for revision_id, copies in contents]

    with story.factory() as session, session.begin():
        version = session.get_one(Plate, plate_id).version
        service.set_plate_contents(session, OWNER, plate_id, version, wanted)


def copies_on(story: Story) -> dict[UUID, int]:
    return {one.revision_id: one.copies for one in story.plate.contents}


def answer_yes(story: Story) -> None:
    [figures] = story.sets
    story.do(service.answer_shape, OWNER, figures.summary.estimate_id, ShapeAnswer.YES)


def type_figures(
    story: Story,
    *channels: ChannelRequirement,
    total: str | None = None,
    not_used: Sequence[int] = (),
) -> UUID:
    estimate_id: UUID = story.do(
        service.set_manual_estimate,
        OWNER,
        story.plate.plate_id,
        channels=channels,
        total_grams=None if total is None else Decimal(total),
        duration_s=3600,
        not_used=not_used,
    )

    return estimate_id


def plan_for(story: Story, **details: Any) -> PlanFigures | NotPlannable:
    plate_id = story.plate.plate_id
    found: PlanFigures | NotPlannable = story.do(
        service.figures_for_new_plan, [plate_id], **details
    )[plate_id]

    return found


def with_filaments(parsed: ParsedFile, *filaments: ParsedFilament) -> ParsedFile:
    [plate] = parsed.plates

    return parsed.model_copy(
        update={"plates": (plate.model_copy(update={"filaments": filaments}),)}
    )


def slot(number: int, material: str, colour: str, *, is_used: bool = True) -> ParsedFilament:
    return ParsedFilament(channel=number, material=material, colour_hex=colour, is_used=is_used)


TWO_COLOURS = (slot(1, "PETG", "#111111"), slot(2, "PETG", "#F7F7F4"))


# --- "Is this the shape you sliced?" (E12) --------------------------------------------------------


@pytest.mark.parametrize("is_changed", [False, True])
def test_yes_fills_in_the_shape_and_not_the_copies(story: Story, is_changed: bool) -> None:
    revision_id = plate_by_hand(story)

    if is_changed:
        set_contents(story, (revision_id, 8))
        assert story.state is OLD

    story.file("round.stl", stl("round"), revision_id)
    answer_yes(story)

    assert story.state is (OLD if is_changed else CURRENT)

    if is_changed:
        assert plan_for(story) == NotPlannable(story.plate.plate_id, OLD)
        # Back to the number that they were made for.
        set_contents(story, (revision_id, 1))
        assert story.state is CURRENT


def test_yes_about_the_shape_of_another_revision_keeps_the_figures_old(story: Story) -> None:
    first = plate_by_hand(story)
    part_id = story.do(library.revision_refs, [first])[first].part_id
    second = story.do(library.add_revision, OWNER, NewRevision(part_id, "2"))
    assert (story.revision, story.state) == (second, OLD)

    story.file("round.stl", stl("round"), second)
    answer_yes(story)

    assert story.state is OLD


@pytest.mark.parametrize("change", ["nothing", "copies", "revision"])
def test_yes_for_a_ticked_gcode(story: Story, change: str) -> None:
    created = story.do(library.create_model, OWNER, NewModel("Hook"))
    story.model_id = created.model_id
    revision_id = story.do(library.add_revision, OWNER, NewRevision(created.part_id, "1"))
    new = NewPlate(created.model_id, "Plate 1", (PlateContent(revision_id, 1),))
    story.do(service.create_plate, OWNER, new)
    story.file("p.gcode", gcode())
    story.tick("p.gcode")
    assert story.state is CURRENT

    if change == "copies":
        copies = (PlateContent(revision_id, 3),)
        story.do(service.change_plate, OWNER, story.plate.plate_id, PlateChange(copies=copies))
    elif change == "revision":
        revision_id = story.do(library.add_revision, OWNER, NewRevision(created.part_id, "2"))

    story.file("round.stl", stl("round"), revision_id)
    answer_yes(story)

    assert story.state is (CURRENT if change == "nothing" else OLD)


# --- Copies and contents (E11) --------------------------------------------------------------------


def test_swapping_copies_between_two_parts_is_a_change(story: Story) -> None:
    first = plate_by_hand(story)
    _, second = new_part(story, "Rail")
    set_contents(story, (first, 2), (second, 3))
    type_figures(story, BLACK)
    assert story.state is CURRENT

    swapped = PlateChange(copies=(PlateContent(first, 3), PlateContent(second, 2)))

    for _ in range(2):
        story.do(service.change_plate, OWNER, story.plate.plate_id, swapped)

    assert copies_on(story) == {first: 3, second: 2}
    assert story.state is OLD

    with story.factory() as session:
        entry = the_entry(session, "plate.changed")

    assert entry.detail is not None
    assert written_out(entry.detail) == "2 × Hook and 3 × Rail to 3 × Hook and 2 × Rail."


def test_copies_entered_by_hand_replace_the_ones_set_before(story: Story) -> None:
    first = plate_by_hand(story)
    _, second = new_part(story, "Rail")
    set_contents(story, (first, 1), (second, 1))
    copies = PlateChange(copies=(PlateContent(first, 4),))
    story.do(service.change_plate, OWNER, story.plate.plate_id, copies)
    assert copies_on(story) == {first: 4, second: 1}

    set_contents(story, (first, 1), (second, 3))
    assert copies_on(story) == {first: 1, second: 3}


def test_merging_two_parts_of_one_plate_keeps_all_copies(story: Story) -> None:
    first = plate_by_hand(story)
    merged, second = new_part(story, "Rail")
    set_contents(story, (first, 2), (second, 3))
    kept = story.do(library.revision_refs, [first])[first].part_id

    story.do(library.merge_parts, OWNER, merged, kept)
    assert list(copies_on(story).values()) == [5]

    # The next act reads the stored number back.
    story.do(
        service.change_plate, OWNER, story.plate.plate_id, PlateChange(nozzle_mm=Decimal("0.6"))
    )
    assert list(copies_on(story).values()) == [5]


@pytest.mark.parametrize("changed", ["kept", "merged", "both"])
def test_merging_two_parts_keeps_the_copies_that_were_set_here(story: Story, changed: str) -> None:
    first = plate_by_hand(story)
    merged, second = new_part(story, "Rail")
    set_contents(story, (first, 1), (second, 3))
    kept = story.do(library.revision_refs, [first])[first].part_id
    copies = {
        "kept": (PlateContent(first, 2),),
        "merged": (PlateContent(second, 4),),
        "both": (PlateContent(first, 2), PlateContent(second, 4)),
    }[changed]
    expected = {"kept": 5, "merged": 5, "both": 6}[changed]
    plate_id = story.plate.plate_id
    story.do(service.change_plate, OWNER, plate_id, PlateChange(copies=copies))

    story.do(library.merge_parts, OWNER, merged, kept)
    assert list(copies_on(story).values()) == [expected]

    # Neither the next act nor the figures typed after it bring an old number back.
    story.do(service.change_plate, OWNER, plate_id, PlateChange(nozzle_mm=Decimal("0.6")))
    type_figures(story, BLACK)
    assert list(copies_on(story).values()) == [expected]
    assert story.state is CURRENT

    [revision_id] = copies_on(story)
    set_contents(story, (revision_id, expected + 1))
    assert story.state is OLD


def test_a_plate_with_two_revisions_of_one_part_prints_the_one_in_use(story: Story) -> None:
    first = plate_by_hand(story)
    part_id = story.do(library.revision_refs, [first])[first].part_id
    second = story.do(library.add_revision, OWNER, NewRevision(part_id, "2"))
    contents = (
        PlateContent(first, 2, channels=(1,)),
        PlateContent(second, 3, channels=(2,)),
    )
    assert story.model_id is not None
    plate_id = story.do(service.create_plate, OWNER, NewPlate(story.model_id, "Both", contents))
    found = story.do(service.plate_requirements, [plate_id])[plate_id]

    assert found.contents == (PlateContent(second, 5, channels=(1, 2)),)


@pytest.mark.parametrize("has_shape", [False, True])
def test_saying_for_the_first_time_what_is_on_a_plate_changes_nothing(
    story: Story, has_shape: bool
) -> None:
    revision_id = plate_by_hand(story, copies=None)
    assert story.state is CURRENT

    if has_shape:
        story.file("round.stl", stl("round"), revision_id)

    set_contents(story, (revision_id, 2))
    assert story.state is CURRENT
    assert isinstance(plan_for(story), PlanFigures)

    set_contents(story, (revision_id, 3))
    assert story.state is OLD


# --- Typed figures (E5) ---------------------------------------------------------------------------


def test_a_colour_that_was_not_typed_is_unknown(story: Story) -> None:
    story.file("a.3mf", with_filaments(three_mf(saved=on(10)), *TWO_COLOURS))

    first = type_figures(story, BLACK)
    assert story.state is INCOMPLETE
    assert [(one.channel, one.colour_name, one.grams) for one in story.sets[0].channels] == [
        (1, "Black", Decimal("12.5")),
        (2, "White", None),
    ]
    assert plan_for(story) == NotPlannable(story.plate.plate_id, INCOMPLETE)
    # The same again is no second set.
    assert type_figures(story, BLACK) == first

    type_figures(story, total="17.5")
    assert story.state is INCOMPLETE

    type_figures(story, BLACK, WHITE)
    assert story.state is CURRENT

    left_out = ChannelRequirement(2, "PETG", "White", None, None)
    type_figures(story, BLACK, left_out, not_used=[2])
    assert story.state is CURRENT


def test_a_total_is_enough_for_one_filament(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10)))
    type_figures(story, total="17.5")

    assert (story.state, story.plate.total_grams) == (CURRENT, Decimal("17.5"))


def test_the_same_figures_count_again_when_they_are_entered_again(story: Story) -> None:
    """Chain 68, and the way out that D3 names."""
    revision_id = plate_by_hand(story)
    story.file("round.stl", stl("round"), revision_id)
    answer_yes(story)
    assert story.state is CURRENT

    story.file("a.3mf", three_mf(saved=on(10)))
    assert story.state is COULDNT_COMPARE

    entered = type_figures(story, BLACK)
    assert story.state is CURRENT
    assert type_figures(story, BLACK) == entered


# --- The last good print (E6) ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("material", "colour", "expected", "rows"),
    [
        ("PETG", "Black", CURRENT, []),
        ("PLA", "White", OLD, ["material", "colour"]),
        ("PLA", "Black", OLD, ["material"]),
        ("PETG", "White", OLD, ["colour"]),
    ],
)
def test_a_last_print_was_made_with_its_own_spools(
    story: Story, material: str, colour: str, expected: EstimateState, rows: list[str]
) -> None:
    story.file("a.3mf", three_mf(saved=on(10)))
    plate = story.plate
    spool = ChannelRequirement(1, material, colour, None, Decimal("12.7"))
    printed = LastPrint(
        uuid4(), (spool,), 3600, started_at=datetime.now(UTC), contents=plate.contents
    )
    story.do(service.record_last_print, plate.plate_id, printed)

    assert story.state is expected
    assert plate.state is None
    assert story.plate.state is not None
    assert [one.row for one in story.plate.state.differences] == rows


def test_a_corrected_last_print_is_compared_as_it_really_was(story: Story) -> None:
    """The grams and the time stay the same, but not what they were for."""
    story.file("a.3mf", three_mf(saved=on(10)))
    plate = story.plate
    [on_it] = plate.contents
    spool = ChannelRequirement(1, "PETG", "Black", None, Decimal("12.7"))
    printed = LastPrint(
        uuid4(), (spool,), 3600, started_at=datetime.now(UTC), contents=plate.contents
    )
    other_contents = replace(printed, contents=(replace(on_it, copies=on_it.copies + 1),))
    other_spool = replace(printed, channels=(replace(spool, material="PLA"),))
    unknown_start = replace(printed, started_at=None)
    expected = [
        (printed, CURRENT),
        (other_contents, OLD),
        (printed, CURRENT),
        (other_spool, OLD),
        (printed, CURRENT),
        (unknown_start, COULDNT_COMPARE),
    ]

    for corrected, state in expected:
        story.do(service.record_last_print, plate.plate_id, corrected)
        [figures] = story.sets
        assert story.state is state

        # The same print twice changes nothing.
        story.do(service.record_last_print, plate.plate_id, corrected)
        assert story.sets == [figures]


# --- Another filament (chain 81, with one part) ---------------------------------------------------


def for_pla(grams: str, **settings: str) -> ParsedFile:
    project = three_mf(saved=on(20), grams=grams, is_sliced=False, **settings)
    parsed = with_filaments(project, slot(1, "PLA", "#111111"))
    [plate] = parsed.plates
    pla = plate.model_copy(update={"channels": (channel(grams, material="PLA"),)})

    return parsed.model_copy(update={"plates": (pla,)})


def test_chain_81_a_file_for_another_material_is_not_the_project(story: Story) -> None:
    story.file("sleeve-b.3mf", three_mf(saved=on(10), grams="13.10"))
    story.file("sleeve-b-pla.3mf", for_pla("14.10", speed_infill="250"))
    pla = [FilamentChoice("PLA", "Black")]
    plate_id = story.plate.plate_id

    assert (story.in_use, story.state) == ("sleeve-b.3mf", CURRENT)
    assert story.plate.project is not None
    assert story.plate.project.model_file_id == story.files["sleeve-b.3mf"].model_file_id
    assert story.plate.project_questions == ()

    planned = plan_for(story, filaments={plate_id: pla})
    assert isinstance(planned, PlanFigures)
    assert planned.total_grams == Decimal("14.10")

    story.file("other-infill.3mf", for_pla("15", infill="40"))
    assert story.state_of("other-infill.3mf") is OLD
    assert (story.in_use, story.state) == ("sleeve-b.3mf", CURRENT)
