"""Another unit for an STL, through the library, the job and the real reader process (E23)."""

import struct
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import numpy as np
import pytest

import filamentry.modules  # noqa: F401 - the listeners between the modules
from filamentry.activity.contracts import OWNER
from filamentry.imports import (
    figure_facts,
    figure_unit_queue,
    figure_unit_reading,
    figure_units,
    service,
    shapes,
)
from filamentry.imports.contracts import (
    ImportTarget,
    ImportTargetKind,
    NewPlate,
    PlateContent,
    PlateRequirement,
)
from filamentry.imports.figures.state import Reason
from filamentry.imports.models import ImportRecord, PlateStateRow
from filamentry.imports.parsing.reader import read_file as really_read
from filamentry.imports.parsing.types import ParsedFile, ParseRefused
from filamentry.library import service as library
from filamentry.library import undoing
from filamentry.library.contracts import NewPart, NewRevision, SizeUnit, UnitSave
from filamentry.library.models import Revision
from tests.test_imports_figures_story import CURRENT, OLD, Story, on, story, three_mf
from tests.test_imports_support import fake_reader, importer, library_notes

__all__ = ["fake_reader", "importer", "library_notes", "story"]

SMALL = (1.0, 0.5, 0.5)
# In inches 25.4 x 12.7 x 12.7 mm: within 0.001 mm of that, but enough for another fingerprint.
LARGE_AGAIN = (25.4007, 12.7007, 12.7007)
# Another shape than the small one, but close enough to be "sliced again".
CLOSE = (1.05, 0.5, 0.5)


def block_points(
    size: tuple[float, float, float],
) -> tuple[np.ndarray, list[tuple[int, int, int]]]:
    """A block of which one corner is cut off, so that it fits in one position only."""
    x, y, z = size
    points = np.array(
        [(0, 0, 0), (x, 0, 0), (0, y, 0), (0, 0, z), (x, y / 2, 0), (x / 3, y, z)], dtype=float
    )
    faces = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 4), (1, 4, 5), (1, 5, 3), (2, 3, 5), (2, 5, 4)]

    return points, faces


def a_block(path: Path, size: tuple[float, float, float]) -> bytes:
    points, faces = block_points(size)
    body = b"".join(
        struct.pack("<12fH", 0, 0, 0, *points[list(face)].reshape(-1), 0) for face in faces
    )
    # The name makes the bytes unique: the same content twice is one file.
    content = path.stem.encode().ljust(80, b"\0") + struct.pack("<I", len(faces)) + body
    path.write_bytes(content)

    return content


@dataclass
class Block:
    content: bytes
    parsed: ParsedFile

    @property
    def fingerprint(self) -> str:
        found = self.parsed.objects[0].fingerprint
        assert found is not None

        return found


def read_block(tmp_path: Path, name: str, size: tuple[float, float, float]) -> Block:
    path = tmp_path / f"{name}.stl"
    content = a_block(path, size)

    return Block(content, really_read(path, path.name, tmp_path / f"{name}-out"))


def as_3mf(block: Block, **details: object) -> ParsedFile:
    """What a 3MF says about a plate with this block. Its bytes stay those of the block."""
    parsed = three_mf(block.fingerprint, **details)  # type: ignore[arg-type]
    [entry] = block.parsed.objects
    sizes = {
        "size_x": entry.size_x,
        "size_y": entry.size_y,
        "size_z": entry.size_z,
        "triangle_count": entry.triangle_count,
    }

    return parsed.model_copy(update={"objects": (parsed.objects[0].model_copy(update=sizes),)})


@dataclass
class StoryOfRevision(Story):
    """The plate is the one with this revision, also when the model has more of them."""

    revision_id: UUID | None = None

    @property
    def plate(self) -> PlateRequirement:
        assert self.model_id is not None

        with self.factory() as session:
            plates = service.plates_for_model(session, self.model_id)

        [plate] = [
            one
            for one in plates
            if self.revision_id in {content.revision_id for content in one.contents}
        ]

        return plate


