"""Criterion 38 through the routes, for the other ways in which a file joins a plate.

``test_imports_drafts_routes.py`` has the first nine rows and says how the numbers work. These are
the ones where more happens around the file. Not here, because no route does it yet: rows 30 (a
part added later from its file), 31 (a file moved to another revision) and 35 (another shape for a
revision) belong to the pages of the model. Row 23, reviewing several, sends the same requests as
the page of one file. Rows 21 and 22 belong to the watched folders, row 28 to the printer.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import ParsedFile
from tests.test_imports_drafts_routes import SILENT, TWO_PARTS, a_gcode, a_project, a_sliced_3mf
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres

type _Verdict = dict[str, Any]
type _Road = Callable[[Incoming, str | None, str | None], _Verdict]

CURRENT, OLD = "current", "old"
NOT_CONFIRMED, COULDNT_COMPARE = "not_confirmed", "couldnt_compare"


@dataclass(frozen=True)
class Row:
    road: _Road
    # The state with other infill, with infill on one side only, and with infill on neither.
    other: str
    one_side: str
    neither: str


def _figures(incoming: Incoming, model_id: str, number: str = "1") -> list[dict[str, Any]]:
    """Every set of figures of the plate."""
    plate_id = incoming.plates(model_id)[number]["plate_id"]
    sets: list[dict[str, Any]] = incoming.client.get(f"{API}/plates/{plate_id}/figures").json()

    return sets


def _verdict(incoming: Incoming, model_id: str, grams: str, number: str = "1") -> _Verdict:
    """What the library says about the figures with this total."""
    sets = _figures(incoming, model_id, number)
    [found] = [one["verdict"] for one in sets if one["total_grams"] == grams]
    verdict: _Verdict = found

    return verdict


def _answered(incoming: Incoming, page: dict[str, Any], code: str) -> dict[str, Any]:
    """The page after its first question got the answer that was filled in."""
    question = page["next_question"]
    assert question is not None
    assert question["code"] == code

    return incoming.say(page, belongs_to=question["suggested"])


def _pair(
    incoming: Incoming,
    files: dict[str, ParsedFile | None],
    *,
    contents: dict[str, bytes] | None = None,
) -> dict[str, Any]:
    drop = uuid4()
    ids = [
        incoming.send(name, parsed, drop=drop, content=(contents or {}).get(name)).json()["id"]
        for name, parsed in files.items()
    ]
    incoming.read()
    page = incoming.get(ids[0])
    assert len(page["goes_with"]) == len(files) - 1

    return page


def _without_shapes(parsed: ParsedFile) -> ParsedFile:
    plates = tuple(one.model_copy(update={"objects": ()}) for one in parsed.plates)

    return parsed.model_copy(update={"geometry": None, "objects": (), "plates": plates})


# --- A new model ----------------------------------------------------------------------------------


def _own_figures(incoming: Incoming, here: str | None, there: str | None) -> _Verdict:
    """Sliced with other settings than the project has now. What the slice doesn't name isn't
    missing (criterion 21)."""
    parsed = a_project(here, grams="20")
    [only] = parsed.plates
    sliced_with = {"infill": there} if there not in (None, here) else {}
    plates = (only.model_copy(update={"sliced_settings": sliced_with}),)
    model_id = incoming.new_model("rail.3mf", parsed.model_copy(update={"plates": plates}))

    return _verdict(incoming, model_id, "20")


def _only_figures(parsed: Callable[[str | None], ParsedFile], suffix: str) -> _Road:
    def road(incoming: Incoming, here: str | None, there: str | None) -> _Verdict:
        """Nothing is compared, whatever the file says."""
        model_id = incoming.new_model(f"rail{suffix}", parsed(there))
        verdict = _verdict(incoming, model_id, "20")
        assert not verdict["differences"]
        assert not verdict["not_checked"]

        return verdict

    return road


def _saved_link(incoming: Incoming, here: str | None, there: str | None) -> _Verdict:
    incoming.client.post(
        "/api/v1/library/models",
        json={"name": "Rail", "source_url": "https://example.invalid/rail"},
        headers=incoming.key(),
    )
    page = _pair(incoming, {"rail.3mf": a_project(here), "rail.gcode.3mf": a_sliced_3mf(there)})
    model_id = incoming.added(_answered(incoming, page, "saved_link"))["model_id"]

    return _verdict(incoming, model_id, "20")


# --- Figures for a model that is there ------------------------------------------------------------


def _known_project_with_gcode(incoming: Incoming, here: str | None, there: str | None) -> _Verdict:
    model_id = incoming.new_model("rail.3mf", a_project(here, plates=2), parts=TWO_PARTS)
    page = _pair(
        incoming,
        {"rail.3mf": None, "rail.gcode": a_gcode(there)},
        contents={"rail.3mf": incoming.contents["rail.3mf"]},
    )
    page = _answered(incoming, page, "same_project")
    file = {"import_id": page["goes_with"][0]["id"], "role": "plate", "plate": "1"}
    incoming.added(incoming.say(page, files=[file]))

    return _verdict(incoming, model_id, "20")


def _another_project(incoming: Incoming, here: str | None, there: str | None) -> _Verdict:
    """The name says one model, the owner says another."""
    incoming.new_model("hood.3mf", a_project(here, shape="hood"))
    model_id = incoming.new_model("rail.3mf", a_project(here))
    page = incoming.one("hood.gcode", a_gcode(there))
    plate_id = incoming.plates(model_id)["1"]["plate_id"]
    belongs = {"kind": "plate", "model_id": model_id, "plate_id": plate_id}
    incoming.added(incoming.say(page, belongs_to=belongs))

    return _verdict(incoming, model_id, "20")


def _equal_plate(incoming: Incoming, here: str | None, there: str | None) -> _Verdict:
    """The bytes are known, and go to a second plate as well."""
    model_id = incoming.new_model("rail.3mf", a_project(here, plates=2), parts=TWO_PARTS)
    plates = incoming.plates(model_id)
    content = None

    for number in ("1", "2"):
        sent = incoming.send("rail.gcode", a_gcode(there), content=content).json()
        incoming.read()
        content = incoming.contents["rail.gcode"]
        plate_id = plates[number]["plate_id"]
        belongs = {"kind": "plate", "model_id": model_id, "plate_id": plate_id}
        incoming.added(incoming.say(incoming.get(sent["id"]), belongs_to=belongs))

    assert _verdict(incoming, model_id, "20", "1") == _verdict(incoming, model_id, "20", "2")

    return _verdict(incoming, model_id, "20", "2")


def _typed_elsewhere(incoming: Incoming, here: str | None, there: str | None) -> _Verdict:
    model_id = incoming.new_model("rail.3mf", a_project(here, plates=2), parts=TWO_PARTS)
    plate_id = incoming.plates(model_id)["1"]["plate_id"]
    typed = incoming.client.post(
        f"{API}/plates/{plate_id}/estimates",
        json={"channels": [{"channel": 1, "grams": "20"}], "duration_s": 3600},
        headers=incoming.key(),
    )
    assert typed.status_code == 201, typed.text

    return _after_the_project_came_again(incoming, model_id, there)


# --- The project or the shape comes later ---------------------------------------------------------


def _after_the_project_came_again(
    incoming: Incoming, model_id: str, infill: str | None
) -> _Verdict:
    page = incoming.one("rail-2.3mf", a_project(infill, plates=2))
    incoming.added(_answered(incoming, page, "same_project"))

    return _verdict(incoming, model_id, "20")


def _typed_on_the_page(incoming: Incoming, here: str | None, there: str | None) -> _Verdict:
    page = incoming.one("rail.3mf", a_project(here, plates=2))
    typed = {"plate": "1", "channels": [{"channel": 1, "grams": "20"}], "duration_s": 3600}
    page = incoming.say(page, parts=TWO_PARTS, estimates=[typed])
    assert page["review"]["plates"][0]["after"]["state"] == CURRENT
    model_id = incoming.added(page)["model_id"]

    return _after_the_project_came_again(incoming, model_id, there)


def _same_project_with_figures(incoming: Incoming, here: str | None, there: str | None) -> _Verdict:
    """The new figures are the project's own; the ones that were there are compared."""
    first = a_project(here, plates=2, grams="20")
    model_id = incoming.new_model("rail.3mf", first, parts=TWO_PARTS)
    page = incoming.one("rail-2.3mf", a_project(there, plates=2, grams="21"))
    incoming.added(_answered(incoming, page, "same_project"))
    assert _verdict(incoming, model_id, "21")["state"] == CURRENT

    return _verdict(incoming, model_id, "20")


