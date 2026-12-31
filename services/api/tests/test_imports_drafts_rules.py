"""Which question a file opens: the seven rules of D3, in their order (D3 of S2)."""

from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select

from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import (
    FileContainer,
    ImportKind,
    ParsedFile,
    ParsedObject,
)
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_support import channel, described, export, plate

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres

PARTS = [
    {"name": "Rail", "object_keys": ["rail"]},
    {"name": "Hood", "object_keys": ["hood"]},
    {"name": "Grille", "object_keys": ["grille"]},
    {"name": "Foot", "object_keys": ["foot"]},
]


def one_part(shape: str = "shape-sleeve", name: str = "sleeve") -> ParsedFile:
    return described({name: (name, shape)}, shape=shape)


def kit(**shapes: str) -> ParsedFile:
    """One plate per part."""
    return described(
        *({name: (name, shape)} for name, shape in shapes.items()), shape="|".join(shapes.values())
    )


def gcode(*channels: Any, seconds: int = 3600, **details: Any) -> ParsedFile:
    return ParsedFile(
        kind=ImportKind.GCODE,
        container=FileContainer.GCODE,
        plates=(plate("1", channels=list(channels), seconds=seconds),),
        **details,
    )


def add_enclosure(incoming: Incoming) -> str:
    shapes = {"rail": "s-rail", "hood": "s-hood", "grille": "s-grille", "foot": "s-foot"}

    return incoming.new_model("nas-enclosure.3mf", kit(**shapes), parts=PARTS)


def _question(page: dict[str, Any]) -> dict[str, Any]:
    question = page["next_question"]
    assert question is not None, page["review"]
    assert page["status"] == "question"

    return question  # type: ignore[no-any-return]


# --- 1. The same file ---


def test_the_same_file_again_asks_and_can_be_a_separate_entry(incoming: Incoming) -> None:
    """Criterion 4: the bytes are stored once."""
    parsed = one_part()
    content = b"PK\x03\x04same"
    incoming.reader.results[content] = parsed
    first = incoming.send("sleeve.3mf", parsed, content=content).json()
    incoming.read()
    model_id = incoming.added(incoming.get(first["id"]))["model_id"]
    second = incoming.send("sleeve.3mf", content=content).json()
    incoming.read()
    page = incoming.get(second["id"])
    question = _question(page)

    assert question["code"] == "same_file"
    assert [choice["model_id"] for choice in question["choices"]] == [model_id]
    assert question["suggested"] is None

    page = incoming.say(page, belongs_to={"kind": "new_model"})
    assert incoming.added(page)["model_id"] != model_id
    assert incoming.stored_files() == 1


def test_a_file_that_still_waits_is_not_imported_twice(incoming: Incoming) -> None:
    first = incoming.send("sleeve.3mf", one_part(), content=b"PK\x03\x04same").json()
    second = incoming.send("copy.3mf", content=b"PK\x03\x04same").json()

    assert second["id"] == first["id"]
    assert incoming.client.get(f"{API}/files").json()["total"] == 1


def test_an_archived_model_only_counts_for_the_same_file(incoming: Incoming) -> None:
    page = incoming.one("sleeve.3mf", one_part())
    model_id = incoming.added(page)["model_id"]
    archived = incoming.client.post(
        "/api/v1/catalogue/archive",
        json={"model_ids": [model_id], "archived": True},
        headers=incoming.key(),
    )
    assert archived.status_code == 200, archived.text

    # The same shape in other bytes: rule 3 skips the archived model.
    assert incoming.one("other.3mf", one_part())["next_question"] is None

    again = incoming.send("sleeve.3mf", content=incoming.contents["sleeve.3mf"]).json()
    incoming.read()
    question = _question(incoming.get(again["id"]))
    assert question["code"] == "same_file"
    assert question["choices"][0]["is_archived"]


# --- 2. The same project again ---