@dataclass
class UnitStory:
    """A model with an STL of 1 x 0.5 x 0.5 on its plate, and blocks of 25.4 mm beside it."""

    story: Story
    revision_id: UUID
    other_id: UUID
    tmp_path: Path

    def as_another_part(self) -> None:
        assert self.story.model_id is not None
        part = NewPart(self.story.model_id, "Lid", first_part_name="Sleeve")
        part_id = self.story.do(library.add_part, OWNER, part)
        self.other_id = self.story.do(library.add_revision, OWNER, NewRevision(part_id, "1"))

    def add(
        self, name: str, size: tuple[float, float, float], revision_id: UUID, **details: object
    ) -> UUID:
        block = read_block(self.tmp_path, name, size)
        target = ImportTarget(ImportTargetKind.REVISION, revision_id=revision_id)
        record = self.story.importer.one(name, block.content, as_3mf(block, **details), target)
        self.story.files[name] = record
        file_id: UUID = record.model_file_id

        return file_id

    def add_large(self, name: str, **details: object) -> UUID:
        """First with another revision, and then moved to this one."""
        file_id = self.add(name, LARGE_AGAIN, self.other_id, **details)
        self.story.do(service.file_moved, OWNER, file_id, self.other_id, self.revision_id)

        return file_id

    def choose(self, unit: SizeUnit) -> UUID:
        with self.story.factory() as session, session.begin():
            version = session.get_one(Revision, self.revision_id).version
            entry = library.set_unit(
                session, OWNER, self.revision_id, UnitSave(version=version, choice=unit)
            )

        assert entry is not None

        return entry

    def undo(self, entry: UUID) -> None:
        self.story.do(undoing.undo, OWNER, entry)

    def read(self) -> None:
        self.story.importer.run()

    @property
    def project(self) -> UUID | None:
        project = self.story.plate.project

        return project.model_file_id if project else None


@pytest.fixture
def units(story: Story, tmp_path: Path) -> UnitStory:
    small = read_block(tmp_path, "sleeve-b", SMALL)
    record = story.importer.one("sleeve-b.stl", small.content, small.parsed)
    part = story.do(library.parts_of, record.model_id)[0]
    revision_id = part.best_revision.revision_id
    story = StoryOfRevision(
        story.importer,
        story.factory,
        record.model_id,
        {"sleeve-b.stl": record},
        revision_id=revision_id,
    )
    other_id = story.do(library.add_older_revision, OWNER, NewRevision(part.part_id, "other"))

    return UnitStory(story, revision_id, other_id, tmp_path)


pytestmark = pytest.mark.postgres


def test_criterion_103_a_sliced_file_of_the_size_in_inches(units: UnitStory) -> None:
    story = units.story
    units.add_large("sleeve.gcode.3mf", is_sliced=True, grams="20")
    figures = story.set_of("sleeve.gcode.3mf").summary
    assert figures.state is OLD

    entry = units.choose(SizeUnit.INCH)
    # Read in the background: until then the page shows the state from before.
    assert story.state_of("sleeve.gcode.3mf") is OLD
    units.read()
    assert (story.in_use, story.state) == ("sleeve.gcode.3mf", CURRENT)

    units.undo(entry)
    assert story.state_of("sleeve.gcode.3mf") is CURRENT
    units.read()
    assert story.state_of("sleeve.gcode.3mf") is OLD

    units.choose(SizeUnit.INCH)
    units.choose(SizeUnit.UNKNOWN)
    units.read()
    after = story.set_of("sleeve.gcode.3mf").summary
    plate = story.plate
    assert plate.state is not None
    assert plate.state.reason == Reason.SIZE_UNKNOWN.value
    assert (plate.total_grams, plate.duration_s) == (Decimal(20), 3600)
    assert after.state.value == "couldnt_compare"


def test_criterion_103_typed_figures_keep_their_state(units: UnitStory) -> None:
    story = units.story
    contents = (PlateContent(units.revision_id, 1),)
    assert story.model_id is not None
    plates = story.do(service.plates_for_model, story.model_id)

    if not plates:
        new = NewPlate(story.model_id, "Plate 1", contents, total_grams=Decimal(9), duration_s=60)
        story.do(service.create_plate, OWNER, new)

    before = story.plate
    entry = units.choose(SizeUnit.INCH)
    units.read()
    changed = story.plate
    units.undo(entry)
    units.read()
    after = story.plate

    states = [one.state.state if one.state else None for one in (before, changed, after)]
    assert len(set(states)) == 1
    assert before.total_grams == changed.total_grams == after.total_grams


def test_criterion_104_the_project_goes_and_comes_back(units: UnitStory) -> None:
    story = units.story
    small = units.add("small.3mf", SMALL, units.revision_id, saved=on(10), grams="20")
    assert (units.project, story.in_use, story.state) == (small, "small.3mf", CURRENT)

    entry = units.choose(SizeUnit.INCH)
    units.read()
    stl_id = story.files["sleeve-b.stl"].model_file_id
    assert (units.project, story.state_of("small.3mf")) == (None, OLD)
    assert story.plate.slice_first is not None
    assert story.plate.slice_first.model_file_id == stl_id
    assert story.do(service.shape_file, units.revision_id) == stl_id

    units.undo(entry)
    units.read()
    assert (units.project, story.in_use, story.state) == (small, "small.3mf", CURRENT)

    # And once more: the STL still is the file that gave the shape.
    units.choose(SizeUnit.INCH)
    units.read()
    assert units.project is None