def _changed_project_with_sliced_file(
    incoming: Incoming, here: str | None, there: str | None
) -> _Verdict:
    model_id = incoming.new_model("rail.3mf", a_project("99", plates=2), parts=TWO_PARTS)
    page = _pair(
        incoming,
        {"rail.3mf": a_project(here, plates=2), "rail.gcode.3mf": a_sliced_3mf(there, plates=2)},
    )
    incoming.added(_answered(incoming, page, "same_project"))

    return _verdict(incoming, model_id, "20")


def _shape_for_a_model_without(incoming: Incoming, here: str | None, there: str | None) -> _Verdict:
    model_id = incoming.new_model("rail.gcode", a_gcode(there))
    page = _answered(incoming, incoming.one("rail.3mf", a_project(here)), "shape_for_model")
    incoming.added(incoming.say(page, shape_sliced="yes"))

    return _verdict(incoming, model_id, "20")


def _shape_question_on_the_model_page(
    incoming: Incoming, here: str | None, there: str | None
) -> _Verdict:
    """ "I don't know" while adding the shape, and "Yes" later on the page of the model."""
    model_id = incoming.new_model("rail.gcode", a_gcode(there))
    page = _answered(incoming, incoming.one("rail.3mf", a_project(here)), "shape_for_model")
    incoming.added(incoming.say(page, shape_sliced="unknown"))
    # E12: another infill does that too, whatever the answer is.
    assert _verdict(incoming, model_id, "20")["state"] == OLD

    [known] = _figures(incoming, model_id)
    answered = incoming.client.post(
        f"{API}/figures/{known['summary']['estimate_id']}/shape-answer",
        json={"answer": "yes"},
        headers=incoming.key(),
    )
    assert answered.status_code == 200, answered.text

    return _verdict(incoming, model_id, "20")


