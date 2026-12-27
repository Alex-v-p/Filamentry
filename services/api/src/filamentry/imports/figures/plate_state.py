"""What the events of a plate add up to, and the plate as it is now."""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property

from filamentry.imports.figures.by_date import ChangeHere, PlateHistory, ShapeSource, Version
from filamentry.imports.figures.compare_objects import same_shape
from filamentry.imports.figures.contents import (
    Parts,
    merged_as_one,
    parted_as,
    with_copies,
)
from filamentry.imports.figures.facts import (
    FULL_SIZE,
    FigureSet,
    Filament,
    Origin,
    PlateFacts,
    PlateObject,
    with_filaments,
)
from filamentry.imports.figures.findings import Difference
from filamentry.imports.figures.place import ChoiceReason, Place
from filamentry.imports.figures.state import PlateNow, State, Verdict, shape_keys, state_of
from filamentry.imports.figures.which_project import ProjectFile, ProjectReason

# Which revisions are on the plate, each with its shape. A project belongs to one of these.
type Combination = frozenset[tuple[str, str]]


@dataclass(frozen=True)
class RevisionShape:
    """One shape that a revision has, or had, and the files that hold it."""

    shapes: tuple[PlateObject, ...]
    files: frozenset[str]
    source: ShapeSource
    # Of the files that are left when that one gets another unit, and so another size (E23).
    source_without: ShapeSource | None = None

    @property
    def key(self) -> str:
        return "|".join(sorted(one.shape or one.unread_in or "" for one in self.shapes))

    def holds(self, entry: PlateObject, accepted: frozenset[str]) -> bool:
        return any(same_shape(replace(one, accepted=accepted), entry) for one in self.shapes)

    def is_another(self, entry: PlateObject, accepted: frozenset[str]) -> bool:
        """Only said of shapes that were read; nobody knows it of the others."""
        was_read = entry.shape is not None and all(one.shape is not None for one in self.shapes)

        return was_read and not self.holds(entry, accepted)


@dataclass(frozen=True)
class RevisionShapes:
    part: str
    # The last one counts. An earlier one comes back when its file and all like it are gone.
    known: tuple[RevisionShape, ...] = ()
    accepted: frozenset[str] = frozenset()
    # Those of the sizes that it had in another unit, by the key of its shape then.
    accepted_before: Mapping[str, frozenset[str]] = field(default_factory=dict)
    # The key of every ``ShapeGiven`` that was applied, also of files that are gone.
    given: frozenset[str] = frozenset()
    # The file that gave the shape is gone, and there is no other.
    is_file_gone: bool = False

    @property
    def files(self) -> frozenset[str]:
        """The files that hold its shape, or one that it had, and are still with it."""
        return frozenset(file for one in self.known for file in one.files)

    @property
    def current(self) -> RevisionShape | None:
        return self.known[-1] if self.known else None

    @property
    def is_size_unknown(self) -> bool:
        return self.current is not None and any(one.is_size_unknown for one in self.current.shapes)

    def in_another_unit(self, file: str, shapes: tuple[PlateObject, ...]) -> RevisionShapes:
        """The file that gave the shape is read in another unit (E23). It takes only itself along:
        files with a unit of their own keep the size that they had."""
        current = self.current

        if current is None or current.source.file != file or file not in current.files:
            return self

        new = RevisionShape(shapes, frozenset({file}), current.source)

        if new.key == current.key:
            return replace(self, known=(*self.known[:-1], replace(current, shapes=shapes)))

        files_left = current.files - {file}
        others = list(self.known[:-1])

        if files_left:
            source = current.source_without or current.source
            others.append(replace(current, files=files_left, source=source, source_without=None))

        there = next((one for one in others if one.key == new.key), None)

        if there is not None:
            # A size that it had before, or that a file with a unit has.
            others.remove(there)
            is_own = there.source.file == file
            without = there.source_without if is_own else there.source
            new = replace(new, files=there.files | {file}, source_without=without)

        # An accepted shape is a shape of the size that the revision had.
        return replace(
            self,
            known=(*others, new),
            accepted=self.accepted_before.get(new.key, frozenset()),
            accepted_before={**self.accepted_before, current.key: self.accepted},
        )