def test_half_of_the_parts_with_the_same_shape_is_the_same_project(incoming: Incoming) -> None:
    """Also under a new file name; the other parts of the model stay."""
    model_id = add_enclosure(incoming)
    page = incoming.one("saved-as-kit.3mf", kit(rail="s-rail", hood="s-hood-2"))
    question = _question(page)

    assert question["code"] == "same_project"
    assert question["suggested"]["model_id"] == model_id

    page = incoming.say(page, belongs_to=question["suggested"])
    assert [(one["part_name"], one["label"]) for one in page["review"]["revisions"]] == [
        ("Hood", "v2")
    ]
    assert incoming.added(page)["model_id"] == model_id

    model = incoming.client.get(f"/api/v1/library/models/{model_id}").json()
    assert {part["name"] for part in model["parts"]} == {"Rail", "Hood", "Grille", "Foot"}
    assert len(incoming.plates(model_id)) == 4


def test_a_quarter_of_the_parts_is_no_match(incoming: Incoming) -> None:
    add_enclosure(incoming)
    other = kit(rail="s-rail", arm="s-arm", base="s-base", lid="s-lid")

    assert incoming.one("lamp.3mf", other)["next_question"] is None


def test_the_same_name_and_one_part_is_the_same_project(incoming: Incoming) -> None:
    add_enclosure(incoming)
    other = kit(rail="s-rail", arm="s-arm", base="s-base", lid="s-lid")

    assert _question(incoming.one("nas-enclosure (1).3mf", other))["code"] == "same_project"


def test_a_new_part_of_the_same_project_is_left_out_until_it_is_taken(incoming: Incoming) -> None:
    model_id = add_enclosure(incoming)
    page = incoming.one("kit.3mf", kit(rail="s-rail", hood="s-hood", door="s-door"))
    page = incoming.say(page, belongs_to={"kind": "project", "model_id": model_id})
    rows = page["review"]["questions"][0]["shapes"]
    assert [(row["name"], row["answer"]["role"]) for row in rows] == [
        ("rail", "part"),
        ("hood", "part"),
        ("door", "leave_out"),
    ]
    # A plate with only a part that was left out isn't added.
    assert not [one for one in page["review"]["plates"] if one["place"] == "new_plate"]

    page = incoming.say(
        page, shapes=[{"object_keys": ["door"], "role": "new_part", "name": "Door"}]
    )
    assert [one["name"] for one in page["review"]["plates"] if one["place"] == "new_plate"] == [
        "Plate 3"
    ]
    incoming.added(page)
    assert len(incoming.plates(model_id)) == 5


# --- 3. By its shape ---


def test_the_same_shape_belongs_to_its_revision_and_adds_none(incoming: Incoming) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    page = incoming.one("export.3mf", one_part())
    question = _question(page)

    assert question["code"] == "same_shape"
    assert question["choices"][0]["match"] == "same"
    page = incoming.say(page, belongs_to=question["suggested"])
    assert page["review"]["revisions"] == []
    assert incoming.added(page)["revision_ids"] == []
    assert len(incoming.plates(model_id)) == 1


def test_the_same_name_with_another_shape_asks_about_a_new_revision(incoming: Incoming) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    page = incoming.one("sleeve-v2.3mf", one_part("another-shape"))
    question = _question(page)

    assert question["code"] == "close_shape"
    assert question["suggested"]["kind"] == "new_revision"
    page = incoming.say(page, belongs_to=question["suggested"], revision={"label": "wider"})
    [revision] = page["review"]["revisions"]
    assert (revision["label"], revision["is_in_use"]) == ("wider", True)
    added = incoming.added(page)
    assert (added["model_id"], len(added["revision_ids"])) == (model_id, 1)


def _with_two_revisions(incoming: Incoming) -> tuple[str, str]:
    """A model that had "another-shape" for a while. Returns it and the revision."""
    model_id = incoming.new_model("sleeve.3mf", one_part())
    page = incoming.one("sleeve-v2.3mf", one_part("another-shape"))
    page = incoming.say(page, belongs_to=_question(page)["suggested"])
    [revision_id] = incoming.added(page)["revision_ids"]

    return model_id, revision_id


def _delete_revision(incoming: Incoming, revision_id: str) -> None:
    deleted = incoming.client.delete(
        f"/api/v1/catalogue/revisions/{revision_id}", headers=incoming.key()
    )
    assert deleted.status_code == 200, deleted.text


