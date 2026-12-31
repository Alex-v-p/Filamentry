"""What a plate holds after an undo, through the service functions and the database."""

from dataclasses import replace
from decimal import Decimal
from uuid import UUID

import pytest

from filamentry.activity import service as activity
from filamentry.activity import undo_requests
from filamentry.activity.contracts import OWNER, UndoAvailability
from filamentry.imports import decisions, service
from filamentry.imports.contracts import EstimateState, PlateChange, PlateContent
from filamentry.imports.figures.facts import ShapeAnswer
from filamentry.imports.linking import PartChoice
from filamentry.imports.models import ImportRecord, Plate
from filamentry.imports.parsing.types import (
    ParsedFile,
    ParsedObject,
    ParsedPlacement,
    ParsedPlateObject,
)
from filamentry.library import service as library
from filamentry.library.contracts import NewPart, NewRevision
from filamentry.modules import build_undo_registry
from tests.test_activity_sentences_support import written_out
from tests.test_imports_figures_history import read
from tests.test_imports_figures_plate_changes import (
    BLACK,
    copies_on,
    plate_by_hand,
    set_contents,
    type_figures,
)
from tests.test_imports_figures_story import (
    CURRENT,
    DOWN,
    FULL_SIZE,
    OLD,
    Story,
    gcode,
    on,
    stl,
    story,
    three_mf,
)
from tests.test_imports_support import fake_reader, importer, library_notes

__all__ = ["fake_reader", "importer", "library_notes", "story"]

pytestmark = pytest.mark.postgres

REPLACED = "plate.project_replaced"
HALF_SIZE = (Decimal("0.5"),) * 3
UP = (Decimal(0), Decimal(0), Decimal(1))


def test_activity_can_undo_and_put_back_a_typed_estimate(story: Story) -> None:
    story.file("a.3mf", three_mf(grams="20"))
    before = story.plate.estimate_id
    typed = type_figures(story, replace(BLACK, grams=Decimal("30")))
    assert story.plate.estimate_id == typed
    event_id = story.last_entry("estimate.set")
    registry = build_undo_registry()

    entry = story.do(activity.get_event, event_id, registry=registry)
    assert entry.undo.availability is UndoAvailability.POSSIBLE
    assert story.do(undo_requests.preview_undo, registry, event_id).changes
    assert story.plate.estimate_id == typed

    undone = story.do(undo_requests.undo_entry, registry, OWNER, event_id)
    assert undone.event_id is not None
    assert story.plate.estimate_id == before

    story.do(undo_requests.undo_entry, registry, OWNER, undone.event_id)
    assert story.plate.estimate_id == typed


# --- Helpers --------------------------------------------------------------------------------------


def with_objects(parsed: ParsedFile, copies: int = 1, *others: tuple[str, str]) -> ParsedFile:
    """The object "a" in this number, and one of each of the others (name and shape)."""
    [plate] = parsed.plates
    [entry] = plate.objects
    placed = entry.placements[0].model_copy(update={"copies": copies})
    first = entry.model_copy(update={"copies": copies, "placements": (placed,)})
    objects = [first, *(entry.model_copy(update={"key": key}) for key, _ in others)]
    found = [
        ParsedObject(key=key, name=key, fingerprint=shape, mesh_fingerprint=shape)
        for key, shape in others
    ]

    return parsed.model_copy(
        update={
            "plates": (plate.model_copy(update={"objects": tuple(objects)}),),
            "objects": (*parsed.objects, *found),
        }
    )


def in_two_ways(parsed: ParsedFile, whole: int, others: int, *, is_side: bool) -> ParsedFile:
    """The object "a" as it is, and copies of it on another side or at 50 %.

    A file lists another scale as an object of its own, and another side with the same object.
    """
    [plate] = parsed.plates
    [entry] = plate.objects
    first = ParsedPlacement(copies=whole, scale=FULL_SIZE, down=DOWN)
    turned = ParsedPlacement(copies=others, scale=FULL_SIZE, down=UP)
    small = ParsedPlacement(copies=others, scale=HALF_SIZE, down=DOWN)

    def lying(key: str, *placements: ParsedPlacement) -> ParsedPlateObject:
        copies = sum(one.copies for one in placements)

        return entry.model_copy(update={"key": key, "copies": copies, "placements": placements})

    objects = (lying("a", first, turned),) if is_side else (lying("a", first), lying("b", small))
    half = ParsedObject(key="b", name="b", fingerprint="round at 50 %", mesh_fingerprint="round")

    return parsed.model_copy(
        update={
            "plates": (plate.model_copy(update={"objects": objects}),),
            "objects": parsed.objects if is_side else (*parsed.objects, half),
        }
    )


