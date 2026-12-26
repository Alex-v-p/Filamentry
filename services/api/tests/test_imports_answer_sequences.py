"""What holds for every import, whatever the file holds and whatever the owner answers.

The cases are generated with fixed seeds. Each one is a small model (one to three parts), a file for
it (one to four kinds of objects) and a further file, which can be the same project again or its
G-code. All kinds of answers to the first file are
tried. The further file comes in at every point in between, also while the first still waits, and
both are then answered to the end in one random order. After each step the rules below are checked
against the database, without using the matching code itself.
"""

import os
import random
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from itertools import combinations
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Connection, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.imports import decisions
from filamentry.imports.contracts import ImportTarget, ImportTargetKind
from filamentry.imports.decisions import RevisionAction
from filamentry.imports.linking import PartChoice
from filamentry.imports.models import ImportRecord, Plate, PlateContentRow, ProjectObject
from filamentry.imports.objects import objects_on_plate
from filamentry.imports.parsing.types import ParsedFile
from filamentry.library import service as library
from tests.test_imports_support import (
    FakeReader,
    Importer,
    described,
    fake_reader,
    into_model,
    library_notes,
)
from tests.test_imports_unsure_answers import gcode

__all__ = ["fake_reader", "library_notes"]

pytestmark = pytest.mark.postgres

# One model with its files each. Any other seed has to pass too; these are quick.
SEEDS = (300, 301, 303, 2017, 2032, 2039, 2041, 2043, 2044, 2046, 2059)

PART_NAMES = ("left", "right", "base")
OTHER_NAMES = ("cap", "lid")
KNOWN_SHAPES = ("side", "side", "flat", "tall")  # two parts often have the same shape
NEW_SHAPES = ("new-1", "new-2", "new-3")

# Object key to name and shape. A key may end in ``*N`` for N copies.
Objects = dict[str, tuple[str, str | None]]
PartRevision = tuple[UUID, UUID]


@dataclass(frozen=True)
class Placed:
    """An object of a project with the part revision it is linked to."""

    name: str
    shape: str | None
    link: PartRevision | None


@dataclass(frozen=True)
class PlateNow:
    project_id: UUID | None
    objects: dict[str, int]
    contents: dict[PartRevision, int]
    unassigned: list[str]


@dataclass(frozen=True)
class Snapshot:
    objects: dict[tuple[UUID, str], Placed]
    plates: dict[UUID, PlateNow]
    part_names: dict[UUID, str]  # only of parts that have a name
    in_use: dict[UUID, UUID]  # part to revision


@dataclass(frozen=True)
class Step:
    """One upload or answer: what the owner said with it, and nothing else."""

    record_id: UUID
    label: str
    parts_said: frozenset[UUID] = frozenset()  # named for the file, not per object
    adds_part: bool = False
    # Object key to the part that the owner put it in. None: a part that did not exist yet.
    objects_said: dict[str, UUID | None] = field(default_factory=dict)
    is_one_part: bool = False


Answer = tuple[Step, Callable[[Session, Any], object]]


def file_of(chooser: random.Random, model: Objects | None) -> Objects:
    """Objects for a file; without ``model`` one per part, to make the model from."""
    if model is None:
        names = PART_NAMES[: chooser.randint(1, 3)]
        kinds: list[tuple[str, str | None]] = [
            (name, chooser.choice(KNOWN_SHAPES)) for name in names
        ]
    else:
        shapes = [shape for _, shape in model.values()]
        kinds = []

        for _ in range(chooser.randint(1, 4)):
            name = chooser.choice([*PART_NAMES, *PART_NAMES, *OTHER_NAMES])
            shape = chooser.choice([*shapes, *NEW_SHAPES])
            kinds.append((name, shape))

    objects: Objects = {}
    used_names = set()

    # The reader merges equal objects, and tells a second shape under one name apart by its key.
    for name, shape in dict.fromkeys(kinds):
        key = f"{name}#{shape}" if name in used_names else name
        used_names.add(name)
        objects[f"{key}*{chooser.randint(1, 3)}"] = (name, shape)

    return objects