@dataclass(frozen=True)
class ProjectHere:
    combination: Combination
    file: ProjectFile
    reason: ProjectReason


@dataclass(frozen=True)
class ProjectQuestion:
    """ "Which one is your project now?", open until it is answered or decided."""

    combination: Combination
    new: ProjectFile
    is_whole_project: bool = False
    is_same_project_again: bool = False


@dataclass(frozen=True)
class Changes:
    """What the owner changed on the plate here. It lies on top of the project."""

    filaments: tuple[Filament, ...] | None = None
    settings: Mapping[str, str] = field(default_factory=dict)
    copies: Mapping[str, int] = field(default_factory=dict)  # per part

    @property
    def is_empty(self) -> bool:
        return self.filaments is None and not self.settings and not self.copies


@dataclass(frozen=True)
class BeforeUnit:
    """The plate for figures that aren't about the unit of an STL, once that changed (E23).

    Typed figures, a last print and figures without a shape keep their state, also when the project
    of the plate changes by it. So they are compared with the revisions in the size, and with the
    project, from before. That ends as soon as something else changes the shape or the project.
    """

    # Per revision its shape before, and the key of the one that it has now.
    shapes: Mapping[str, RevisionShape]
    keys_now: Mapping[str, str]
    project: ProjectHere | None = None
    # The file that is the project now, by the change of the unit.
    project_file_now: str | None = None
    # Files that became a project, or lost, by the change of the unit.
    versions_since: frozenset[str] = frozenset()

    def with_change(self, change: Callable[[PlateFacts], PlateFacts]) -> BeforeUnit:
        if self.project is None:
            return self

        file = replace(self.project.file, facts=change(self.project.file.facts))

        return replace(self, project=replace(self.project, file=file))


@dataclass(frozen=True)
class SetState:
    figures: FigureSet
    place: Place = Place.BESIDE
    chosen: int = 0
    # Files with the same figures; the first one is that of the set.
    more_files: tuple[str, ...] = ()
    before_unit: BeforeUnit | None = None


@dataclass(frozen=True)
class OpenChoice:
    """Which estimate counts, where the owner is asked. The default is in use already."""

    there: str
    new: str
    reason: ChoiceReason