def link(story: Story, name: str, *choices: PartChoice) -> None:
    """Answers which parts the objects of a file are. No choice: together they are the one part."""
    record = story.importer.record(story.files[name].id)
    assert record.question is not None
    assert record.question["kind"] == "parts"
    story.do(
        decisions.confirm_parts,
        OWNER,
        record.id,
        record.version,
        choices,
        one_part=not choices,
    )


def change_copies(story: Story, revision_id: UUID, copies: int) -> None:
    change = PlateChange(copies=(PlateContent(revision_id, copies),))
    story.do(service.change_plate, OWNER, story.plate.plate_id, change)


def newest_detail(story: Story, action: str) -> str:
    with story.factory() as session:
        return written_out(activity.get_event(session, story.last_entry(action)).detail)


def unassigned(story: Story) -> list[str]:
    with story.factory() as session:
        return list(session.get_one(Plate, story.plate.plate_id).unassigned_objects)


# --- The project ----------------------------------------------------------------------------------


def test_two_undos_in_a_row_go_back_two_projects(story: Story) -> None:
    for name, day, infill in (("a.3mf", 10, "15"), ("b.3mf", 15, "25"), ("c.3mf", 20, "40")):
        story.file(name, three_mf(saved=on(day), grams=str(day), infill=infill))

    second, first = story.last_entries(REPLACED, 2)
    story.do(service.undo_event, OWNER, second)
    assert (story.in_use, story.state) == ("b.3mf", CURRENT)

    story.do(service.undo_event, OWNER, first)
    assert (story.in_use, story.state) == ("a.3mf", CURRENT)


def test_a_part_linked_after_a_newer_project_goes_with_its_undo(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="20"))
    first = story.revision
    newer = three_mf(saved=on(15), grams="30", infill="25")
    story.file("b.3mf", with_objects(newer, 2, ("lid", "lid")))
    assert unassigned(story) == ["lid"]

    link(story, "b.3mf", PartChoice("Lid", None, None, ("lid",)))
    after = copies_on(story)
    assert sorted(after.values()) == [1, 2]
    assert unassigned(story) == []
    assert (story.in_use, story.state) == ("b.3mf", CURRENT)

    undone = story.undo_last(REPLACED)
    assert copies_on(story) == {first: 1}
    assert unassigned(story) == []
    assert (story.in_use, story.state) == ("a.3mf", CURRENT)

    # Put back it is linked as it is now, and not as it was at the start.
    story.do(service.undo_event, OWNER, undone)
    assert copies_on(story) == after
    assert unassigned(story) == []
    assert (story.in_use, story.state) == ("b.3mf", CURRENT)


def test_a_question_that_a_later_file_decides_has_an_entry_with_an_undo(story: Story) -> None:
    story.file("a.3mf", three_mf(grams="20"))
    story.file("b.3mf", three_mf(saved=on(20), grams="30", infill="25"))
    assert len(story.plate.project_questions) == 1

    # The same as the project here, but with a date.
    story.file("c.3mf", three_mf(saved=on(15)))
    assert (story.in_use, story.state) == ("b.3mf", CURRENT)
    sentence, detail = read(story, REPLACED)
    assert sentence.startswith("[b.3mf] is the project of ")
    assert detail == "Was [a.3mf]."

    story.undo_last(REPLACED)
    assert (story.in_use, story.state) == ("a.3mf", CURRENT)
    assert not story.plate.project_questions


def test_a_question_that_reading_again_decides_has_an_entry(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="20"))
    story.file("b.3mf", three_mf(grams="30", infill="25"))
    assert len(story.plate.project_questions) == 1

    with story.factory() as session, session.begin():
        record = session.get_one(ImportRecord, story.files["b.3mf"].id)
        found = three_mf(saved=on(15), grams="30", infill="25")
        record.found = found.model_dump(mode="json")
        session.flush()
        assert record.model_file_id is not None
        service.read_again(session, OWNER, record.model_file_id)

    assert (story.in_use, story.state) == ("b.3mf", CURRENT)
    assert read(story, REPLACED)[1] == "Was [a.3mf]. Saved later, on 15 January 2026."


