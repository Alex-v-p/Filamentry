"""What the groups of a first look become, from what was read alone."""

import pytest

from filamentry.imports.folders.facts import (
    FileChoice,
    FileFacts,
    FileKind,
    GroupChoice,
    LookChoices,
    LookFacts,
    StepKind,
)
from filamentry.imports.folders.groups import LookGroup, groups_of, plan_of
from filamentry.imports.folders.schemas import FileInGroupRole as Role
from filamentry.imports.folders.schemas import GroupStanding


def stl(shape: str, **details: object) -> FileFacts:
    return FileFacts.model_validate(
        {"size_bytes": 1, "kind": FileKind.SHAPE, "parts": 1, "shapes": [shape], **details}
    )


def project(*shapes: str, plates: int = 1, title: str | None = None) -> FileFacts:
    return FileFacts(
        size_bytes=1,
        kind=FileKind.PROJECT,
        parts=len(shapes),
        plates=plates,
        shapes=list(shapes),
        title=title,
    )


SLICED = FileFacts(size_bytes=1, kind=FileKind.SLICED, plates=1)
PHOTO = FileFacts(size_bytes=1, kind=FileKind.SIDE)
NOT_READ = FileFacts(size_bytes=1, kind=FileKind.NOT_READ)


def look(files: dict[str, FileFacts], choices: LookChoices | None = None) -> list[LookGroup]:
    return groups_of(LookFacts(files=files), choices or LookChoices())


def only(files: dict[str, FileFacts], choices: LookChoices | None = None) -> LookGroup:
    [group] = look(files, choices)

    return group


def roles(group: LookGroup) -> dict[str, Role]:
    return {one.path: one.role for one in group.files}


def test_a_shape_with_its_sliced_file_and_photo_is_one_clear_model() -> None:
    group = only({"a/knob.stl": stl("k"), "a/knob.gcode": SLICED, "a/knob.jpg": PHOTO})

    assert (group.name, group.standing, group.is_ticked) == ("Knob", GroupStanding.READY, True)
    assert roles(group) == {
        "a/knob.stl": Role.PART,
        "a/knob.gcode": Role.FIGURES,
        "a/knob.jpg": Role.GOES_ALONG,
    }


def test_versions_are_revisions_with_the_highest_in_use() -> None:
    group = only({"knob-v10.stl": stl("3"), "knob-v2.stl": stl("2"), "knob.stl": stl("1")})
    [to_add] = plan_of([group], LookChoices(), [group.key]).to_add

    assert group.standing is GroupStanding.READY
    assert roles(group)["knob-v10.stl"] is Role.REVISION_IN_USE
    assert [(step.path, step.kind, step.use_now) for step in to_add.steps] == [
        ("knob.stl", StepKind.NEW_MODEL, False),
        ("knob-v2.stl", StepKind.REVISION, False),
        ("knob-v10.stl", StepKind.REVISION, True),
    ]


def test_the_title_of_the_project_is_its_name_and_a_shape_in_it_is_no_second_part() -> None:
    group = only({"rail.3mf": project("r", title="Drive rail"), "rail.stl": stl("r")})
    [to_add] = plan_of([group], LookChoices(), [group.key]).to_add

    assert (group.name, group.standing) == ("Drive rail", GroupStanding.READY)
    assert [step.kind for step in to_add.steps] == [StepKind.NEW_MODEL, StepKind.SAME_SHAPE]


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        ({"hook-left.stl": stl("l"), "hook-right.stl": stl("r")}, "several_shapes"),
        ({"clip.stl": stl("1"), "clip-2.stl": stl("2")}, "several_shapes"),
        ({"box.3mf": project("lid", "base")}, "parts"),
        ({"odd.stl": NOT_READ}, "not_read"),
        ({"knob.stl": stl("k"), "knob.gcode": SLICED, "knob (1).gcode": SLICED}, "which_figures"),
        ({"knob-v2.stl": stl("k"), "knob.gcode": SLICED}, "which_figures"),
        ({"knob.jpg": PHOTO}, "no_model"),
        ({"knob.stl": stl("k", looks_known=True)}, "known_model"),
    ],
)
def test_what_is_not_clear_needs_the_owner(files: dict[str, FileFacts], reason: str) -> None:
    group = only(files)

    assert (group.standing, group.reasons) == (GroupStanding.NEEDS_YOU, (reason,))
    assert not group.is_counted
    assert plan_of([group], LookChoices(), []).to_add == []