@dataclass
class World:
    importer: Importer
    session_factory: sessionmaker[Session]
    connection: Connection
    model_id: UUID
    trail: list[str]
    # The last link an object had, per project and object, also while it waits for a part again.
    last_link: dict[tuple[UUID, str], PartRevision] = field(default_factory=dict)
    # The project of every file with shapes. Record IDs rise with the time of the upload.
    project_of: dict[UUID, UUID] = field(default_factory=dict)
    # Objects the owner saw in a parts question and did not put in any part.
    left_out: set[tuple[UUID, str]] = field(default_factory=set)
    stored: set[UUID] = field(default_factory=set)  # the files that have a project

    @contextmanager
    def undone_afterwards(self) -> Iterator[None]:
        savepoint = self.connection.begin_nested()
        trail = list(self.trail)
        last_link = dict(self.last_link)
        project_of = dict(self.project_of)
        left_out = set(self.left_out)
        stored = set(self.stored)

        try:
            yield
        finally:
            savepoint.rollback()
            self.trail = trail
            self.last_link = last_link
            self.project_of = project_of
            self.left_out = left_out
            self.stored = stored

    def snapshot(self) -> Snapshot:
        with self.session_factory() as session:
            rows = list(session.scalars(select(ProjectObject)))
            contents = list(session.scalars(select(PlateContentRow)))
            used = [row.revision_id for row in rows if row.revision_id]
            used += [content.revision_id for content in contents]
            refs = library.revision_refs(session, used)
            on_plate: defaultdict[UUID, dict[PartRevision, int]] = defaultdict(dict)

            for content in contents:
                part_id = refs[content.revision_id].part_id
                on_plate[content.plate_id][part_id, content.revision_id] = content.copies

            return Snapshot(
                objects={
                    (row.project_id, row.key): Placed(
                        row.name,
                        row.fingerprint,
                        (refs[row.revision_id].part_id, row.revision_id)
                        if row.revision_id
                        else None,
                    )
                    for row in rows
                },
                plates={
                    plate.id: PlateNow(
                        plate.project_id,
                        dict(plate.objects),
                        on_plate[plate.id],
                        list(plate.unassigned_objects),
                    )
                    for plate in session.scalars(select(Plate))
                },
                part_names={
                    part.part_id: part.name
                    for part in library.parts_of(session, self.model_id)
                    if part.name
                },
                in_use={
                    part.part_id: part.best_revision.revision_id
                    for part in library.parts_of(session, self.model_id)
                    if part.best_revision
                },
            )

    def take(self, answer: Answer) -> None:
        """Gives one answer and checks what it did."""
        step, give = answer
        before = self.snapshot()
        record = self.importer.record(step.record_id)

        with self.session_factory() as session, session.begin():
            give(session, record)

        if record.question["kind"] == "parts":
            asked = {key for part in record.question["parts"] for key in part["object_keys"]}
            left_out = set() if step.is_one_part else asked - step.objects_said.keys()
            self.left_out |= {(record.project_id, key) for key in left_out}

            # Such an object starts again: the next file goes by its shape and name.
            for key in left_out:
                self.last_link.pop((record.project_id, key), None)

        self.check(before, step)
        self._check_older_file(before, step, record.question)

        after = self.importer.record(step.record_id)
        order = ["belongs_to", "new_revision", "parts"]

        # Every answer leads to a later kind of question or to none, so there is no loop.
        if after.question is not None:
            assert order.index(after.question["kind"]) > order.index(record.question["kind"])

    def upload(
        self, name: str, objects: Objects, shape: str, target: ImportTarget, is_slice: bool = False
    ) -> UUID:
        before = self.snapshot()
        self.trail.append(f"upload {objects} to {target.kind}")
        content = f"{shape} {objects} {len(self.trail)}".encode()
        parsed = slice_of(objects) if is_slice else described(objects, shape=shape)
        record = self.importer.one(name, content, parsed, target)
        said = frozenset[UUID]()

        if target.revision_id:
            with self.session_factory() as session:
                ref = library.revision_refs(session, [target.revision_id])[target.revision_id]
                said = frozenset([ref.part_id])

        self.trail.pop()
        self.check(before, Step(record.id, f"upload {objects} to {target.kind}", said))

        record_id: UUID = record.id

        return record_id

    def records(self) -> list[Any]:
        with self.session_factory() as session:
            return list(session.scalars(select(ImportRecord)))

    def answers(self, record_id: UUID) -> list[Answer]:
        """Every kind of answer the API takes for the question that is open."""
        record = self.importer.record(record_id)
        question = record.question

        if question is None:
            return []

        with self.session_factory() as session:
            part_ids = [part.part_id for part in library.parts_of(session, self.model_id)]

        if question["kind"] == "belongs_to":
            return _belongs_answers(record, self.model_id)

        if question["kind"] == "new_revision":
            return _revision_answers(record, part_ids)

        return _parts_answers(record, len(part_ids) == 1)

    def check(self, before: Snapshot, step: Step) -> None:
        self.trail.append(step.label)
        after = self.snapshot()
        record = self.importer.record(step.record_id)
        found = ParsedFile.model_validate(record.found)
        story = " > ".join(self.trail)

        self._check_copies(before, after, record, found, step, story)

        # A file that became a model of its own has nothing to be mistaken for.
        if record.model_id in (None, self.model_id):
            self._check_links(before, after, record, found, step, story)

        self._check_revisions(before, after, story)

        has_shapes = found.geometry is not None

        is_new_here = record.model_id == self.model_id and record.id not in self.project_of

        if has_shapes and is_new_here and record.project_id is not None:
            later_files = [
                record_id
                for record_id, project_id in self.project_of.items()
                if project_id == record.project_id and record_id > record.id
            ]
            assert not later_files, story
            self.project_of[record.id] = record.project_id

    def _check_copies(
        self,
        before: Snapshot,
        after: Snapshot,
        record: Any,
        found: ParsedFile,
        step: Step,
        story: str,
    ) -> None:
        """Every copy of the file is on its plate once, under a part or under its own name."""
        for plate_id, plate in after.plates.items():
            assigned = sum(plate.contents.values())
            waiting = [
                after.objects[plate.project_id, key].name
                for key, copies in plate.objects.items()
                if plate.project_id and after.objects[plate.project_id, key].link is None
                for _ in range(copies)
            ]

            assert plate.unassigned == sorted(waiting), story
            assert assigned + len(waiting) == sum(plate.objects.values()), story

            if plate.project_id != record.project_id and plate_id in before.plates:
                assert plate == _with_parts_in_use(before.plates[plate_id], after), story

        if record.project_id is not None and record.id not in self.stored:
            self.stored.add(record.id)
            self.left_out -= {(record.project_id, entry.key) for entry in found.objects}
            self._check_plate_of(record, before, after, found, story)

        self._check_waiting(after, story)

    def _check_plate_of(
        self, record: Any, before: Snapshot, after: Snapshot, found: ParsedFile, story: str
    ) -> None:
        """A sliced file never changes what a plate holds (D3), it only brings figures."""
        [(plate_id, plate)] = [
            (plate_id, plate)
            for plate_id, plate in after.plates.items()
            if plate.project_id == record.project_id
        ]
        known = before.plates.get(plate_id)
        in_file = objects_on_plate(found.plates[0])
        linked = [after.objects[record.project_id, key].link for key in in_file]
        # Nor does a file of a revision that isn't in use.
        is_of_plate = found.geometry is not None and all(
            link is None or after.in_use.get(link[0]) == link[1] for link in linked
        )

        if known is None or is_of_plate:
            assert plate.objects == in_file, story
        else:
            assert plate.objects in (in_file, known.objects), story

    def _check_waiting(self, after: Snapshot, story: str) -> None:
        """An object without a part is asked about, and a question has something left to ask."""
        asked_keys: set[tuple[UUID, str]] = set()

        for record in self.records():
            if record.question is None or record.question["kind"] != "parts":
                continue

            keys = {
                (record.project_id, key)
                for part in record.question["parts"]
                for key in part["object_keys"]
            }
            asked_keys |= keys
            assert any(after.objects[key].link is None for key in keys), story

        for plate in after.plates.values():
            if plate.project_id is None:
                continue

            waiting = {
                (plate.project_id, key)
                for key in plate.objects
                if after.objects[plate.project_id, key].link is None
            }
            assert waiting <= asked_keys | self.left_out, story

    def _check_links(
        self,
        before: Snapshot,
        after: Snapshot,
        record: Any,
        found: ParsedFile,
        step: Step,
        story: str,
    ) -> None:
        """An object is linked by its own words, by the owner's, or not at all."""
        shapes_of: defaultdict[UUID, set[str | None]] = defaultdict(set)
        names_of: defaultdict[UUID, set[str]] = defaultdict(set)
        known_parts = set(before.part_names) | {
            placed.link[0] for placed in before.objects.values() if placed.link
        }

        for placed in before.objects.values():
            if placed.link:
                shapes_of[placed.link[0]].add(placed.shape)
                names_of[placed.link[0]].add(placed.name)

        for part_id, name in before.part_names.items():
            names_of[part_id].add(name)

        shapes_in_file = {entry.fingerprint for entry in found.objects}
        names_in_file = {entry.name for entry in found.objects}
        landed: defaultdict[UUID, set[str | None]] = defaultdict(set)

        for (project_id, key), placed in after.objects.items():
            earlier = before.objects.get((project_id, key))
            # A shape that was not known before does not contradict the link the object had.
            is_same = (
                earlier and earlier.link == placed.link and earlier.shape in (None, placed.shape)
            )

            if placed.link is None or is_same:
                continue

            part_id = placed.link[0]

            assert project_id == record.project_id, story

            if step.objects_said or step.is_one_part:
                said = step.objects_said.get(key)
                assert step.is_one_part or key in step.objects_said, story
                assert said in (None, part_id), story
                continue

            is_said = part_id in step.parts_said or (step.adds_part and part_id not in known_parts)
            names_of_shape = {
                entry.name for entry in found.objects if entry.fingerprint == placed.shape
            }
            is_known_as_one = any(names_of_shape <= names for names in names_of.values())
            is_whole_file = len(shapes_in_file) == 1 and (
                len(names_of_shape) == 1 or is_known_as_one
            )

            # Without shapes only a known name says which part it is.
            if found.geometry is None:
                is_only_name = len(names_in_file) == 1 and (is_said or len(known_parts) <= 1)
                assert placed.name in names_of[part_id] or is_only_name, story
                continue

            # The owner said what the one thing in this file is.
            if is_whole_file and (is_said or len(known_parts) <= 1):
                continue

            others_with_name = {p for p in known_parts if placed.name in names_of[p]} - {part_id}
            knows_name = placed.name in names_of[part_id]

            if placed.shape in shapes_of[part_id]:
                assert knows_name or not others_with_name, story
                assert knows_name or len(names_of_shape) == 1, story
                continue

            # Only its name was known until now, for example from G-code.
            is_first_shape = knows_name and not shapes_of[part_id] - {None}

            # A shape this part never had needs the owner's word, and only one shape can be meant.
            assert is_said or is_first_shape, story
            landed[part_id].add(placed.shape)
            rivals = {
                entry.fingerprint
                for entry in found.objects
                if entry.fingerprint not in {placed.shape, *shapes_of[part_id]}
                and (entry.name in names_of[part_id] if knows_name else True)
                and entry.name != placed.name
                and not is_other_part(before.objects.get((project_id, entry.key)), part_id)
                and not any(
                    entry.fingerprint in shapes_of[other] and entry.name in names_of[other]
                    for other in known_parts - {part_id}
                )
            }

            if knows_name:
                assert not rivals, story
            else:
                known_shapes = {shape for shapes in shapes_of.values() for shape in shapes}
                assert len(names_of_shape) == 1, story
                assert rivals <= known_shapes | shapes_named_after(step, found, names_of), story

        assert all(len(shapes) == 1 for shapes in landed.values()), story

        # What the owner said happened, unless a later file changed that object.
        shape_in_file = {entry.key: entry.fingerprint for entry in found.objects}

        for key in shape_in_file if step.is_one_part else step.objects_said:
            earlier = before.objects[record.project_id, key]
            now = after.objects[record.project_id, key]
            shapes = {earlier.shape, shape_in_file[key]} - {None}

            if earlier.link is None and len(shapes) <= 1:
                assert now.link is not None, story
                assert step.objects_said.get(key) in (None, now.link[0]), story

    def _check_older_file(self, before: Snapshot, step: Step, question: dict[str, Any]) -> None:
        """An older file brings no revision into use once a newer one changed its project."""
        project_id = question.get("project_id")
        is_late = any(
            str(project) == project_id and record_id > step.record_id
            for record_id, project in self.project_of.items()
        )

        if question["kind"] == "new_revision" and is_late:
            in_use = self.snapshot().in_use
            assert before.in_use.items() <= in_use.items(), " > ".join(self.trail)

    def check_next_version(self, uploads: dict[UUID, tuple[str, Objects]]) -> None:
        """After everything, the next file changes the project of the newest upload."""
        # Another file name can change the same project, and then says little about the next one.
        if any(
            name != "kit.3mf" or key not in self.project_of for key, (name, _) in uploads.items()
        ):
            return

        newest = self.project_of[max(uploads)]
        _, objects = uploads[max(uploads)]
        next_file = {f"{entry.partition('*')[0]}*7": kind for entry, kind in objects.items()}
        record_id = self.upload(
            "kit.3mf", next_file, f"next-{len(self.trail)}", into_model(self.model_id)
        )
        record = self.importer.record(record_id)
        changed = record.project_id or UUID(record.question["project_id"])
        assert changed == newest, " > ".join(self.trail)

    def _check_revisions(self, before: Snapshot, after: Snapshot, story: str) -> None:
        """Revision IDs rise with time. No object and no plate goes back to an earlier one."""
        for snapshot in (before, after):
            for project_and_key, placed in snapshot.objects.items():
                if placed.link:
                    part_id, revision_id = placed.link
                    last_part_id, last_revision_id = self.last_link.get(
                        project_and_key, placed.link
                    )
                    assert part_id != last_part_id or revision_id >= last_revision_id, story
                    self.last_link[project_and_key] = placed.link

        for plate_id, plate in after.plates.items():
            earlier = before.plates.get(plate_id)

            if earlier is None:
                continue

            for part_id in {part_id for part_id, _ in plate.contents}:
                held = [revision for part, revision in earlier.contents if part == part_id]
                holds = [revision for part, revision in plate.contents if part == part_id]
                assert not held or max(holds) >= min(held), story


