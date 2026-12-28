"""Adding files on the page of a model (1.7 of the D3 plan)."""

from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.imports import discarding, service, shapes
from filamentry.imports.contracts import EstimateState, PlateRequirement
from filamentry.imports.models import ImportRecord, ModelDraft
from filamentry.imports.parsing.types import FileContainer, ImportKind, ParsedFile
from filamentry.library import service as library
from tests.test_imports_drafts_rules import add_enclosure, gcode, kit, one_part
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_figures_story import stl
from tests.test_imports_support import channel, plate, project

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres


def _open(incoming: Incoming, model_id: str, purpose: str = "files", **more: Any) -> dict[str, Any]:
    answer = incoming.client.post(
        f"{API}/model-drafts",
        json={"model_id": model_id, "purpose": purpose, **more},
        headers=incoming.key(),
    )
    assert answer.status_code == 201, answer.text
    found: dict[str, Any] = answer.json()

    return found


def _with_file(
    incoming: Incoming, draft: dict[str, Any], name: str, parsed: ParsedFile | None
) -> dict[str, Any]:
    url = f"{API}/uploads/model-drafts/{draft['id']}"
    answer = incoming.send(name, parsed, url=url)
    assert answer.status_code == 201, answer.text
    incoming.read()

    return _get(incoming, draft)