def test_an_answer_that_decides_another_question_has_an_entry_for_each(story: Story) -> None:
    story.file("a.3mf", three_mf(grams="20"))
    story.file("b.3mf", three_mf(saved=on(15), grams="30", infill="25"))
    story.file("c.3mf", three_mf(saved=on(20), grams="40", infill="40"))
    plate = story.plate
    assert len(plate.project_questions) == 2

    file_id = story.files["b.3mf"].model_file_id
    story.do(service.answer_project, OWNER, plate.plate_id, file_id, is_new_file=True)
    assert story.in_use == "c.3mf"
    assert read(story, REPLACED)[1] == "Was [b.3mf]. Saved later, on 20 January 2026."

    story.undo_last(REPLACED)
    assert (story.in_use, story.state) == ("b.3mf", CURRENT)


# --- Copies and parts -----------------------------------------------------------------------------


@pytest.mark.parametrize("second", ["round", "square"])
def test_copies_of_a_part_with_two_objects(story: Story, second: str) -> None:
    story.file("a.3mf", with_objects(three_mf(saved=on(10), grams="20"), 1, ("b", second)))
    link(story, "a.3mf")
    [(revision_id, copies)] = copies_on(story).items()
    assert (copies, story.state) == (2, CURRENT)

    change_copies(story, revision_id, 1)
    assert copies_on(story) == {revision_id: 1}
    assert story.state is OLD
    assert newest_detail(story, "plate.changed") == "2 copies to 1 copy."

    change_copies(story, revision_id, 4)
    assert newest_detail(story, "plate.changed") == "1 copy to 4 copies."

    change_copies(story, revision_id, 2)
    assert (copies_on(story), story.state) == ({revision_id: 2}, CURRENT)


@pytest.mark.parametrize("is_side", [False, True])
def test_copies_keep_the_scale_and_side_of_each_piece(story: Story, is_side: bool) -> None:
    project = three_mf(saved=on(10), grams="20")
    story.file("a.3mf", in_two_ways(project, 1, 1, is_side=is_side))

    if not is_side:
        link(story, "a.3mf")

    [(revision_id, copies)] = copies_on(story).items()
    assert (copies, story.state) == (2, CURRENT)

    change_copies(story, revision_id, 4)
    alike = with_objects(three_mf(grams="80", is_sliced=True), 4)
    story.file("alike.gcode.3mf", alike)
    assert story.state_of("alike.gcode.3mf") is OLD

    two_of_each = in_two_ways(three_mf(grams="50", is_sliced=True), 2, 2, is_side=is_side)
    story.file("two of each.gcode.3mf", two_of_each)
    assert (story.in_use, story.state) == ("two of each.gcode.3mf", CURRENT)


def test_undoing_copies_and_a_merge_in_any_order(story: Story) -> None:
    first = plate_by_hand(story)
    assert story.model_id is not None
    merged = story.do(library.add_part, OWNER, NewPart(story.model_id, "Rail"))
    second = story.do(library.add_revision, OWNER, NewRevision(merged, "1"))
    set_contents(story, (first, 1), (second, 3))
    type_figures(story, BLACK)
    assert story.state is CURRENT

    change_copies(story, first, 2)
    kept = story.do(library.revision_refs, [first])[first].part_id
    story.do(library.merge_parts, OWNER, merged, kept)
    assert list(copies_on(story).values()) == [5]

    undone = story.undo_last("plate.changed")
    assert list(copies_on(story).values()) == [4]

    story.do(library.undo, OWNER, story.last_entry("part.merged"))
    assert copies_on(story) == {first: 1, second: 3}
    assert story.state is CURRENT

    story.do(service.undo_event, OWNER, undone)
    assert copies_on(story) == {first: 2, second: 3}
    assert story.state is OLD


def two_parts_split_apart(story: Story) -> tuple[UUID, UUID]:
    """A plate with 1 frame and 3 rails. The rail was a revision of the frame at first."""
    frame = plate_by_hand(story)
    part_id = story.do(library.revision_refs, [frame])[frame].part_id
    rail = story.do(library.add_revision, OWNER, NewRevision(part_id, "2"))
    story.do(library.split_part, OWNER, part_id, [rail], "Rail")
    set_contents(story, (frame, 1), (rail, 3))
    type_figures(story, BLACK)
    assert (copies_on(story), story.state) == ({frame: 1, rail: 3}, CURRENT)

    return frame, rail