def test_criterion_104_a_listed_3mf_of_the_new_size_becomes_the_project(units: UnitStory) -> None:
    story = units.story
    small = units.add("small.3mf", SMALL, units.revision_id, saved=on(10), grams="20")
    # It was filed under another part by mistake, with a plate of its own there.
    units.as_another_part()
    large = units.add_large("large.3mf", saved=on(11), grams="300")
    assert (units.project, story.state_of("large.3mf")) == (small, OLD)

    entry = units.choose(SizeUnit.INCH)
    units.read()
    assert (units.project, story.in_use, story.state) == (large, "large.3mf", CURRENT)

    units.undo(entry)
    units.read()
    assert (units.project, story.in_use, story.state) == (small, "small.3mf", CURRENT)


def test_a_shape_accepted_in_mm_doesnt_count_in_inches(units: UnitStory) -> None:
    """ "Revision b, sliced again" was said of the size that the revision had."""
    story = units.story
    accepted = units.add("close.3mf", CLOSE, units.other_id)
    objects = tuple(
        figure_facts.shape_of_object(one)
        for one in read_block(units.tmp_path, "close.3mf", CLOSE).parsed.objects
    )
    story.do(shapes.register, units.revision_id, accepted, objects, is_accepted_beside=True)

    def accepted_now() -> frozenset[str]:
        with story.factory() as session:
            return shapes.of_revisions(session, [units.revision_id])[units.revision_id].accepted

    in_mm = accepted_now()
    assert in_mm == {objects[0].shape}

    entry = units.choose(SizeUnit.INCH)
    units.read()
    assert accepted_now() == frozenset()

    # A file of that old size never gives the revision its shape back (E14).
    stl_id = story.files["sleeve-b.stl"].model_file_id
    story.do(service.file_moved, OWNER, accepted, units.other_id, units.revision_id)
    assert story.do(shapes.giving_file, units.revision_id) == stl_id

    units.undo(entry)
    units.read()
    assert accepted_now() == in_mm


def test_reading_it_twice_changes_nothing(units: UnitStory) -> None:
    story = units.story
    units.add("small.3mf", SMALL, units.revision_id, saved=on(10), grams="20")
    units.choose(SizeUnit.INCH)
    units.read()

    def stored() -> object:
        with story.factory() as session:
            row = session.get_one(PlateStateRow, story.plate.plate_id)

            return row.last_number, row.state

    before = stored()
    story.do(lambda session: figure_unit_queue.read_in_unit_later(session, [units.revision_id]))
    units.read()
    assert stored() == before


def test_an_stl_that_cant_be_read_again_never_keeps_figures_current(
    units: UnitStory, monkeypatch: pytest.MonkeyPatch
) -> None:
    story = units.story
    units.add("small.3mf", SMALL, units.revision_id, saved=on(10), grams="20")

    def refuse(*_: object, **__: object) -> None:
        raise ParseRefused("unreadable", "Couldn't read this file.")

    monkeypatch.setattr(figure_unit_reading, "read_in_unit", refuse)
    monkeypatch.setattr(figure_units, "MAX_ATTEMPTS", 1)
    units.choose(SizeUnit.INCH)
    units.read()
    assert story.state is not CURRENT

    units.choose(SizeUnit.MM)
    units.read()
    assert (story.in_use, story.state) == ("small.3mf", CURRENT)


def test_the_page_can_change_the_unit_with_a_3mf_of_the_same_shape(units: UnitStory) -> None:
    """The STL gave the shape, so its unit is the owner's to say (D2, criterion 15)."""
    units.add("small.3mf", SMALL, units.revision_id, saved=on(10))
    stl_id = units.story.files["sleeve-b.stl"].model_file_id
    assert units.story.do(shapes.giving_file, units.revision_id) == stl_id
    assert units.story.do(service.shape_file, units.revision_id) == stl_id


def test_the_record_keeps_what_was_read_first(units: UnitStory) -> None:
    record = units.story.files["sleeve-b.stl"]
    units.choose(SizeUnit.INCH)
    units.read()

    with units.story.factory() as session:
        assert session.get_one(ImportRecord, record.id).found == record.found