@dataclass(frozen=True)
class PlateState:
    # What is on the plate, as its project or else the owner said last. ``contents`` is what that
    # comes down to now.
    told: tuple[PlateObject, ...] = ()
    # Which part each revision is, which one is in use, and the copies set here.
    parts: Parts = field(default_factory=Parts)
    revisions: Mapping[str, RevisionShapes] = field(default_factory=dict)
    projects: tuple[ProjectHere, ...] = ()  # one per combination
    questions: tuple[ProjectQuestion, ...] = ()
    # Files with another shape than their revision has, in the order in which they came. Another
    # unit can give the revision that size (E23).
    waiting: tuple[ProjectQuestion, ...] = ()
    versions: tuple[Version, ...] = ()
    # What was set here, without the copies: those are with the parts.
    filaments_here: tuple[Filament, ...] | None = None
    settings_here: Mapping[str, str] = field(default_factory=dict)
    change_log: tuple[ChangeHere, ...] = ()
    sets: Mapping[str, SetState] = field(default_factory=dict)
    choices: tuple[OpenChoice, ...] = ()
    # Files that lost because the owner undid that they became the project by themselves.
    rejected: frozenset[str] = frozenset()
    # What the last whole project replaced of the changes made here (B34.22).
    replaced: tuple[Difference, ...] = ()
    # The objects of its file, with their copies, when the owner named all of them.
    named_objects: Mapping[str, int] | None = None

    # --- The plate now ----------------------------------------------------------------------------

    @cached_property
    def contents(self) -> tuple[PlateObject, ...]:
        """The parts on the plate: which revision is in use, and how many copies."""
        return self._contents_of(self.parts)

    def contents_with(self, given_to: frozenset[str]) -> tuple[PlateObject, ...]:
        """The parts, with these revisions in place of the ones in use."""
        if not given_to:
            return self.contents

        given = {part: revision for revision, part in self.part_of.items() if revision in given_to}

        return self._contents_of(replace(self.parts, in_use={**self.parts.in_use, **given}))

    def without_changes(self) -> PlateState:
        """Whatever the owner set here goes."""
        parts = replace(self.parts, copies_set=())

        return replace(self, filaments_here=None, settings_here={}, parts=parts)

    def _contents_of(self, parts: Parts) -> tuple[PlateObject, ...]:
        contents = parts.contents(self.told)
        here = self.project_of(contents)

        # The project can't say what the owner made of an object that is no part.
        if here is not None and self._names_unknown_of(here):
            return contents

        # The project of these revisions says how many there are, with the changes made here on top.
        return (here and parts.contents(here.file.facts.objects or ())) or contents

    def _names_unknown_of(self, here: ProjectHere) -> bool:
        objects = here.file.facts.objects or ()
        copies: Counter[str] = Counter()

        for one in objects:
            copies[one.name or ""] += one.copies

        return self.names_all_of(copies) and any(one.revision is None for one in objects)

    def names_all_of(self, objects: Mapping[str, int]) -> bool:
        """Whether the owner said what is on the plate, with exactly these objects on it."""
        return self.named_objects is not None and dict(self.named_objects) == dict(objects)

    @property
    def part_of(self) -> Mapping[str, str]:
        return self.parts.part_of

    @cached_property
    def changes(self) -> Changes:
        return Changes(self.filaments_here, self.settings_here, self.parts.copies_here(self.told))

    def combination(self, contents: tuple[PlateObject, ...]) -> Combination:
        """What is linked to a part. Objects that nobody linked yet don't tell plates apart."""
        return frozenset(
            (one.revision, self._shape_key(one.revision)) for one in contents if one.revision
        )

    @property
    def combination_of_files(self) -> Combination:
        """That of the plate, with merged parts apart: a file for this plate still has both."""
        return self._combination_of_files(self.contents)

    def _combination_of_files(self, contents: tuple[PlateObject, ...]) -> Combination:
        merged = self.parts.merged_pieces(self.told)
        parts = {one.part for one in merged}
        others = tuple(one for one in contents if one.part not in parts)

        return self.combination((*others, *merged))

    def _shape_key(self, revision: str | None) -> str:
        shapes = self.revisions.get(revision or "")

        return shapes.current.key if shapes and shapes.current else ""

    def project_of(self, contents: tuple[PlateObject, ...]) -> ProjectHere | None:
        return self.project_at(self.combination(contents)) or self._project_of_merged(contents)

    def _project_of_merged(self, contents: tuple[PlateObject, ...]) -> ProjectHere | None:
        """Merging parts with the same shape changes nothing on a plate, so its project stays."""
        here = self.project_at(self._combination_of_files(contents))
        objects = self._with_parts_now(here.file.facts.objects) if here else ()

        return here if objects and merged_as_one(objects, contents) is not None else None

    def _with_parts_now(self, objects: Sequence[PlateObject] | None) -> tuple[PlateObject, ...]:
        """The file can still call them by a part that was merged into another one."""
        return tuple(
            replace(one, part=self.part_of.get(one.revision or "", one.part))
            for one in objects or ()
        )

    def project_at(self, combination: Combination) -> ProjectHere | None:
        return next((one for one in self.projects if one.combination == combination), None)

    @property
    def project(self) -> ProjectHere | None:
        return self.project_of(self.contents)

    def now(self, given_to: frozenset[str] = frozenset()) -> PlateNow:
        contents = self.contents_with(given_to)
        here = self.project_of(contents)
        of_project = here.file.facts if here else None

        base = replace(of_project or PlateFacts(), objects=self.objects_as_told(given_to))
        facts = self._with_changes(base, contents)
        materials = of_project.materials if of_project else frozenset[str]()

        return PlateNow(
            facts=facts,
            history=PlateHistory(
                versions=self.versions,
                changes=self.change_log,
                shape_sources={
                    revision: shapes.current.source
                    for revision, shapes in self.revisions.items()
                    if shapes.current
                },
                project=of_project,
            ),
            other_material=bool(materials) and facts.materials != materials,
        )

    def objects_as_told(
        self, given_to: frozenset[str] = frozenset()
    ) -> tuple[PlateObject, ...] | None:
        """The objects with the copies of their file, before those of the plate are put on them."""
        contents = self.contents_with(given_to)
        here = self.project_of(contents)

        if here is None or here.file.facts.objects is None:
            return self._objects_of_contents(contents) or None

        objects = here.file.facts.objects

        if here.combination != self.combination(contents):
            objects = merged_as_one(self._with_parts_now(objects), contents) or objects

        return tuple(
            replace(
                one,
                accepted=self._accepted(one.revision),
                is_size_unknown=self._is_size_unknown(one.revision),
            )
            for one in objects
        )

    def _objects_of_contents(self, contents: tuple[PlateObject, ...]) -> tuple[PlateObject, ...]:
        """Without a project only the shape is known, and not how many there are of each."""
        objects: list[PlateObject] = []

        for one in contents:
            shapes = self.revisions.get(one.revision or "")
            current = shapes.current if shapes else None

            if current is None:
                objects.append(one)
                continue

            accepted = self._accepted(one.revision)
            objects += [
                replace(shape, part=one.part, revision=one.revision, accepted=accepted)
                for shape in current.shapes
            ]

        return tuple(objects)

    def _is_size_unknown(self, revision: str | None) -> bool:
        shapes = self.revisions.get(revision or "")

        return shapes is not None and shapes.is_size_unknown

    def _accepted(self, revision: str | None) -> frozenset[str]:
        shapes = self.revisions.get(revision or "")

        if shapes is None or shapes.current is None:
            return frozenset()

        own = {one.shape for one in shapes.current.shapes if one.shape}

        return shapes.accepted | own

    def _with_changes(self, base: PlateFacts, contents: tuple[PlateObject, ...]) -> PlateFacts:
        """What the owner changed here lies on top of the project."""
        facts = base

        if base.objects is not None:
            facts = replace(facts, objects=with_copies(base.objects, contents))

        if self.filaments_here is not None:
            facts = with_filaments(facts, self.filaments_here)

        if self.settings_here:
            facts = replace(facts, settings={**facts.settings, **self.settings_here})

        is_as_before = replace(facts, content=base.content) == base

        return base if is_as_before else replace(facts, content=None)

    # --- The figures now --------------------------------------------------------------------------

    @property
    def revisions_in_use(self) -> frozenset[str]:
        return frozenset(one.revision for one in self.contents if one.revision)

    def waits_for_revision(self, figures: FigureSet) -> bool:
        """ "For revision 2": given to a revision that isn't in use."""
        return bool(figures.given_to) and not figures.given_to & self.revisions_in_use

    def is_undecided(self, figures: FigureSet) -> bool:
        contents = self.contents_with(figures.given_to)
        combinations = (self.combination(contents), self._combination_of_files(contents))

        return any(
            question.new.file == figures.file and question.combination in combinations
            for question in self.questions
        )

    def verdict(self, set_id: str) -> Verdict:
        entry = self.as_compared(self.sets[set_id])
        plate = self.plate_for(entry)
        now = plate.facts.objects or ()

        def as_now(facts: PlateFacts) -> PlateFacts:
            if not facts.objects or not self.parts.once_merged:
                return facts

            return replace(facts, objects=parted_as(facts.objects, now, self.parts.once_merged))

        figures = replace(
            entry.figures,
            made_for=as_now(entry.figures.made_for),
            confirmations=tuple(
                replace(one, plate=as_now(one.plate)) for one in entry.figures.confirmations
            ),
        )

        return state_of(figures, plate, is_undecided=self.is_undecided(entry.figures))

    def plate_for(self, entry: SetState) -> PlateNow:
        """Figures that wait for a revision are compared with the plate that has it. Once they
        were in use they are about this plate, and old when another revision comes back."""
        return self.view_for(entry).now(self.compared_with(entry))

    def view_for(self, entry: SetState) -> PlateState:
        """The plate that these figures are compared with: this one, or as it was before a unit
        changed that they aren't about (E23)."""
        before = entry.before_unit

        if before is None or not self._is_by_unit(entry, before):
            return self

        revisions = {
            revision: replace(
                self.revisions[revision], known=(*self.revisions[revision].known[:-1], shape)
            )
            for revision, shape in before.shapes.items()
        }
        view = replace(
            self,
            revisions={**self.revisions, **revisions},
            versions=tuple(one for one in self.versions if one.file not in before.versions_since),
        )
        combination = view.combination(view.contents_with(self.compared_with(entry)))
        projects = tuple(one for one in view.projects if one.combination != combination)

        if before.project is not None:
            # As it is now: it can have been read again, or be gone.
            here = next(
                (one for one in self.projects if one.file.file == before.project.file.file),
                before.project,
            )
            projects = (*projects, replace(here, combination=combination))

        return replace(view, projects=projects)

    def _is_by_unit(self, entry: SetState, before: BeforeUnit) -> bool:
        """Whether nothing but the unit changed the shape or the project since."""
        here = self.project_of(self.contents_with(self.compared_with(entry)))

        return self._has_shapes_of(before) and before.project_file_now == (
            here.file.file if here else None
        )

    def is_compared_as_before_unit(self, entry: SetState) -> bool:
        return entry.before_unit is not None and self._is_by_unit(entry, entry.before_unit)

    def _has_shapes_of(self, before: BeforeUnit) -> bool:
        return all(self._shape_key(one) == key for one, key in before.keys_now.items())

    def as_compared(self, entry: SetState) -> SetState:
        """Figures from before a unit changed say the shape as it was. Once they are compared with
        the plate as it is now, they are about that same shape in its new size."""
        before = entry.before_unit

        if before is None or self._is_by_unit(entry, before) or not self._has_shapes_of(before):
            return entry

        figures = entry.figures

        for revision, shape in before.shapes.items():
            current = self.revisions[revision].current
            figures = in_another_size(figures, shape.shapes, current.shapes if current else ())

        return replace(entry, figures=figures, before_unit=None)

    def compared_with(self, entry: SetState) -> frozenset[str]:
        """The revisions that take the place of the ones in use, for figures that wait for them."""
        waits = entry.place is Place.BESIDE and self.waits_for_revision(entry.figures)

        return entry.figures.given_to if waits else frozenset()

    def asks_shape(self, set_id: str) -> bool:
        """ "Is this the shape you sliced?" (E12): the shape came after the figures.

        Typed figures and a last print only ask it about an STL. Of a 3MF they didn't know the
        settings either, so those couldn't be compared.
        """
        entry = self.as_compared(self.sets[set_id])
        figures = entry.figures

        if not figures.joined_without_shape or figures.origin is Origin.PROJECT_3MF:
            return False

        if figures.holds_shape and self.project is not None:
            return False

        now = self.plate_for(entry).facts
        has_shape = any(one.shape or one.unread_in for one in now.objects or ())

        return has_shape and not any(key in figures.shape_answers for key in shape_keys(now))

    @property
    def verdicts(self) -> dict[str, Verdict]:
        return {set_id: self.verdict(set_id) for set_id in self.sets}

    def in_use(self, filaments: tuple[Filament, ...] | None = None) -> SetState | None:
        """The set in use for the plate's own filament, or for another one."""
        return next(
            (
                one
                for one in self.sets.values()
                if one.place is Place.IN_USE and self.filament_key(one.figures) == key_of(filaments)
            ),
            None,
        )

    @property
    def state_in_use(self) -> State | None:
        """Of the estimate of the plate. None: it has none."""
        entry = self.in_use()

        return None if entry is None else self.verdict(entry.figures.id).state

    def filament_key(self, figures: FigureSet) -> tuple[tuple[str, str], ...] | None:
        """None: the plate's own, also for figures of the filament that it has by now."""
        chosen = key_of(figures.for_filaments)

        return None if chosen is not None and chosen == self._own_filaments() else chosen

    def is_own_filament(self, filaments: tuple[Filament, ...] | None) -> bool:
        """Also when the owner chose the filament that the plate has anyway."""
        return filaments is None or key_of(filaments) == self._own_filaments()

    def _own_filaments(self) -> tuple[tuple[str, str], ...]:
        used = [one for one in self.now().facts.filaments or () if one.is_used]

        return key_of(tuple(Filament(one.material, one.colour) for one in used)) or ()


