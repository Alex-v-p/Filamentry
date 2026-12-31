"""Which models a file without a shape may be for (rule 4 of "Which page a file opens")."""

from collections.abc import Sequence
from typing import Any

import pytest

from filamentry.imports.parsing.types import FileContainer, ParsedFile
from tests.test_imports_drafts_rules import add_enclosure, gcode, one_part
from tests.test_imports_drafts_support import Incoming, fake_reader, incoming
from tests.test_imports_support import channel, described, export, plate

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres


def sliced(
    *plates: Sequence[str], grams: str = "55", names: Sequence[str | None] = ()
) -> ParsedFile:
    """A .gcode.3mf without shapes, with the objects of each plate."""
    return export(
        *(
            plate(
                str(number),
                names[number - 1] if names else f"Plate {number}",
                grams=grams,
                seconds=9999,
                has_slice=True,
                objects=objects,
            )
            for number, objects in enumerate(plates, start=1)
        ),
        container=FileContainer.SLICED_3MF,
    )


def _drawer_knob(incoming: Incoming) -> str:
    return incoming.new_model("drawer-knob.3mf", one_part("s-knob", "knob"))


def _named_plates(incoming: Incoming) -> str:
    parsed = described({"base": ("base", "s-base")}, {"lid": ("lid", "s-lid")}, shape="box")
    named = tuple(
        one.model_copy(update={"name": name})
        for one, name in zip(parsed.plates, ("Bottom half", "Top half"), strict=True)
    )
    parts = [{"name": name.title(), "object_keys": [name]} for name in ("base", "lid")]

    return incoming.new_model("box.3mf", parsed.model_copy(update={"plates": named}), parts=parts)


@pytest.mark.parametrize("objects", [["dragon"], []])
def test_plate_1_of_something_else_is_a_new_model(incoming: Incoming, objects: list[str]) -> None:
    _drawer_knob(incoming)
    page = incoming.one("dragon.gcode.3mf", sliced(objects))

    assert (page["next_question"], page["status"]) == (None, "ready")


@pytest.mark.parametrize("objects", [(["tower"], ["gate"]), ([], [])])
def test_two_plates_of_something_else_are_a_new_model(
    incoming: Incoming, objects: tuple[list[str], list[str]]
) -> None:
    _named_plates(incoming)
    page = incoming.one("castle.gcode.3mf", sliced(*objects, names=(None, None)))

    assert page["next_question"] is None


def test_a_plate_number_in_the_name_of_a_gcode_is_no_reason_either(incoming: Incoming) -> None:
    _drawer_knob(incoming)

    assert incoming.one("dragon plate 1.gcode", gcode(channel("55")))["next_question"] is None


def _suggested(page: dict[str, Any]) -> dict[str, Any]:
    question = page["next_question"]
    assert question is not None
    assert question["code"] == "which_plate"
    found: dict[str, Any] = question["suggested"]

    return found


def test_the_object_on_a_plate_says_which_model_it_is(incoming: Incoming) -> None:
    model_id = _drawer_knob(incoming)
    incoming.new_model("comb.3mf", one_part("s-comb", "comb"))
    page = incoming.one("export.gcode.3mf", sliced(["knob"]))

    assert [one["model_id"] for one in page["next_question"]["choices"]] == [model_id]
    assert _suggested(page)["plate_id"] == incoming.plates(model_id)["1"]["plate_id"]


@pytest.mark.parametrize(
    ("file_name", "objects", "names"),
    [
        ("export.gcode.3mf", (["base"], ["lid"]), (None, None)),
        ("export.gcode.3mf", ([], []), ("Bottom half", "Top half")),
        ("box.gcode.3mf", ([], []), (None, None)),
    ],
    ids=["objects", "plate names", "file name"],
)
def test_one_reason_besides_the_numbers_is_enough_for_a_project(
    incoming: Incoming,
    file_name: str,
    objects: tuple[list[str], list[str]],
    names: tuple[str | None, str | None],
) -> None:
    model_id = _named_plates(incoming)
    _drawer_knob(incoming)
    suggested = _suggested(incoming.one(file_name, sliced(*objects, names=names)))

    assert (suggested["kind"], suggested["model_id"]) == ("project", model_id)


def test_the_same_figures_are_a_reason(incoming: Incoming) -> None:
    parsed = one_part("s-knob", "knob")
    figures = {"channels": (channel("55"),), "duration_s": 9990}
    [only] = parsed.plates
    model_id = incoming.new_model(
        "drawer-knob.3mf",
        parsed.model_copy(update={"plates": (only.model_copy(update=figures),)}),
    )

    assert _suggested(incoming.one("export.gcode.3mf", sliced([])))["model_id"] == model_id


def test_only_the_name_of_a_project_suggests_nothing(incoming: Incoming) -> None:
    """Its plates hold other objects, so the owner says whether it is this project."""
    model_id = add_enclosure(incoming)
    question = incoming.one("nas-enclosure.gcode.3mf", sliced(["leg"], ["arm"]))["next_question"]

    assert question["suggested"] is None
    assert [(one["model_id"], one["kind"]) for one in question["choices"]] == [
        (model_id, "project")
    ]