def test_undoing_a_merge_of_a_part_that_was_split_off(story: Story) -> None:
    frame, rail = two_parts_split_apart(story)
    before = story.plate.estimate_id
    refs = story.do(library.revision_refs, [frame, rail])
    story.do(library.merge_parts, OWNER, refs[rail].part_id, refs[frame].part_id)
    assert list(copies_on(story).values()) == [4]

    while_merged = type_figures(story, replace(BLACK, grams=Decimal(44)))
    assert (story.plate.estimate_id, story.state) == (while_merged, CURRENT)

    story.do(library.undo, OWNER, story.last_entry("part.merged"))
    assert copies_on(story) == {frame: 1, rail: 3}
    assert (story.plate.estimate_id, story.state) == (before, CURRENT)
    states = {one.summary.estimate_id: one.summary.state for one in story.sets}
    assert states[while_merged] is OLD


def test_a_newer_project_that_comes_while_parts_are_merged(story: Story) -> None:
    older = with_objects(three_mf(saved=on(10), grams="20"), 1, ("b", "square"))
    story.file("a.3mf", older)
    choices = [PartChoice(name, None, None, (key,)) for name, key in (("A", "a"), ("B", "b"))]
    link(story, "a.3mf", *choices)
    refs = story.do(library.revision_refs, list(copies_on(story)))
    part_of = {ref.part_name: ref.part_id for ref in refs.values()}
    story.do(library.merge_parts, OWNER, part_of["B"], part_of["A"])

    newer = three_mf(saved=on(15), grams="30", infill="25")
    story.file("b.3mf", with_objects(newer, 2, ("b", "square"), ("lid", "lid")))
    link(story, "b.3mf", PartChoice("Lid", None, None, ("lid",)))
    assert sorted(copies_on(story).values()) == [1, 3]
    assert story.state is OLD

    story.do(library.undo, OWNER, story.last_entry("part.merged"))
    assert sorted(copies_on(story).values()) == [1, 1, 2]
    assert (story.in_use, story.state) == ("b.3mf", CURRENT)


def two_alike(parsed: ParsedFile, frames: int, rails: int) -> ParsedFile:
    """Two objects of one shape."""
    listed = with_objects(parsed, frames, ("b", "round"))
    [plate] = listed.plates
    frame, rail = plate.objects
    [place] = rail.placements
    placements = (place.model_copy(update={"copies": rails}),)
    rail = rail.model_copy(update={"copies": rails, "placements": placements})

    return listed.model_copy(
        update={"plates": (plate.model_copy(update={"objects": (frame, rail)}),)}
    )


def frame_and_rail(story: Story, *, has_file: bool) -> tuple[UUID, UUID]:
    """A plate with 1 frame and 3 rails, from a file or by hand with an STL for each."""
    if has_file:
        story.file("a.3mf", two_alike(three_mf(saved=on(10), grams="20"), 1, 3))
        choices = [PartChoice(name, None, None, (key,)) for name, key in (("A", "a"), ("B", "b"))]
        link(story, "a.3mf", *choices)
        copies = copies_on(story)

        return min(copies, key=copies.__getitem__), max(copies, key=copies.__getitem__)

    frame = plate_by_hand(story)
    assert story.model_id is not None
    part_id = story.do(library.add_part, OWNER, NewPart(story.model_id, "Rail"))
    rail = story.do(library.add_revision, OWNER, NewRevision(part_id, "1"))
    story.file("frame.stl", stl("round"), frame)
    story.file("rail.stl", stl("round"), rail)
    set_contents(story, (frame, 1), (rail, 3))
    type_figures(story, BLACK)

    return frame, rail


def merge_rail(story: Story, frame: UUID, rail: UUID) -> None:
    refs = story.do(library.revision_refs, [frame, rail])
    story.do(library.merge_parts, OWNER, refs[rail].part_id, refs[frame].part_id)


@pytest.mark.parametrize("route", ["file", "by hand", "entered"])
@pytest.mark.parametrize(
    ("before", "after", "expected", "state"),
    [
        (2, (7,), (2, 3), OLD),
        (2, (8,), (2, 3), OLD),
        (2, (10,), (4, 6), CURRENT),
        (None, (7,), (1, 3), OLD),
        (None, (8,), (2, 6), CURRENT),
        (2, (10, 7), (2, 3), OLD),
        (2, (7, 10), (4, 6), CURRENT),
    ],
)
def test_undoing_a_merge_after_the_copies_changed(
    story: Story,
    before: int | None,
    after: tuple[int, ...],
    expected: tuple[int, int],
    state: EstimateState,
    route: str,
) -> None:
    frame, rail = frame_and_rail(story, has_file=route == "file")

    if before is not None:
        change_copies(story, frame, before)

    merge_rail(story, frame, rail)
    [merged] = copies_on(story)

    for number in after:
        if route == "entered":
            set_contents(story, (merged, number))
        else:
            change_copies(story, merged, number)

    typed = type_figures(story, replace(BLACK, grams=Decimal(44)))
    assert (copies_on(story), story.state) == ({merged: after[-1]}, CURRENT)

    story.do(library.undo, OWNER, story.last_entry("part.merged"))
    assert copies_on(story) == {frame: expected[0], rail: expected[1]}
    states = {one.summary.estimate_id: one.summary.state for one in story.sets}
    assert states[typed] is state
    assert (story.plate.estimate_id == typed) or state is OLD

    # The undo is undone.
    story.do(library.undo, OWNER, story.last_entry("library.undone"))
    assert copies_on(story) == {merged: after[-1]}
    assert (story.plate.estimate_id, story.state) == (typed, CURRENT)