def _project_after_a_ticked_gcode(
    incoming: Incoming, here: str | None, there: str | None
) -> _Verdict:
    shape = a_project(None).model_copy(update={"plates": ()})
    page = _pair(incoming, {"rail.stl": shape, "rail.gcode": a_gcode(there)})
    page = incoming.say(page, ticks=[page["review"]["plates"][0]["key"]])
    model_id = incoming.added(page)["model_id"]
    assert _verdict(incoming, model_id, "20")["state"] == CURRENT
    page = incoming.one("rail-2.3mf", a_project(here))
    incoming.added(_answered(incoming, page, "same_shape"))

    return _verdict(incoming, model_id, "20")


def _project_answered_later(incoming: Incoming, here: str | None, there: str | None) -> _Verdict:
    """Neither project says when it was saved."""
    first = a_project(here, plates=2, grams="20").model_copy(update={"saved_at": None})
    second = a_project(there, plates=2).model_copy(update={"saved_at": None})
    model_id = incoming.new_model("rail.3mf", first, parts=TWO_PARTS)
    page = _answered(incoming, incoming.one("rail-2.3mf", second), "same_project")
    incoming.added(incoming.say(page, which_project="later"))
    assert _verdict(incoming, model_id, "20")["state"] == CURRENT

    [question] = incoming.plates(model_id)["1"]["project_questions"]
    plate_id = incoming.plates(model_id)["1"]["plate_id"]
    answered = incoming.client.post(
        f"{API}/plates/{plate_id}/project-answer",
        json={"new_file_id": question["new_file_id"], "is_new_file": True},
        headers=incoming.key(),
    )
    assert answered.status_code == 200, answered.text

    return _verdict(incoming, model_id, "20")


