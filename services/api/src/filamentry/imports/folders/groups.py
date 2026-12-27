"""What the files of the first look become: which belong together, and which need the owner.

Worked out from what was read and what the owner chose, each time it is asked. Nothing is stored
here. The rules are in ``docs/design/D3.md``, "Behaviour: watched folders".
"""

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import PurePosixPath

from filamentry.core.text import visible_text
from filamentry.imports.folders.facts import (
    AddPlan,
    FileFacts,
    FileKind,
    FileThatWaits,
    GroupChoice,
    GroupThatWaits,
    GroupToAdd,
    LookChoices,
    LookFacts,
    Step,
    StepKind,
)
from filamentry.imports.folders.names import (
    base_of,
    shown_name,
    stem_of,
    version_in,
    without_version,
)
from filamentry.imports.folders.schemas import FileInGroupRole as Role
from filamentry.imports.folders.schemas import GroupStanding, LeftOutReason
from filamentry.imports.gcode_names import plate_number_in

_SHAPES = (FileKind.SHAPE, FileKind.PROJECT)
_REVISIONS = (Role.REVISION, Role.REVISION_IN_USE)
_UNSURE_FROM = 5
_COUNTED = (GroupStanding.READY, GroupStanding.UNSURE)


@dataclass(frozen=True)
class LookFile:
    path: str
    facts: FileFacts
    role: Role
    roles: tuple[Role, ...]
    part_name: str | None = None
    revision_number: int | None = None
    is_chosen: bool = False  # the owner said what it is

    @property
    def is_new(self) -> bool:
        return self.facts.same_as is None and not self.facts.is_known

    @property
    def version(self) -> int:
        return self.revision_number or version_in(self.path) or 1


@dataclass(frozen=True)
class LookGroup:
    key: str
    name: str
    standing: GroupStanding
    reasons: tuple[str, ...]
    is_ticked: bool
    files: tuple[LookFile, ...]

    @property
    def is_counted(self) -> bool:
        """In the number on "Add 9 models"."""
        return self.is_ticked and self.standing in _COUNTED


def groups_of(facts: LookFacts, choices: LookChoices) -> list[LookGroup]:
    members = _members(facts, choices)
    groups = [
        _group(key, paths, facts, choices, choices.groups.get(key, GroupChoice()))
        for key, paths in members.items()
    ]

    return _mark_unsure(groups)


# --- Which files belong together ------------------------------------------------------------------


def _key_of(path: str, facts: LookFacts) -> str:
    file = facts.files[path]

    # The same file twice: the first one counts, and the other stands under its group.
    if file.same_as is not None and file.same_as in facts.files:
        return _key_of(file.same_as, facts)

    return f"{PurePosixPath(path).parent}/{stem_of(path, file.materials)}"


def _members(facts: LookFacts, choices: LookChoices) -> dict[str, list[str]]:
    by_stem: defaultdict[str, list[str]] = defaultdict(list)

    for path in sorted(facts.files):
        by_stem[_key_of(path, facts)].append(path)

    members: defaultdict[str, list[str]] = defaultdict(list)

    for key, paths in by_stem.items():
        for path in paths:
            choice = choices.files.get(path)
            is_apart = choice is not None and choice.role is Role.SEPARATE and len(paths) > 1
            own_key = f"{key}#{path}" if is_apart else key
            members[_joined_key(own_key, by_stem.keys(), choices)].append(path)

    return dict(members)


def _joined_key(key: str, known: Collection[str], choices: LookChoices) -> str:
    seen = {key}

    while (choice := choices.groups.get(key)) and choice.join_with in known:
        # Two that were joined with each other stay where the circle starts.
        if choice.join_with is None or choice.join_with in seen:
            return min(seen)

        key = choice.join_with
        seen.add(key)

    return key


# --- What each file is ----------------------------------------------------------------------------


def _group(
    key: str, paths: Sequence[str], facts: LookFacts, choices: LookChoices, choice: GroupChoice
) -> LookGroup:
    suggested = _suggested_roles({path: facts.files[path] for path in paths})
    files = []

    for path in paths:
        file = facts.files[path]
        chosen = choices.files.get(path)
        role = chosen.role if chosen else suggested[path]
        is_revision = role in _REVISIONS
        number = chosen.revision_number if chosen else None
        files.append(
            LookFile(
                path=path,
                facts=file,
                role=role,
                roles=_fitting_roles(file),
                part_name=chosen.part_name if chosen else None,
                revision_number=(number or version_in(path) or 1) if is_revision else None,
                is_chosen=chosen is not None,
            )
        )

    standing, reasons = _standing(files)
    name = choice.name or _name(key, files)
    is_ticked = choice.is_ticked is not False and standing in _COUNTED

    return LookGroup(key, name, standing, tuple(reasons), is_ticked, tuple(files))


def _name(key: str, files: Sequence[LookFile]) -> str:
    """The title in the file, else the stem."""
    for file in sorted(files, key=lambda one: one.role is not Role.REVISION_IN_USE):
        if file.facts.kind in _SHAPES and (title := visible_text(file.facts.title)):
            return title[:120]

    if "#" in key and len(files) == 1:
        return shown_name(" ".join(base_of(files[0].path).replace("_", " ").split("-")))

    return shown_name(key.rpartition("/")[2])