def _get(incoming: Incoming, draft: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = incoming.client.get(f"{API}/model-drafts/{draft['id']}").json()

    return found


def _say(incoming: Incoming, draft: dict[str, Any], **changes: Any) -> dict[str, Any]:
    answer = incoming.client.patch(
        f"{API}/model-drafts/{draft['id']}",
        json={"version": draft["version"], "changes": changes},
        headers=incoming.key(),
    )
    assert answer.status_code == 200, answer.text
    found: dict[str, Any] = answer.json()

    return found


def _save(incoming: Incoming, draft: dict[str, Any], **more: Any) -> Any:
    return incoming.client.post(
        f"{API}/model-drafts/{draft['id']}/save",
        json={"version": draft["version"], "outcome_key": draft["outcome_key"], **more},
        headers=incoming.key(),
    )


def _codes(draft: dict[str, Any]) -> list[str]:
    return [question["code"] for question in draft["questions"]]


def test_a_new_revision_with_its_words(incoming: Incoming) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    draft = _with_file(incoming, _open(incoming, model_id, "revision"), "b.3mf", one_part("s-b"))

    assert draft["can_save"], draft
    assert [one["label"] for one in draft["revisions"]] == ["v2"]
    saved = _save(incoming, draft, revision={"label": "b", "note": "Wider", "use_now": False})
    assert saved.status_code == 200, saved.text
    assert len(saved.json()["revision_ids"]) == 1

    part = incoming.client.get(f"/api/v1/library/models/{model_id}").json()["parts"][0]
    assert "Wider" in str(part)
    assert _get(incoming, draft)["files"][0]["state"] == "added"
    # A model draft is no import in the list.
    assert incoming.client.get(f"{API}/files").json()["total"] == 1


@pytest.mark.parametrize(
    ("words", "in_use"),
    [
        # The box is as it stood when the form opened: the one that fits stays (D2).
        ({"label": "b"}, "v1"),
        ({"label": "b", "use_now": False}, "v1"),
        ({"label": "b", "use_now": True}, "b"),
    ],
)
def test_the_answer_about_use_this_one_from_now_on_counts(
    incoming: Incoming, words: dict[str, Any], in_use: str
) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    [part] = incoming.client.get(f"/api/v1/library/models/{model_id}").json()["parts"]
    fits = incoming.client.post(
        f"/api/v1/library/revisions/{part['revisions'][0]['id']}/fit",
        json={"verdict": "fit_confirmed"},
        headers=incoming.key(),
    )
    assert fits.status_code == 201, fits.text
    draft = _with_file(incoming, _open(incoming, model_id, "revision"), "b.3mf", one_part("s-b"))
    assert _save(incoming, draft, revision=words).status_code == 200

    with incoming.factory() as session:
        [now] = library.parts_of(session, UUID(model_id))

    assert now.best_revision is not None
    assert now.best_revision.revision_label == in_use


def test_a_gcode_for_the_plate_of_the_form_asks_only_the_tick(incoming: Incoming) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    plate_id = incoming.plates(model_id)["1"]["plate_id"]
    draft = _open(incoming, model_id, "attach", plate_id=plate_id)
    draft = _with_file(incoming, draft, "x.gcode", gcode(channel("4.5")))

    assert _codes(draft) == ["tick_sliced_as_now"]
    assert (draft["can_save"], draft["outcomes"][0]["verdict"]["state"]) == (True, "not_confirmed")

    draft = _say(incoming, draft, ticks=[plate_id])
    assert draft["outcomes"][0]["after"]["state"] == "current"
    assert _save(incoming, draft).json()["plates"] == [plate_id]
    assert incoming.plates(model_id)["1"]["state"]["state"] == "current"


def test_a_gcode_without_a_plate_asks_which(incoming: Incoming) -> None:
    model_id = add_enclosure(incoming)
    draft = _with_file(incoming, _open(incoming, model_id), "x.gcode", gcode(channel("4.5")))

    assert not draft["can_save"]
    draft = _say(incoming, draft, belongs_to={"kind": "new_plate"})
    assert _codes(draft)[0] == "new_plate_contents"

    model = incoming.client.get(f"/api/v1/library/models/{model_id}").json()
    rail = next(part for part in model["parts"] if part["name"] == "Rail")
    part_id = rail.get("part_id") or rail["id"]
    draft = _say(
        incoming,
        draft,
        belongs_to={"kind": "new_plate", "contents": [{"part_id": part_id, "copies": 2}]},
    )
    assert draft["can_save"], draft
    assert _save(incoming, draft).status_code == 200
    assert incoming.plates(model_id)["5"]["contents"][0]["copies"] == 2


def test_every_new_shape_gets_a_row_and_nothing_is_linked_unseen(incoming: Incoming) -> None:
    """Criterion 30, B86."""
    model_id = add_enclosure(incoming)
    draft = _open(incoming, model_id, "revision")
    draft = _with_file(incoming, draft, "x.3mf", kit(hood="s-hood-2", door="s-door", arm="s-arm"))
    question = draft["questions"][0]

    assert (question["code"], question["is_required"]) == ("which_part", True)
    assert [(row["name"], row["answer"]) for row in question["shapes"]] == [
        ("hood", None),
        ("door", None),
        ("arm", None),
    ]
    assert _save(incoming, draft).status_code == 409

    hood = question["shapes"][0]["existing_part_id"]
    assert hood is not None
    rows = [
        {"object_keys": ["hood"], "role": "part", "part_id": hood},
        {"object_keys": ["door"], "role": "part", "part_id": hood},
        {"object_keys": ["arm"], "role": "leave_out"},
    ]
    twice = incoming.client.patch(
        f"{API}/model-drafts/{draft['id']}",
        json={"version": draft["version"], "changes": {"shapes": rows}},
        headers=incoming.key(),
    ).json()
    assert not twice["can_save"]

    rows[1] = {"object_keys": ["door"], "role": "new_part", "name": "Door"}
    draft = _say(incoming, twice, shapes=rows)
    assert draft["can_save"], draft
    saved = _save(incoming, draft)
    assert saved.status_code == 200, saved.text
    assert len(saved.json()["revision_ids"]) == 2


def test_another_outcome_by_then_saves_nothing(incoming: Incoming) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    plate_id = incoming.plates(model_id)["1"]["plate_id"]
    draft = _open(incoming, model_id, "attach", plate_id=plate_id)
    draft = _with_file(incoming, draft, "x.gcode", gcode(channel("4.5")))
    typed = incoming.client.post(
        f"{API}/plates/{plate_id}/estimates",
        json={"channels": [{"channel": 1, "grams": "3"}], "duration_s": 60},
        headers=incoming.key(),
    )
    assert typed.status_code == 201
    late = _save(incoming, draft)

    assert (late.status_code, late.json()["code"]) == (409, "outcome_changed")
    assert incoming.plates(model_id)["1"]["total_grams"] == "3"


def test_a_tick_goes_when_the_project_changed_meanwhile(incoming: Incoming) -> None:
    def saved(infill: str) -> ParsedFile:
        return project(
            plate("1", "Plate 1", objects=["sleeve"], settings={"infill": infill}),
            objects=one_part().objects,
            container=FileContainer.PROJECT_3MF,
        )

    model_id = incoming.new_model("sleeve.3mf", saved("15"))
    page = incoming.one("sleeve.gcode", gcode(channel("4.5")))
    plate_id = incoming.plates(model_id)["1"]["plate_id"]
    belongs = {"kind": "plate", "model_id": model_id, "plate_id": plate_id}
    page = incoming.say(page, belongs_to=belongs)
    page = incoming.say(page, ticks=[plate_id])
    assert not page["review"]["ticks_cleared"]

    other = incoming.one("sleeve.3mf", saved("25"))
    other = incoming.say(other, belongs_to={"kind": "project", "model_id": model_id})
    incoming.added(other)

    late = incoming.add(page)
    assert (late.status_code, late.json()["code"]) == (409, "outcome_changed")
    page = incoming.get(page["id"])
    assert page["review"]["ticks_cleared"]
    # Ticking again is about the plate as it is now.
    page = incoming.say(page, ticks=[plate_id])
    assert not page["review"]["ticks_cleared"]
    incoming.added(page)


def test_a_tick_under_the_proposed_place_counts(incoming: Incoming) -> None:
    """The page shows the plate that is proposed, so that is the plate the tick is about."""
    model_id = incoming.new_model("sleeve.3mf", one_part())
    plate_id = incoming.plates(model_id)["1"]["plate_id"]
    page = incoming.one("sleeve plate 1.gcode", gcode(channel("4.5")))
    proposed = page["next_question"]["suggested"]
    assert proposed["plate_id"] == plate_id

    page = incoming.say(page, ticks=[plate_id])
    assert not page["review"]["ticks_cleared"]

    page = incoming.say(page, belongs_to=proposed, ticks=[plate_id])
    assert not page["review"]["ticks_cleared"]
    incoming.added(page)
    assert incoming.plates(model_id)["1"]["state"]["state"] == "current"


def test_typed_figures_stay_unless_the_new_ones_are_chosen(incoming: Incoming) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    plate_id = incoming.plates(model_id)["1"]["plate_id"]
    incoming.client.post(
        f"{API}/plates/{plate_id}/estimates",
        json={"channels": [{"channel": 1, "grams": "3"}], "duration_s": 60},
        headers=incoming.key(),
    )
    draft = _open(incoming, model_id, "attach", plate_id=plate_id)
    draft = _with_file(incoming, draft, "x.gcode", gcode(channel("4.5")))
    [outcome] = draft["outcomes"]
    assert (outcome["place"], outcome["before"]["total_grams"]) == ("beside", "3")
    assert _save(incoming, draft).status_code == 200
    assert incoming.plates(model_id)["1"]["total_grams"] == "3"


def test_a_closed_form_takes_its_files_along(incoming: Incoming) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    first = _with_file(incoming, _open(incoming, model_id), "a.3mf", one_part("s-a"))
    second = _with_file(incoming, _open(incoming, model_id), "b.3mf", one_part("s-b"))
    assert incoming.stored_files() == 3

    url = f"{API}/model-drafts/{first['id']}"
    assert incoming.client.delete(url, headers=incoming.key()).status_code == 204
    assert incoming.client.get(url).status_code == 404
    assert incoming.stored_files() == 2

    # One that nobody closed goes after a day.
    with unit_of_work(incoming.factory) as session:
        session.execute(
            update(ModelDraft)
            .where(ModelDraft.id == UUID(second["id"]))
            .values(updated_at=utc_now() - timedelta(hours=25))
        )

    discarding.clean_up(incoming.factory)
    assert (incoming.model_drafts(), incoming.stored_files()) == (0, 1)


def test_a_refused_file_names_its_reason(incoming: Incoming) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    draft = _open(incoming, model_id)
    url = f"{API}/uploads/model-drafts/{draft['id']}"
    refused = incoming.send("setup.exe", url=url)

    assert (refused.status_code, refused.json()["code"]) == (422, "type_not_accepted")
    assert incoming.client.get(f"{API}/files").json()["counts"]["turned_down"] == 0


def test_a_file_that_was_taken_out_can_be_chosen_again(incoming: Incoming) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    parsed = one_part("s-b")
    draft = _open(incoming, model_id, "revision")
    url = f"{API}/uploads/model-drafts/{draft['id']}"
    assert incoming.send("b.3mf", parsed, url=url, content=b"PK\x03\x04b").status_code == 201
    incoming.read()
    draft = _get(incoming, draft)
    [file] = draft["files"]
    draft = _say(incoming, draft, left_out_files=[file["id"]])
    assert not draft["can_save"]

    assert incoming.send("b.3mf", parsed, url=url, content=b"PK\x03\x04b").status_code == 201
    again = _get(incoming, draft)

    assert again["draft"]["left_out_files"] == []
    assert [one["id"] for one in again["files"]] == [file["id"]]
    assert again["can_save"], again


@pytest.mark.parametrize("grams", [["0"], ["0", "0.00"]])
def test_typed_grams_of_nothing_are_refused(incoming: Incoming, grams: list[str]) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    draft = _open(incoming, model_id)
    channels = [{"channel": number, "grams": one} for number, one in enumerate(grams, 1)]

    refused = incoming.client.patch(
        f"{API}/model-drafts/{draft['id']}",
        json={
            "version": draft["version"],
            "changes": {"estimates": [{"plate": "1", "channels": channels}]},
        },
        headers=incoming.key(),
    )

    assert refused.status_code == 422, refused.text
    assert "Leave the grams empty when you do not know them." in refused.text
    assert _get(incoming, draft)["draft"]["estimates"] == []


@pytest.mark.parametrize("answer", ["revision", "new_revision"])
def test_a_new_shape_asks_whether_it_is_a_new_revision(incoming: Incoming, answer: str) -> None:
    """D2 M28.27, D3 E22: nothing is chosen beforehand."""
    model_id = incoming.new_model("sleeve.3mf", one_part())
    [part] = incoming.client.get(f"/api/v1/library/models/{model_id}").json()["parts"]
    [revision] = part["revisions"]
    draft = _with_file(incoming, _open(incoming, model_id), "wide.3mf", one_part("s-wide"))
    [question] = draft["questions"]

    assert (question["code"], question["suggested"]) == ("close_shape", None)
    assert [(one["kind"], one["revision_id"]) for one in question["choices"]] == [
        ("new_revision", revision["id"]),
        ("revision", revision["id"]),
    ]
    assert (draft["can_save"], draft["waiting_for"], draft["revisions"]) == (False, ["answer"], [])

    chosen = {"kind": answer, "revision_id": revision["id"]}
    draft = _say(incoming, draft, belongs_to=chosen)
    assert draft["can_save"], draft
    saved = _save(incoming, draft)

    assert saved.status_code == 200, saved.text
    assert len(saved.json()["revision_ids"]) == (1 if answer == "new_revision" else 0)


def _sliced_sleeve() -> ParsedFile:
    """The model's project, with figures of its own."""
    parsed = one_part()
    [only] = parsed.plates
    sliced = only.model_copy(
        update={"channels": (channel("20"),), "total_grams": Decimal(20), "duration_s": 3600}
    )

    return parsed.model_copy(update={"plates": (sliced,)})


def _revisions(incoming: Incoming, model_id: str) -> list[dict[str, Any]]:
    [part] = incoming.client.get(f"/api/v1/library/models/{model_id}").json()["parts"]
    found: list[dict[str, Any]] = sorted(part["revisions"], key=lambda one: one["id"])

    return found


def _revision_of(incoming: Incoming, name: str) -> str:
    with incoming.factory() as session:
        [record] = session.scalars(select(ImportRecord).where(ImportRecord.file_name == name))

        return str(record.revision_id)


def _plate_of(incoming: Incoming, model_id: str) -> PlateRequirement:
    with incoming.factory() as session:
        [found] = service.plates_for_model(session, UUID(model_id))

    return found


def _shapes_of(incoming: Incoming, revision_id: str) -> tuple[str, ...]:
    with incoming.factory() as session:
        return shapes.shapes_of(session, [UUID(revision_id)])[UUID(revision_id)].fingerprints


@pytest.mark.parametrize("parsed", [stl("s-wide"), one_part("s-wide")], ids=["stl", "3mf"])
def test_add_it_to_the_revision_gives_it_the_shape_of_the_file(
    incoming: Incoming, parsed: ParsedFile
) -> None:
    """D3 E22."""
    model_id = incoming.new_model("sleeve.3mf", _sliced_sleeve())
    [revision] = _revisions(incoming, model_id)
    before = _plate_of(incoming, model_id).state
    assert before is not None and before.state is EstimateState.CURRENT
    name = "wide.stl" if parsed.kind is ImportKind.PLAIN_MESH else "wide.3mf"
    draft = _with_file(incoming, _open(incoming, model_id), name, parsed)
    chosen = {"kind": "revision", "revision_id": revision["id"]}
    saved = _save(incoming, _say(incoming, draft, belongs_to=chosen))

    assert saved.status_code == 200, saved.text
    assert len(_revisions(incoming, model_id)) == 1
    assert _shapes_of(incoming, revision["id"]) == ("s-wide",)
    after = _plate_of(incoming, model_id).state
    assert after is not None and after.state is not EstimateState.CURRENT


@pytest.mark.parametrize("answer", ["revision", "new_revision"])
def test_a_sliced_file_goes_with_the_shape_that_was_asked_about(
    incoming: Incoming, answer: str
) -> None:
    model_id = incoming.new_model("sleeve.3mf", _sliced_sleeve())
    [first] = _revisions(incoming, model_id)
    draft = _with_file(incoming, _open(incoming, model_id), "new.stl", stl("s-wide"))
    draft = _with_file(incoming, draft, "new.gcode", gcode(channel("25")))
    chosen = {"kind": answer, "revision_id": first["id"]}
    [_, sliced] = draft["files"]
    on_plate = {"import_id": sliced["id"], "sliced_plate": None, "role": "plate", "plate": "1"}
    saved = _save(incoming, _say(incoming, draft, belongs_to=chosen, files=[on_plate]))

    assert saved.status_code == 200, saved.text
    [*_, last] = _revisions(incoming, model_id)
    assert (last["id"] == first["id"]) == (answer == "revision")
    assert _revision_of(incoming, "new.stl") == last["id"]
    assert _revision_of(incoming, "new.gcode") == last["id"]


def test_the_answer_is_not_about_a_shape_that_the_model_knows(incoming: Incoming) -> None:
    model_id = incoming.new_model("sleeve.3mf", _sliced_sleeve())
    [first] = _revisions(incoming, model_id)
    draft = _with_file(incoming, _open(incoming, model_id, "revision"), "b.3mf", one_part("s-b"))
    assert _save(incoming, draft, revision={"label": "b", "use_now": True}).status_code == 200
    [_, second] = _revisions(incoming, model_id)

    draft = _with_file(incoming, _open(incoming, model_id), "new.stl", stl("s-wide"))
    draft = _with_file(incoming, draft, "old.stl", stl("shape-sleeve"))
    chosen = {"kind": "revision", "revision_id": second["id"]}
    saved = _save(incoming, _say(incoming, draft, belongs_to=chosen))

    assert saved.status_code == 200, saved.text
    assert _revision_of(incoming, "new.stl") == second["id"]
    assert _revision_of(incoming, "old.stl") == first["id"]