def in_another_size(
    figures: FigureSet, old: Sequence[PlateObject], new: Sequence[PlateObject]
) -> FigureSet:
    """Figures that aren't about the unit, with the shapes of a revision in their new size."""
    renamed = {
        one.shape: other
        for one, other in zip(old, new, strict=False)
        if one.shape is not None and other.shape is not None
    }

    def in_new_size(one: PlateObject) -> PlateObject:
        found = renamed.get(one.shape or "")

        if found is None:
            return one

        placed = found.placements[0].placed_shape if found.placements else None
        # A scaled one has a shape of its own as it lies there, which nobody read in this unit.
        placements = tuple(
            replace(there, placed_shape=placed if there.scale == FULL_SIZE else None)
            for there in one.placements
        )

        return replace(one, shape=found.shape, placements=placements)

    def changed(facts: PlateFacts) -> PlateFacts:
        objects = facts.objects and tuple(in_new_size(one) for one in facts.objects)

        return replace(facts, objects=objects)

    answers = {
        (renamed[key].shape or key) if key in renamed else key: answer
        for key, answer in figures.shape_answers.items()
    }

    return replace(
        figures,
        made_for=changed(figures.made_for),
        confirmations=tuple(
            replace(one, plate=changed(one.plate)) for one in figures.confirmations
        ),
        shape_answers=answers,
    )


def key_of(filaments: tuple[Filament, ...] | None) -> tuple[tuple[str, str], ...] | None:
    return None if filaments is None else tuple(sorted(one.key for one in filaments))


def told(
    state: PlateState, objects: tuple[PlateObject, ...], *, is_other_file: bool = True
) -> PlateState:
    """A file or the owner says what is on the plate, with the revisions that are on it.

    ``is_other_file`` False: the numbers set here are about the same pieces as before.
    """
    named = {state.part_of.get(one.revision or "", one.part) for one in objects}
    revisions = {one.revision for one in objects}
    # Of merged parts it names several revisions, and the plate goes on with the one in use.
    in_use = {
        part: one
        for part, one in state.parts.in_use.items()
        if part not in named or one in revisions
    }
    copies_set = state.parts.copies_set

    if is_other_file:
        copies_set = state.parts.copies_set_for(state.told, objects)

    return replace(
        state, told=objects, parts=replace(state.parts, in_use=in_use, copies_set=copies_set)
    )