def _fitting_roles(file: FileFacts) -> tuple[Role, ...]:
    if file.same_as is not None or file.is_known:
        return (Role.LEAVE_OUT,)

    if file.kind is FileKind.SIDE:
        return (Role.GOES_ALONG, Role.LEAVE_OUT)

    if file.kind is FileKind.SLICED:
        return (Role.FIGURES, Role.GOES_ALONG, Role.SEPARATE, Role.LEAVE_OUT)

    if file.kind is FileKind.NOT_READ:
        return (Role.PART, Role.GOES_ALONG, Role.SEPARATE, Role.LEAVE_OUT)

    versions = _REVISIONS if file.parts <= 1 else ()
    first = Role.PLATES if file.kind is FileKind.PROJECT else Role.PART

    return (first, *versions, Role.SEPARATE, Role.LEAVE_OUT)


def _suggested_roles(files: Mapping[str, FileFacts]) -> dict[str, Role]:
    roles = {}
    shapes = []

    for path, file in files.items():
        fitting = _fitting_roles(file)
        roles[path] = fitting[0]

        if file.kind in _SHAPES and fitting != (Role.LEAVE_OUT,):
            shapes.append(path)

    if _differ_only_in_version(shapes, files):
        in_use = max(shapes, key=lambda path: version_in(path) or 1)

        for path in shapes:
            roles[path] = Role.REVISION_IN_USE if path == in_use else Role.REVISION

    return roles


def _differ_only_in_version(shapes: Sequence[str], files: Mapping[str, FileFacts]) -> bool:
    """knob.stl and knob-v2.stl are one part with two revisions."""
    if len(shapes) < 2 or any(files[path].parts > 1 for path in shapes):
        return False

    names = {without_version(path) for path in shapes}
    versions = {version_in(path) or 1 for path in shapes}
    contents = {tuple(files[path].shapes) for path in shapes}

    return len(names) == 1 and len(versions) == len(contents) == len(shapes)


# --- What is clear --------------------------------------------------------------------------------


def _standing(files: Sequence[LookFile]) -> tuple[GroupStanding, list[str]]:
    new = [one for one in files if one.is_new]

    if not new:
        return GroupStanding.ALREADY_HERE, []

    kept = [one for one in new if one.role is not Role.LEAVE_OUT]

    if not kept:
        return GroupStanding.LEFT_OUT, []

    reasons = _reasons(kept)

    if len(new) < len(files) and any(one.facts.is_known for one in files):
        reasons.append("known_model")

    return (GroupStanding.NEEDS_YOU if reasons else GroupStanding.READY), reasons


def _reasons(kept: Sequence[LookFile]) -> list[str]:
    """Why it needs the owner. Empty: it is one part, with or without revisions."""
    # A file that became a model of its own is judged like any other.
    mains = [one for one in kept if _is_main(one)]
    figures = [one for one in kept if _brings_figures(one)]
    revisions = [one for one in mains if one.role in _REVISIONS]
    reasons = []

    if any(one.facts.kind is FileKind.NOT_READ and one.role is not Role.GOES_ALONG for one in kept):
        reasons.append("not_read")

    if any(one.facts.parts > 1 for one in mains):
        reasons.append("parts")

    if len(_apart(mains)) > 1:
        is_said = all(one.is_chosen for one in mains)
        reasons.append("parts" if is_said else "several_shapes")
    elif revisions and not _is_one_line(revisions):
        reasons.append("which_revision")

    if not mains and not figures and "not_read" not in reasons:
        reasons.append("no_model")

    if figures and not _figures_are_clear(mains, figures):
        reasons.append("which_figures")

    if any(one.facts.looks_known for one in mains):
        reasons.append("known_model")

    return list(dict.fromkeys(reasons))


def _is_main(file: LookFile) -> bool:
    return file.facts.kind in _SHAPES and file.role not in (Role.LEAVE_OUT, Role.GOES_ALONG)


def _brings_figures(file: LookFile) -> bool:
    return file.facts.kind is FileKind.SLICED and file.role in (Role.FIGURES, Role.SEPARATE)


def _apart(mains: Sequence[LookFile]) -> list[LookFile]:
    """Files that are a part each. All revisions together are one, and so is a shape that the
    project has."""
    projects = [one for one in mains if one.role is Role.PLATES]
    in_projects = {shape for one in projects for shape in one.facts.shapes}
    revisions = [one for one in mains if one.role in _REVISIONS][:1]
    others = [
        one
        for one in mains
        if one.role not in _REVISIONS and one not in projects and not _is_in(one, in_projects)
    ]

    return [*projects, *revisions, *others]


def _is_in(file: LookFile, shapes: Collection[str]) -> bool:
    return bool(file.facts.shapes) and set(file.facts.shapes) <= set(shapes)


def _is_one_line(revisions: Sequence[LookFile]) -> bool:
    in_use = sum(one.role is Role.REVISION_IN_USE for one in revisions)
    numbers = Counter(one.version for one in revisions)

    return in_use == 1 and max(numbers.values()) == 1