@pytest.mark.parametrize(("number", "expected", "state"), [(7, (2, 2), OLD), (8, (4, 4), CURRENT)])
def test_the_whole_project_after_a_merge_goes_first(
    story: Story, number: int, expected: tuple[int, int], state: EstimateState
) -> None:
    frame, rail = frame_and_rail(story, has_file=True)
    change_copies(story, frame, 2)
    merge_rail(story, frame, rail)
    [merged] = copies_on(story)
    change_copies(story, merged, 10)

    newer = three_mf(saved=on(15), grams="30", infill="25")
    story.file("b.3mf", two_alike(newer, 2, 2))
    assert copies_on(story) == {merged: 4}

    change_copies(story, merged, number)
    typed = type_figures(story, replace(BLACK, grams=Decimal(44)))
    story.do(library.undo, OWNER, story.last_entry("part.merged"))
    assert copies_on(story) == {frame: expected[0], rail: expected[1]}
    states = {one.summary.estimate_id: one.summary.state for one in story.sets}
    assert states[typed] is state


def test_undoing_a_merge_that_brought_another_revision(story: Story) -> None:
    """The plate never held the other part, only a revision of it while they were one."""
    first = plate_by_hand(story)
    assert story.model_id is not None
    other = story.do(library.add_part, OWNER, NewPart(story.model_id, "Rail"))
    second = story.do(library.add_revision, OWNER, NewRevision(other, "1"))
    before = story.plate.estimate_id
    kept = story.do(library.revision_refs, [first])[first].part_id
    story.use(second)
    story.do(library.merge_parts, OWNER, other, kept)
    assert copies_on(story) == {second: 1}

    while_merged = type_figures(story, replace(BLACK, grams=Decimal(44)))
    assert (story.plate.estimate_id, story.state) == (while_merged, CURRENT)

    story.do(library.undo, OWNER, story.last_entry("part.merged"))
    assert copies_on(story) == {first: 1}
    assert (story.plate.estimate_id, story.state) == (before, CURRENT)


def test_a_split_that_is_put_back_leaves_the_revision_that_is_printed(story: Story) -> None:
    first = plate_by_hand(story)
    part_id = story.do(library.revision_refs, [first])[first].part_id
    second = story.do(library.add_revision, OWNER, NewRevision(part_id, "2"))
    of_first = story.plate.estimate_id
    story.use(second)
    story.do(library.split_part, OWNER, part_id, [first], "Other")
    type_figures(story, BLACK)
    assert copies_on(story) == {second: 1}

    story.do(library.undo, OWNER, story.last_entry("part.split"))
    undone = story.last_entry("library.undone")
    story.do(library.set_preferred, OWNER, second, False)
    story.use(first)
    assert (copies_on(story), story.plate.estimate_id) == ({first: 1}, of_first)

    story.do(library.undo, OWNER, undone)
    assert (copies_on(story), story.plate.estimate_id) == ({first: 1}, of_first)
    assert story.state is CURRENT


# --- "Is this the shape you sliced?" --------------------------------------------------------------


def test_no_about_figures_that_are_not_in_use_makes_no_estimate_old(story: Story) -> None:
    revision_id = plate_by_hand(story)
    story.file("p.gcode", gcode())
    story.file("round.stl", stl("round"), revision_id)
    typed = next(one for one in story.sets if one.summary.model_file_id is None)
    story.do(service.answer_shape, OWNER, typed.summary.estimate_id, ShapeAnswer.YES)
    assert (story.in_use, story.state) == ("typed", CURRENT)

    beside = story.set_of("p.gcode").summary.estimate_id
    story.do(service.answer_shape, OWNER, beside, ShapeAnswer.NO)
    assert story.state_of("p.gcode") is OLD
    assert newest_detail(story, "estimate.shape_answered") == "No."