# Row 34 has nothing to ask when neither file names its infill: then the settings are the same.
ROWS = {
    "1 own figures": Row(_own_figures, OLD, CURRENT, CURRENT),
    "4 known project with a gcode": Row(
        _known_project_with_gcode, OLD, NOT_CONFIRMED, NOT_CONFIRMED
    ),
    "6 only a gcode": Row(
        _only_figures(a_gcode, ".gcode"), NOT_CONFIRMED, NOT_CONFIRMED, NOT_CONFIRMED
    ),
    "8 for another project": Row(_another_project, OLD, NOT_CONFIRMED, NOT_CONFIRMED),
    "16 same project with figures": Row(_same_project_with_figures, OLD, COULDNT_COMPARE, CURRENT),
    "17 changed project with a sliced file": Row(
        _changed_project_with_sliced_file, OLD, COULDNT_COMPARE, CURRENT
    ),
    "18 a shape for a model without": Row(
        _shape_for_a_model_without, OLD, NOT_CONFIRMED, NOT_CONFIRMED
    ),
    "19 typed on the page": Row(_typed_on_the_page, OLD, COULDNT_COMPARE, CURRENT),
    "20 for a saved link": Row(_saved_link, OLD, COULDNT_COMPARE, CURRENT),
    "26 only a sliced 3mf without a shape": Row(
        _only_figures(lambda infill: _without_shapes(a_sliced_3mf(infill)), ".gcode.3mf"),
        NOT_CONFIRMED,
        NOT_CONFIRMED,
        NOT_CONFIRMED,
    ),
    "27 a 3mf where a gcode was": Row(
        _project_after_a_ticked_gcode, OLD, NOT_CONFIRMED, NOT_CONFIRMED
    ),
    "33 the shape question on the model page": Row(
        _shape_question_on_the_model_page, OLD, NOT_CONFIRMED, NOT_CONFIRMED
    ),
    "29 typed on another page": Row(_typed_elsewhere, OLD, COULDNT_COMPARE, CURRENT),
    "32 an equal plate": Row(_equal_plate, OLD, NOT_CONFIRMED, NOT_CONFIRMED),
}


@pytest.mark.parametrize("name", ROWS)
def test_the_three_cases_of_criterion_38(incoming: Incoming, name: str) -> None:
    row = ROWS[name]
    verdict = row.road(incoming, "15", "25")
    assert verdict["state"] == row.other

    if row.other == OLD:
        assert [one["row"] for one in verdict["differences"]] == ["infill"]


@pytest.mark.parametrize("name", ROWS)
def test_infill_on_one_side_only(incoming: Incoming, name: str) -> None:
    row = ROWS[name]
    verdict = row.road(incoming, "15", SILENT)
    assert verdict["state"] == row.one_side

    if row.one_side != CURRENT and row.other == OLD:
        assert "infill" in verdict["not_checked"]


@pytest.mark.parametrize("name", ROWS)
def test_infill_on_neither_side(incoming: Incoming, name: str) -> None:
    row = ROWS[name]
    verdict = row.road(incoming, SILENT, SILENT)
    assert verdict["state"] == row.neither
    assert not verdict["differences"]