def is_other_part(placed: Placed | None, part_id: UUID) -> bool:
    return placed is not None and placed.link is not None and placed.link[0] != part_id


def shapes_named_after(
    step: Step, found: ParsedFile, names_of: dict[UUID, set[str]]
) -> set[str | None]:
    """Shapes that belong to another part the owner named too."""
    return {
        entry.fingerprint
        for entry in found.objects
        if any(entry.name in names_of[part_id] for part_id in step.parts_said)
    }


def _belongs_answers(record: Any, model_id: UUID) -> list[Answer]:
    def answer(**where: Any) -> Callable[[Session, Any], object]:
        return lambda session, record: decisions.choose_owner_of_file(
            session, OWNER, record.id, record.version, **where
        )

    if plates := record.question.get("plates"):
        return [
            (Step(record.id, f"plate {number}"), answer(plate_id=UUID(plate["plate_id"])))
            for number, plate in enumerate(plates)
        ]

    project_id = UUID(record.question["project_id"])

    return [
        (Step(record.id, "that project"), answer(project_id=project_id)),
        (Step(record.id, "that model"), answer(model_id=model_id)),
    ]


def _revision_answers(record: Any, part_ids: list[UUID]) -> list[Answer]:
    def answer(action: RevisionAction, **more: Any) -> Callable[[Session, Any], object]:
        return lambda session, record: decisions.decide_revision(
            session, OWNER, record.id, record.version, action, **more
        )

    asked_about = frozenset(UUID(part_id) for part_id in record.question["part_ids"])
    answers: list[Answer] = [
        (Step(record.id, "same", asked_about), answer(RevisionAction.SAME)),
        (
            Step(record.id, "new part", adds_part=True),
            answer(RevisionAction.NEW_PART, part_name=f"Added {record.id}"),
        ),
    ]

    for number in range(1, len(part_ids) + 1):
        for chosen in combinations(part_ids, number):
            indexes = [part_ids.index(part_id) for part_id in chosen]
            answers.append(
                (
                    Step(record.id, f"new revision of {indexes}", frozenset(chosen)),
                    answer(RevisionAction.NEW_REVISION, part_ids=list(chosen)),
                )
            )

    return answers