def test_one_sliced_file_per_plate_is_clear() -> None:
    files = {f"rail plate {number}.gcode": SLICED for number in (1, 2)}

    assert only({"rail.3mf": project("r", plates=2), **files}).standing is GroupStanding.READY


def test_five_files_without_a_shared_name_are_unsure_and_counted() -> None:
    names = ("one", "two", "three", "four", "five")
    groups = look({f"loose/{name}.stl": stl(name) for name in names})

    assert {one.standing for one in groups} == {GroupStanding.UNSURE}
    assert sum(one.is_counted for one in groups) == 5
    assert {one.standing for one in look({"a.stl": stl("a"), "b.stl": stl("b")})} == {
        GroupStanding.READY
    }


def test_the_same_file_twice_stands_under_the_first_one() -> None:
    group = only({"knob.stl": stl("k"), "old/other.stl": stl("k", same_as="knob.stl")})
    plan = plan_of([group], LookChoices(), [group.key])

    assert group.standing is GroupStanding.READY
    assert plan.copies == ["old/other.stl"]
    assert [step.path for step in plan.to_add[0].steps] == ["knob.stl"]


def test_known_files_ask_nothing() -> None:
    assert only({"knob.stl": stl("k", is_known=True)}).standing is GroupStanding.ALREADY_HERE


def test_the_answers_make_a_group_clear() -> None:
    files = {"clip.stl": stl("1"), "clip-2.stl": stl("2")}
    in_order = LookChoices(
        files={
            "clip.stl": FileChoice(role=Role.REVISION, revision_number=1),
            "clip-2.stl": FileChoice(role=Role.REVISION_IN_USE, revision_number=2),
        }
    )
    apart = LookChoices(files={path: FileChoice(role=Role.SEPARATE) for path in files})
    dropped = LookChoices(files={path: FileChoice(role=Role.LEAVE_OUT) for path in files})
    parts = LookChoices(files={path: FileChoice(role=Role.PART) for path in files})

    assert only(files, in_order).standing is GroupStanding.READY
    assert [one.standing for one in look(files, apart)] == [GroupStanding.READY] * 2
    assert only(files, dropped).standing is GroupStanding.LEFT_OUT
    assert only(files, parts).reasons == ("parts",)


def test_a_joined_group_takes_the_other_name() -> None:
    choices = LookChoices(groups={"./lid": GroupChoice(join_with="./box")})
    group = only({"box.stl": stl("b"), "lid.stl": stl("l")}, choices)

    assert group.name == "Box"
    assert group.standing is GroupStanding.NEEDS_YOU


def test_two_groups_that_are_joined_with_each_other_are_one() -> None:
    choices = LookChoices(
        groups={
            "./lid": GroupChoice(join_with="./box"),
            "./box": GroupChoice(join_with="./lid"),
        }
    )

    assert len(only({"box.stl": stl("b"), "lid.stl": stl("l")}, choices).files) == 2


def test_not_now_keeps_everything_waiting_but_what_was_unticked() -> None:
    choices = LookChoices(groups={"./lid": GroupChoice(is_ticked=False)})
    groups = look({"box.stl": stl("b"), "lid.stl": stl("l")}, choices)
    not_now = plan_of(groups, choices, [])
    add = plan_of(groups, choices, ["./box"])

    assert [one.paths for one in not_now.waiting] == [["box.stl"]]
    assert not_now.left_out == add.left_out == {"lid.stl": "unticked"}
    assert (not_now.to_add, add.waiting) == ([], [])