def _figures_are_clear(mains: Sequence[LookFile], figures: Sequence[LookFile]) -> bool:
    plates = max([one.facts.plates for one in mains], default=1)

    if len(figures) > 1:
        numbers = [plate_number_in(PurePosixPath(one.path).name) for one in figures]

        if plates < 2 or None in numbers or len(set(numbers)) < len(numbers):
            return False

    in_use = _in_use(mains)

    # After "What are these files?" the owner said which one he uses.
    return in_use is None or all(
        one.is_chosen or (version_in(one.path) or 1) == in_use.version for one in figures
    )


def _in_use(mains: Sequence[LookFile]) -> LookFile | None:
    chosen = [one for one in mains if one.role is Role.REVISION_IN_USE]

    return next(iter([*chosen, *mains]), None)


def _mark_unsure(groups: Sequence[LookGroup]) -> list[LookGroup]:
    """Five or more files in one folder without a shared name: each a model, unless the owner
    says something else."""
    alone: defaultdict[PurePosixPath, list[str]] = defaultdict(list)

    for group in groups:
        is_single = len(group.files) == 1 and not group.files[0].is_chosen

        if group.standing is GroupStanding.READY and is_single:
            alone[PurePosixPath(group.files[0].path).parent].append(group.key)

    unsure = {key for keys in alone.values() if len(keys) >= _UNSURE_FROM for key in keys}

    return [
        replace(one, standing=GroupStanding.UNSURE) if one.key in unsure else one for one in groups
    ]


# --- What "Add" does ------------------------------------------------------------------------------


def plan_of(
    groups: Sequence[LookGroup], choices: LookChoices, keys_to_add: Collection[str]
) -> AddPlan:
    """``keys_to_add`` empty: "Not now". Everything waits in "All imports" then."""
    plan = AddPlan()

    for group in groups:
        choice = choices.groups.get(group.key, GroupChoice())
        new = [one for one in group.files if one.is_new]
        plan.copies += [one.path for one in group.files if one.facts.same_as is not None]
        dropped = [one.path for one in new if one.role is Role.LEAVE_OUT]
        kept = [one for one in new if one.role is not Role.LEAVE_OUT]
        reason = LeftOutReason.LEFT_OUT

        if group.standing in _COUNTED and group.key not in keys_to_add:
            is_unticked = choice.is_ticked is False or bool(keys_to_add)

            if is_unticked:
                dropped, kept = [one.path for one in new], []
                reason = LeftOutReason.UNTICKED

        plan.left_out |= dict.fromkeys(dropped, reason.value)

        if not kept:
            continue

        if group.standing in _COUNTED and group.key in keys_to_add:
            plan.to_add.append(GroupToAdd(name=group.name, steps=_steps(kept)))
        else:
            plan.waiting.append(
                GroupThatWaits(
                    group_name=group.name, name=choice.name, files=_files_that_wait(kept)
                )
            )

    return plan


def _files_that_wait(kept: Sequence[LookFile]) -> list[FileThatWaits]:
    mains = [one for one in kept if _is_main(one)]
    # With several shapes nobody can say yet which import the others go with.
    main = mains[0] if len(mains) == 1 else None

    return [
        FileThatWaits(
            path=one.path,
            role=one.role,
            part_name=one.part_name,
            revision_number=one.revision_number,
            is_chosen=one.is_chosen,
            goes_with=main.path if main is not None and _surely_goes_along(one) else None,
        )
        for one in sorted(kept, key=lambda one: one is not main)
    ]


def _surely_goes_along(file: LookFile) -> bool:
    """A sliced file only when the owner said so. Else its page works out where it belongs."""
    if file.facts.kind is FileKind.SIDE:
        return True

    is_said = file.is_chosen and file.role in (Role.FIGURES, Role.GOES_ALONG)

    return file.facts.kind is FileKind.SLICED and is_said


def _steps(kept: Sequence[LookFile]) -> list[Step]:
    mains = sorted(
        (one for one in kept if _is_main(one)),
        key=lambda one: (one.role is not Role.PLATES, one.version, one.path),
    )
    figures = [one.path for one in kept if _brings_figures(one)]
    side = [one.path for one in kept if one.facts.kind is FileKind.SIDE]
    # Kept with the model only, though the app could read more in them.
    along = [
        Step(path=one.path, kind=StepKind.ALONG)
        for one in kept
        if one.role is Role.GOES_ALONG and one.facts.kind is not FileKind.SIDE
    ]

    if not mains:
        [figure] = figures

        return [Step(path=figure, goes_with=side), *along]

    in_use = _in_use(mains)
    steps = []

    for number, main in enumerate(mains):
        if number == 0:
            kind = StepKind.NEW_MODEL
        else:
            kind = StepKind.REVISION if main.role in _REVISIONS else StepKind.SAME_SHAPE

        is_in_use = main is in_use
        goes_with = [*figures, *side] if is_in_use else []
        steps.append(Step(path=main.path, kind=kind, goes_with=goes_with, use_now=is_in_use))

    return [*steps, *along]