def _parts_answers(record: Any, can_be_one_part: bool) -> list[Answer]:
    def answer(choices: list[PartChoice], one_part: bool = False) -> Any:
        return lambda session, record: decisions.confirm_parts(
            session, OWNER, record.id, record.version, choices, one_part=one_part
        )

    def step(label: str, choices: list[PartChoice]) -> Step:
        return Step(
            record.id,
            label,
            objects_said={key: c.existing_part_id for c in choices for key in c.object_keys},
        )

    proposed = [
        PartChoice(
            part["name"],
            part["quantity"],
            None,
            tuple(part["object_keys"]),
            UUID(part["existing_part_id"]) if part["existing_part_id"] else None,
        )
        for part in record.question["parts"]
    ]
    all_apart = [
        PartChoice(f"{key} of {record.id}", 1, None, (key,))
        for choice in proposed
        for key in choice.object_keys
    ]
    new_keys = tuple(
        key
        for part in record.question["parts"]
        if part["existing_part_id"] is None
        for key in part["object_keys"]
    )
    one_set = [PartChoice(f"Set of {record.id}", 1, None, new_keys)]
    answers: list[Answer] = [
        (step("as proposed", proposed), answer(proposed)),
        (step("all apart", all_apart), answer(all_apart)),
        (step("only the last", proposed[-1:]), answer(proposed[-1:])),
        (step("one new part", one_set), answer(one_set)),
    ]

    if not new_keys:
        answers.pop()

    if can_be_one_part:
        answers.append((Step(record.id, "one part", is_one_part=True), answer([], one_part=True)))

    return answers