def test_a_deleted_revision_is_never_suggested(incoming: Incoming) -> None:
    _, revision_id = _with_two_revisions(incoming)
    _delete_revision(incoming, revision_id)

    assert incoming.one("export.3mf", one_part("another-shape"))["next_question"] is None

    # Under the name of the model it is a new shape for it, as any other one.
    page = incoming.one("sleeve.3mf", one_part("another-shape"))
    assert _question(page)["code"] == "close_shape"
    page = incoming.say(page, belongs_to=_question(page)["suggested"])
    [added_id] = incoming.added(page)["revision_ids"]
    assert added_id != revision_id


def test_the_shape_of_an_older_revision_is_still_known(incoming: Incoming) -> None:
    model_id, newer_id = _with_two_revisions(incoming)
    question = _question(incoming.one("export.3mf", one_part()))

    assert question["code"] == "same_shape"
    assert question["suggested"]["model_id"] == model_id
    assert question["suggested"]["revision_id"] not in (None, newer_id)


def test_a_revision_that_was_deleted_meanwhile_is_refused(incoming: Incoming) -> None:
    _, revision_id = _with_two_revisions(incoming)
    page = incoming.one("export.3mf", one_part("another-shape"))
    suggested = _question(page)["suggested"]
    assert (suggested["kind"], suggested["revision_id"]) == ("revision", revision_id)
    page = incoming.say(page, belongs_to=suggested)
    _delete_revision(incoming, revision_id)
    before = incoming.library_rows()

    refused = incoming.add(page)
    assert (refused.status_code, refused.json()["code"]) == (409, "revision_gone")
    assert incoming.library_rows() == before
    assert incoming.get(page["id"])["review"]["problem_code"] == "revision_gone"


def _sized(name: str, shape: str, side: str) -> ParsedFile:
    entry = ParsedObject(
        key=name,
        name=name,
        fingerprint=shape,
        size_x=Decimal(side),
        size_y=Decimal(20),
        size_z=Decimal(5),
        triangle_count=12,
    )
    parsed = one_part(shape, name)

    return parsed.model_copy(update={"objects": (entry,)})


@pytest.mark.parametrize(
    ("result", "code", "kind"),
    [
        (ShapeMatch.SAME, "same_shape", "revision"),
        (ShapeMatch.CLOSE, "close_shape", "revision"),
        (ShapeMatch.MIRRORED, "close_shape", "new_revision"),
        (ShapeMatch.NOT_COMPARED, None, None),
    ],
)
def test_what_the_exact_comparison_says_decides(
    incoming: Incoming,
    monkeypatch: pytest.MonkeyPatch,
    result: ShapeMatch,
    code: str | None,
    kind: str | None,
) -> None:
    """Criterion 48: a mirrored shape never opens "This belongs to", nor does one not compared."""
    monkeypatch.setattr(
        reader, "compare_shapes", lambda shape, others, **_: [result for _ in others]
    )
    incoming.new_model("hook.3mf", _sized("hook", "shape-1", "30"))
    page = incoming.one("other.3mf", _sized("thing", "shape-2", "30.05"))

    if code is None:
        assert page["next_question"] is None
    else:
        question = _question(page)
        assert (question["code"], question["suggested"]["kind"]) == (code, kind)


def test_a_file_with_more_parts_never_asks_about_one_shape(incoming: Incoming) -> None:
    incoming.new_model("rail.3mf", one_part("s-rail", "rail"))

    assert incoming.one("kit.3mf", kit(rail="s-rail", hood="s-hood"))["next_question"] is None


def test_a_shape_for_a_model_that_had_none(incoming: Incoming) -> None:
    """Criterion 43: with "I don't know" its figures aren't used."""
    parsed = gcode(channel("9.8"))
    model_id = incoming.new_model("ECC2_0.4_door-sign_PETG_0.2_1h24m.gcode", parsed)
    page = incoming.one("door-sign.stl", one_part("s-sign").model_copy(update={"plates": ()}))
    question = _question(page)
    assert question["code"] == "shape_for_model"

    page = incoming.say(page, belongs_to=question["suggested"])
    assert _question(page)["code"] == "shape_sliced"
    assert not page["review"]["can_save"]

    page = incoming.say(page, shape_sliced="unknown")
    assert page["review"]["revisions"] == []
    incoming.added(page)
    assert incoming.plates(model_id)["1"]["state"]["state"] == "old"