@pytest.mark.parametrize(("there", "state"), [("25", OLD), (SILENT, COULDNT_COMPARE)])
def test_34_the_project_question_answered_later(
    incoming: Incoming, there: str | None, state: str
) -> None:
    assert _project_answered_later(incoming, "15", there)["state"] == state


@pytest.mark.parametrize(("there", "state"), [("25", OLD), ("15", NOT_CONFIRMED)])
def test_33_only_current_figures_can_be_chosen_on_the_model_page(
    incoming: Incoming, there: str, state: str
) -> None:
    model_id = incoming.new_model("rail.3mf", a_project("15", grams="21"))
    plate_id = incoming.plates(model_id)["1"]["plate_id"]
    belongs = {"kind": "plate", "model_id": model_id, "plate_id": plate_id}
    page = incoming.one("rail.gcode", a_gcode(there))
    incoming.added(incoming.say(page, belongs_to=belongs))
    [beside] = [one for one in _figures(incoming, model_id) if one["total_grams"] == "20"]
    assert beside["verdict"]["state"] == state

    refused = incoming.client.post(
        f"{API}/figures/{beside['summary']['estimate_id']}/use", headers=incoming.key()
    )

    assert (refused.status_code, refused.json()["code"]) == (409, "not_current")
    assert incoming.plates(model_id)["1"]["total_grams"] == "21"


# --- Rows with a new revision, and one where nothing is compared ----------------------------------


@pytest.mark.parametrize("infill", ["15", "25", SILENT])
@pytest.mark.parametrize("plates", [1, 2], ids=["13 one part", "14 several parts"])
def test_a_new_revision_brings_its_own_figures(
    incoming: Incoming, plates: int, infill: str | None
) -> None:
    first = a_project("15", plates=plates, grams="20")
    more = {"parts": TWO_PARTS} if plates > 1 else {}
    model_id = incoming.new_model("rail.3mf", first, **more)
    changed = a_project(infill, plates=plates, grams="21", shape="wider")
    page = incoming.one("rail-v2.3mf", changed)
    page = _answered(incoming, page, "same_project" if plates > 1 else "close_shape")
    added = incoming.added(page)

    assert len(added["revision_ids"]) == plates
    assert _verdict(incoming, model_id, "21")["state"] == CURRENT
    assert _verdict(incoming, model_id, "20")["state"] == OLD


@pytest.mark.parametrize(
    ("there", "state"), [("25", OLD), (SILENT, COULDNT_COMPARE), ("15", CURRENT)]
)
def test_12_a_close_shape_sliced_again(
    incoming: Incoming, monkeypatch: pytest.MonkeyPatch, there: str | None, state: str
) -> None:
    monkeypatch.setattr(
        reader, "compare_shapes", lambda shape, others, **_: [ShapeMatch.CLOSE for _ in others]
    )
    model_id = incoming.new_model("rail.3mf", _sized(a_project("15", grams="20")))
    page = incoming.one("export.3mf", _sized(a_project(there, shape="again")))
    incoming.added(_answered(incoming, page, "close_shape"))

    assert _verdict(incoming, model_id, "20")["state"] == state


def _sized(parsed: ParsedFile) -> ParsedFile:
    size = {"size_x": Decimal(30), "size_y": Decimal(20), "size_z": Decimal(5)}
    objects = tuple(one.model_copy(update={**size, "triangle_count": 12}) for one in parsed.objects)

    return parsed.model_copy(update={"objects": objects})


def test_24_the_same_bytes_again_change_no_figures(incoming: Incoming) -> None:
    model_id = incoming.new_model("rail.3mf", a_project("15", grams="20"))
    before = incoming.plates(model_id)
    again = incoming.send("rail.3mf", content=incoming.contents["rail.3mf"]).json()
    incoming.read()
    page = incoming.get(again["id"])
    assert page["next_question"]["code"] == "same_file"
    incoming.added(incoming.say(page, belongs_to={"kind": "new_model"}))

    assert incoming.plates(model_id) == before