def _with_parts_in_use(plate: PlateNow, after: Snapshot) -> PlateNow:
    """A plate holds the revision in use of each part, whichever file brought it (D3, E9)."""
    contents = {
        (part_id, after.in_use.get(part_id, revision_id)): copies
        for (part_id, revision_id), copies in plate.contents.items()
    }

    return replace(plate, contents=contents)


def make_model(
    importer: Importer,
    factory: sessionmaker[Session],
    connection: Connection,
    objects: Objects,
    name: str,
) -> World:
    """The first file, with every object its own part."""
    record = importer.one("kit.3mf", name.encode(), described(objects, shape=name))
    world = World(importer, factory, connection, record.model_id, [f"{name}: model {objects}"])
    world.project_of[record.id] = record.project_id
    world.stored.add(record.id)

    if record.question is not None:
        choices = [
            PartChoice(key, copies, None, (key,))
            for key, copies in objects_on_plate(described(objects).plates[0]).items()
        ]

        with factory() as session, session.begin():
            decisions.confirm_parts(session, OWNER, record.id, record.version, choices)

    return world


def slice_of(objects: Objects) -> ParsedFile:
    """The plain G-code of a project: the same objects, without shapes."""
    return gcode({key: (name, None) for key, (name, _) in objects.items()})


def answer_all(world: World, record_ids: list[UUID], chooser: random.Random) -> None:
    """Answers whatever is open, in a random order, until nothing is."""
    for _ in range(3 * len(record_ids) + 1):
        answers = [answer for record_id in record_ids for answer in world.answers(record_id)]

        if not answers:
            return

        world.take(chooser.choice(answers))

    pytest.fail(" > ".join(world.trail))