# --- 4. Only grams and time ---


def test_a_gcode_without_a_model_becomes_one(incoming: Incoming) -> None:
    """Criterion 32: the name from OrcaSlicer's pattern, both amounts, no sum."""
    two = gcode(channel("9.80"), channel("2.60", colour="#FFFFFF", number=2)).model_copy(deep=True)
    [only] = two.plates
    two = two.model_copy(
        update={
            "plates": (
                only.model_copy(
                    update={"total_grams": None, "colour_change_waste": "probably_missing"}
                ),
            )
        }
    )
    page = incoming.one("ECC2_0.4_door-sign_PETG_0.2_1h24m.gcode", two)

    assert page["next_question"] is None
    assert page["filled_in"]["name"] == "Door sign"
    [shown] = page["review"]["plates"]
    assert shown["after"]["total_grams"] is None
    assert [one["grams"] for one in shown["after"]["channels"]] == ["9.8", "2.6"]
    assert shown["after"]["state"] == "not_confirmed"

    page = incoming.say(page, ticks=[shown["key"]])
    assert page["review"]["plates"][0]["after"]["state"] == "current"
    model_id = incoming.added(page)["model_id"]
    assert incoming.plates(model_id)["1"]["state"]["state"] == "current"


def test_a_second_gcode_chooses_nothing_and_can_be_a_new_plate(incoming: Incoming) -> None:
    """Criterion 44, and the rules run again after every add."""
    first, second = (
        incoming.one(f"ECC2_0.4_door-sign_PETG_0.2_{time}.gcode", gcode(channel(grams), seconds=s))
        for time, grams, s in (("1h24m", "9.8", 5040), ("41m", "5.1", 2460))
    )
    assert second["next_question"] is None

    model_id = incoming.added(first)["model_id"]
    page = incoming.get(second["id"])
    question = _question(page)
    assert question["code"] == "which_plate"
    assert question["suggested"] is None
    assert [choice["plate_number"] for choice in question["choices"]] == ["1"]

    page = incoming.say(page, belongs_to={"kind": "new_plate", "model_id": model_id})
    incoming.added(page)
    plates = incoming.plates(model_id)
    assert {number: one["total_grams"] for number, one in plates.items()} == {
        "1": "9.8",
        "2": "5.1",
    }


def test_equal_plates_leave_the_choice_open(incoming: Incoming) -> None:
    """Criterion 35."""
    rails = described(*({f"rail{n}": (f"rail{n}", f"s{n}")} for n in range(1, 4)), shape="rails")
    figures = tuple(
        one.model_copy(update={"channels": (channel("41.71"),), "duration_s": 9240})
        for one in rails.plates
    )
    names = [{"name": f"Rail {n}", "object_keys": [f"rail{n}"]} for n in range(1, 4)]
    incoming.new_model("rails.3mf", rails.model_copy(update={"plates": figures}), parts=names)
    alike = _question(incoming.one("something.gcode", gcode(channel("41.71"), seconds=9240)))

    assert alike["suggested"] is None
    assert {choice["plate_number"] for choice in alike["choices"]} == {"1", "2", "3"}

    named = _question(incoming.one("rails plate 2.gcode", gcode(channel("41.71"), seconds=9240)))
    assert named["suggested"]["plate_id"] == next(
        choice["plate_id"] for choice in named["choices"] if choice["plate_number"] == "2"
    )


def test_a_sliced_export_finds_the_plates_of_its_project(incoming: Incoming) -> None:
    model_id = add_enclosure(incoming)
    sliced = export(
        *(
            plate(str(n), f"Plate {n}", grams="10", has_slice=True, objects=[name])
            for n, name in ((1, "rail"), (2, "hood"))
        ),
        container=FileContainer.SLICED_3MF,
    )
    page = incoming.one("sliced.gcode.3mf", sliced)
    question = _question(page)

    assert question["code"] == "which_plate"
    assert question["suggested"]["kind"] == "project"
    page = incoming.say(page, belongs_to=question["suggested"])
    joined = {one["number"] for one in page["review"]["plates"] if one["is_in_file"]}
    assert joined == {"1", "2"}
    incoming.added(page)
    assert incoming.plates(model_id)["3"]["total_grams"] is None


