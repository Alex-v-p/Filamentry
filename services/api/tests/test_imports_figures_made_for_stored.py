"""Figures keep what they were made for, through the service functions and the database."""

from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

import pytest

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.imports import service
from filamentry.imports.contracts import EstimateState, FilamentChoice, PlateChange
from filamentry.library import service as library
from filamentry.library.contracts import NewRevision
from tests.test_imports_figures_plate_changes import (
    BLACK,
    copies_on,
    plate_by_hand,
    type_figures,
)
from tests.test_imports_figures_story import (
    CURRENT,
    OLD,
    Story,
    gcode,
    on,
    stl,
    story,
    three_mf,
)
from tests.test_imports_figures_undo_stored import (
    REPLACED,
    change_copies,
    frame_and_rail,
    merge_rail,
)
from tests.test_imports_support import fake_reader, importer, library_notes

__all__ = ["fake_reader", "importer", "library_notes", "story"]

pytestmark = pytest.mark.postgres

type Enter = Callable[[Story], UUID]


def typed(story: Story) -> UUID:
    return type_figures(story, replace(BLACK, grams=Decimal(160)))


def ticked(story: Story) -> UUID:
    story.file("p.gcode", gcode("160"))
    story.tick("p.gcode")

    return story.set_of("p.gcode").summary.estimate_id


each_kind = pytest.mark.parametrize("enter", [typed, ticked], ids=lambda one: one.__name__)


def state_of(story: Story, estimate_id: UUID) -> EstimateState:
    found = {one.summary.estimate_id: one.summary.state for one in story.sets}

    return found[estimate_id]


@each_kind
def test_undoing_and_putting_back_the_copies(story: Story, enter: Enter) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="20"))
    [revision_id] = copies_on(story)
    change_copies(story, revision_id, 8)
    figures = enter(story)
    assert state_of(story, figures) is CURRENT

    undone = story.undo_last("plate.changed")
    assert (copies_on(story), state_of(story, figures)) == ({revision_id: 1}, OLD)
    assert (story.in_use, story.state) == ("a.3mf", CURRENT)

    story.do(service.undo_event, OWNER, undone)
    assert (copies_on(story), state_of(story, figures)) == ({revision_id: 8}, CURRENT)


@each_kind
def test_copies_changed_twice_are_undone_in_their_order(story: Story, enter: Enter) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="20"))
    [revision_id] = copies_on(story)
    change_copies(story, revision_id, 8)
    first = story.last_entry("plate.changed")
    figures = enter(story)
    change_copies(story, revision_id, 5)
    second = story.last_entry("plate.changed")

    with pytest.raises(ConflictError):
        story.do(service.undo_event, OWNER, first)

    story.do(service.undo_event, OWNER, second)
    assert (copies_on(story), state_of(story, figures)) == ({revision_id: 8}, CURRENT)

    undone = story.do(service.undo_event, OWNER, first)
    assert (copies_on(story), state_of(story, figures)) == ({revision_id: 1}, OLD)

    story.do(service.undo_event, OWNER, undone)
    assert (copies_on(story), state_of(story, figures)) == ({revision_id: 8}, CURRENT)


@each_kind
def test_two_changes_undone_out_of_order(story: Story, enter: Enter) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="20"))
    [revision_id] = copies_on(story)
    change_copies(story, revision_id, 8)
    figures = enter(story)
    change = PlateChange(nozzle_mm=Decimal("0.6"))
    story.do(service.change_plate, OWNER, story.plate.plate_id, change)
    assert state_of(story, figures) is OLD

    undone = story.undo_last("plate.changed")
    assert state_of(story, figures) is OLD

    story.undo_last("plate.settings_changed")
    assert (copies_on(story), state_of(story, figures)) == ({revision_id: 1}, OLD)

    story.do(service.undo_event, OWNER, undone)
    assert (copies_on(story), state_of(story, figures)) == ({revision_id: 8}, CURRENT)


@each_kind
def test_undoing_and_putting_back_a_newer_project(story: Story, enter: Enter) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="20"))
    story.file("b.3mf", three_mf(saved=on(15), grams="30", infill="25"))
    figures = enter(story)
    assert state_of(story, figures) is CURRENT

    undone = story.undo_last(REPLACED)
    assert state_of(story, figures) is OLD

    story.do(service.undo_event, OWNER, undone)
    assert state_of(story, figures) is CURRENT


def test_undoing_and_putting_back_another_colour(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="20"))
    change = PlateChange(filaments=(FilamentChoice("PETG", "White"),))
    story.do(service.change_plate, OWNER, story.plate.plate_id, change)
    entry = story.last_entry("plate.settings_changed")
    figures = type_figures(story, replace(BLACK, colour_name="White", grams=Decimal(160)))
    assert state_of(story, figures) is CURRENT

    undone = story.do(service.undo_event, OWNER, entry)
    assert state_of(story, figures) is OLD

    story.do(service.undo_event, OWNER, undone)
    assert state_of(story, figures) is CURRENT


def test_undoing_a_nozzle_on_a_plate_without_a_project(story: Story) -> None:
    revision_id = plate_by_hand(story)
    story.file("round.stl", stl("round"), revision_id)
    change = PlateChange(nozzle_mm=Decimal("0.6"))
    story.do(service.change_plate, OWNER, story.plate.plate_id, change)
    figures = typed(story)
    assert state_of(story, figures) is CURRENT

    undone = story.undo_last("plate.settings_changed")
    assert state_of(story, figures) is EstimateState.COULDNT_COMPARE

    story.do(service.undo_event, OWNER, undone)
    assert state_of(story, figures) is CURRENT


@each_kind
def test_undoing_and_putting_back_a_merge_and_the_copies(story: Story, enter: Enter) -> None:
    frame, rail = frame_and_rail(story, has_file=True)
    merge_rail(story, frame, rail)
    [merged] = copies_on(story)
    change_copies(story, merged, 7)
    copies = story.last_entry("plate.changed")
    figures = enter(story)
    assert state_of(story, figures) is CURRENT

    story.do(library.undo, OWNER, story.last_entry("part.merged"))
    assert state_of(story, figures) is OLD

    story.do(library.undo, OWNER, story.last_entry("library.undone"))
    assert (copies_on(story), state_of(story, figures)) == ({merged: 7}, CURRENT)

    story.do(service.undo_event, OWNER, copies)
    assert (copies_on(story), state_of(story, figures)) == ({merged: 4}, OLD)


@each_kind
def test_undoing_and_putting_back_a_split(story: Story, enter: Enter) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="20"))
    [printed] = copies_on(story)
    change_copies(story, printed, 8)
    copies = story.last_entry("plate.changed")
    part_id = story.do(library.revision_refs, [printed])[printed].part_id
    other = story.do(library.add_revision, OWNER, NewRevision(part_id, "2"))
    story.use(printed)
    story.do(library.split_part, OWNER, part_id, [other], "Other", first_part_name="First")
    figures = enter(story)
    assert state_of(story, figures) is CURRENT

    story.do(library.undo, OWNER, story.last_entry("part.split"))
    assert state_of(story, figures) is CURRENT

    story.do(library.undo, OWNER, story.last_entry("library.undone"))
    assert (copies_on(story), state_of(story, figures)) == ({printed: 8}, CURRENT)

    story.do(service.undo_event, OWNER, copies)
    assert (copies_on(story), state_of(story, figures)) == ({printed: 1}, OLD)