def explore(
    world: World,
    first_id: UUID,
    further: Callable[[], UUID],
    check_next: Callable[[UUID, UUID], None],
    seed: str,
) -> None:
    """Every answer to the first file; at each point the further file as well."""
    with world.undone_afterwards():
        chooser = random.Random(seed + "".join(world.trail[2:]))  # noqa: S311
        further_id = further()
        answer_all(world, [first_id, further_id], chooser)
        check_next(first_id, further_id)

    for answer in world.answers(first_id):
        with world.undone_afterwards():
            world.take(answer)
            explore(world, first_id, further, check_next, seed)


@pytest.fixture
def one_connection(session_factory: sessionmaker[Session]) -> Iterator[Connection]:
    """Everything happens in one transaction, so a step can be undone to try another answer."""
    engine = session_factory.kw["bind"]

    with engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


@pytest.mark.parametrize("seed", SEEDS)
def test_no_sequence_of_answers_guesses_a_part_or_loses_a_copy(
    seed: int,
    one_connection: Connection,
    fake_reader: FakeReader,
    library_notes: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(os, "fsync", lambda _file: None)  # only for speed
    factory = sessionmaker(
        one_connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    importer = Importer(factory, fake_reader)
    chooser = random.Random(seed)  # noqa: S311

    name = f"kit-{seed}"
    model = file_of(chooser, None)
    first = file_of(chooser, model)
    # Going back to the first file is the likeliest way to undo a newer revision, and the same
    # project again to have two questions about one object.
    kind = chooser.choice(["the model again", "the file again", "its G-code", "another file"])
    # G-code tells objects apart by name only, so one with two shapes under a name is left out.
    has_own_names = len({name for name, _ in first.values()}) == len(first)
    is_slice = kind == "its G-code" and has_own_names
    second = {"the model again": model, "another file": file_of(chooser, model)}.get(kind, first)
    files = [first, second]
    world = make_model(importer, factory, one_connection, model, name)
    targets = [_target(world, chooser) for _ in files]
    file_names = [chooser.choice(["kit.3mf", "kit.3mf", "other.3mf"]) for _ in files]

    if is_slice:
        targets[1] = into_model(world.model_id)
        file_names[1] = "kit.gcode"

    # A file without a target is only asked about when it looks like a known project.
    shapes = [
        name if target.kind is ImportTargetKind.NEW_MODEL else f"{name}-{index}"
        for index, target in enumerate(targets)
    ]

    def upload(index: int) -> UUID:
        return world.upload(
            file_names[index],
            files[index],
            shapes[index],
            targets[index],
            is_slice=is_slice and index == 1,
        )

    def check_next(first_id: UUID, second_id: UUID) -> None:
        uploads = {first_id: (file_names[0], files[0]), second_id: (file_names[1], files[1])}
        world.check_next_version(uploads)

    first_id = upload(0)
    explore(world, first_id, lambda: upload(1), check_next, name)


def _target(world: World, chooser: random.Random) -> ImportTarget:
    kind = chooser.choice(
        [ImportTargetKind.MODEL] * 3 + [ImportTargetKind.REVISION, ImportTargetKind.NEW_MODEL]
    )

    if kind is ImportTargetKind.MODEL:
        return into_model(world.model_id)

    if kind is ImportTargetKind.NEW_MODEL:
        return ImportTarget(kind)

    with world.session_factory() as session:
        part = chooser.choice(library.parts_of(session, world.model_id))
        assert part.best_revision is not None

        return ImportTarget(kind, revision_id=part.best_revision.revision_id)