# --- 5 to 7 ---


def test_a_saved_link_gets_its_file(incoming: Incoming) -> None:
    """Criterion 13: one model with link and file."""
    link = incoming.client.post(
        "/api/v1/library/models",
        json={"name": "Fan guard", "source_url": "https://example.invalid/guard"},
        headers=incoming.key(),
    ).json()
    page = incoming.one("fan-guard-92mm.stl", one_part("s-guard"))
    question = _question(page)

    assert question["code"] == "saved_link"
    page = incoming.say(page, belongs_to=question["suggested"])
    assert incoming.added(page)["model_id"] == link["model_id"]
    assert incoming.library_rows()["library_models"] == 1


def test_side_files_ask_once_per_drop(incoming: Incoming) -> None:
    model_id = incoming.new_model("comb.3mf", one_part("s-comb"))
    first, second = incoming.drop({"comb drawing.pdf": None, "comb notes.txt": None})
    page = incoming.get(first)
    question = _question(page)

    assert incoming.get(second)["id"] == first
    assert [one["file_name"] for one in page["goes_with"]] == ["comb notes.txt"]
    assert (question["code"], question["suggested"]["model_id"]) == ("which_model", model_id)

    page = incoming.say(page, belongs_to=question["suggested"])
    incoming.added(page)
    files = incoming.client.get(f"/api/v1/library/models/{model_id}").json()
    assert "comb notes.txt" in str(files)
    assert "comb drawing.pdf" in str(files)


def test_nothing_applies(incoming: Incoming) -> None:
    incoming.new_model("comb.3mf", one_part("s-comb"))
    page = incoming.one("lamp.3mf", one_part("s-lamp"))

    assert (page["status"], page["next_question"]) == ("ready", None)


# --- Which question comes first ---


def test_the_same_file_goes_before_the_same_project(incoming: Incoming) -> None:
    add_enclosure(incoming)
    again = incoming.send("again.3mf", content=incoming.contents["nas-enclosure.3mf"]).json()
    incoming.read()

    assert _question(incoming.get(again["id"]))["code"] == "same_file"


def test_a_shape_goes_before_a_saved_link(incoming: Incoming) -> None:
    incoming.client.post(
        "/api/v1/library/models",
        json={"name": "Sleeve", "source_url": "https://example.invalid/sleeve"},
        headers=incoming.key(),
    )
    incoming.new_model("cover.3mf", one_part())

    assert _question(incoming.one("sleeve.stl", one_part()))["code"] == "same_shape"


def test_which_project_comes_before_the_changes(incoming: Incoming) -> None:
    """B104: neither file says when it was saved, and their settings differ."""

    def saved(infill: str) -> ParsedFile:
        parsed = kit(rail="s-rail", hood="s-hood")

        return parsed.model_copy(
            update={
                "saved_at": None,
                "container": FileContainer.PROJECT_3MF,
                "plates": tuple(
                    one.model_copy(update={"settings": {"infill": infill}}) for one in parsed.plates
                ),
            }
        )

    model_id = incoming.new_model("nas.3mf", saved("15"), parts=PARTS[:2])
    page = incoming.one("nas-2.3mf", saved("25"))
    page = incoming.say(page, belongs_to={"kind": "project", "model_id": model_id})

    assert _question(page)["code"] == "which_project"
    assert not page["review"]["can_save"]
    later = incoming.say(page, which_project="later")
    assert later["review"]["can_save"]
    page = incoming.say(later, which_project="new")
    assert all(one["becomes_project"] for one in page["review"]["plates"])
    incoming.added(page)


def test_looking_twice_stores_nothing(incoming: Incoming) -> None:
    add_enclosure(incoming)
    page = incoming.one("kit.3mf", kit(rail="s-rail", hood="s-hood-2"))
    rows = incoming.library_rows()

    assert incoming.get(page["id"]) == incoming.get(page["id"])
    assert incoming.library_rows() == rows

    with incoming.factory() as session:
        waiting = session.scalars(select(ImportRecord).where(ImportRecord.status == "ready")).one()
        assert waiting.model_id is None
