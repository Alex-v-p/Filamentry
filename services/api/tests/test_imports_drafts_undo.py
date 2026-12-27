""" "Undo" right after a file was added to a model that was there, and when it is refused."""

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.catalogue import removal
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.imports import discarding, manual
from filamentry.imports.contracts import NewPlate, PlateContent
from filamentry.imports.models import ImportRecord, PlateEvent
from filamentry.imports.parsing.types import FileContainer
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from filamentry.library.models import DeclinedName, ModelFilament
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow, RunRow
from filamentry.printer import attempts
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt
from tests.test_imports_drafts_rules import add_enclosure, gcode, kit, one_part
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_support import channel, export, plate
from tests.test_library_parts import wait_until_blocked

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres

# Everything that the library and this module know about models, without bookkeeping.
_TABLES = (
    "library_models",
    "library_model_filaments",
    "library_parts",
    "library_revisions",
    "library_fit_records",
    "library_prints",
    "library_model_files",
    "library_removed_files",
    "library_file_holds",
    "library_aliases",
    "library_collection_models",
    "library_source_links",
    "library_related_models",
    "library_tags",
    "library_tag_proposals",
    "library_undo_rows",
    "library_declined_names",
    "library_search_words",
    "imports_projects",
    "imports_plates",
    "imports_plate_contents",
    "imports_objects",
    "imports_slices",
    "imports_figures",
    "imports_plate_states",
    "imports_revision_shapes",
)
_IGNORED = {
    "library_search_words": ("id",),
    # The import lets go of its bytes, and holds them again.
    "library_file_holds": ("created_at",),
    # The events that were taken back keep their numbers.
    "imports_plate_states": ("last_number",),
}


def _everything(incoming: Incoming) -> dict[str, list[str]]:
    found = {}

    with incoming.factory() as session:
        for table in _TABLES:
            rows = session.scalars(text(f"SELECT to_jsonb(t)::text FROM {table} t"))  # noqa: S608
            ignored = {"version", "updated_at", *_IGNORED.get(table, ())}
            found[table] = sorted(
                json.dumps(
                    {name: value for name, value in json.loads(row).items() if name not in ignored},
                    sort_keys=True,
                )
                for row in rows
            )
        found["events"] = sorted(
            str(one)
            for one in session.scalars(select(PlateEvent.id).where(PlateEvent.undone_at.is_(None)))
        )

    return found


def _take_back(incoming: Incoming, import_id: str) -> Any:
    return incoming.client.post(f"{API}/files/{import_id}/take-back", headers=incoming.key())


# --- Ways to join a model -------------------------------------------------------------------------


@dataclass(frozen=True)
class Joining:
    """A model, and a page of a file that is about to join it."""

    model_id: str
    page: dict[str, Any]


def _sleeve(incoming: Incoming, grams: str | None = "12") -> str:
    figures = {"channels": (channel(grams),), "duration_s": 3600} if grams else {}
    parsed = one_part()
    [only] = parsed.plates

    return incoming.new_model(
        "sleeve.3mf", parsed.model_copy(update={"plates": (only.model_copy(update=figures),)})
    )


def _a_ticked_gcode(incoming: Incoming) -> Joining:
    model_id = _sleeve(incoming)
    [known] = incoming.plates(model_id).values()
    page = incoming.one("sleeve.gcode", gcode(channel("4.5")))
    belongs = {"kind": "plate", "model_id": model_id, "plate_id": known["plate_id"]}
    page = incoming.say(page, belongs_to=belongs)
    key = page["review"]["plates"][0]["key"]

    return Joining(model_id, incoming.say(page, ticks=[key], use_new_figures=[key]))


def _a_new_plate(incoming: Incoming) -> Joining:
    model_id = _sleeve(incoming)
    page = incoming.one("sleeve.gcode", gcode(channel("4.5")))

    return Joining(
        model_id, incoming.say(page, belongs_to={"kind": "new_plate", "model_id": model_id})
    )


def _a_new_revision(incoming: Incoming) -> Joining:
    model_id = _sleeve(incoming)
    page = incoming.one("sleeve-v2.3mf", one_part("another-shape"))

    return Joining(model_id, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


def _the_same_shape(incoming: Incoming) -> Joining:
    model_id = _sleeve(incoming)
    page = incoming.one("export.3mf", one_part())

    return Joining(model_id, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


def _the_project_again(incoming: Incoming) -> Joining:
    """Another shape for one part, a new part, and a plate of its own for that."""
    model_id = add_enclosure(incoming)
    page = incoming.one("kit.3mf", kit(rail="s-rail", hood="s-hood-2", door="s-door"))
    page = incoming.say(page, belongs_to={"kind": "project", "model_id": model_id})
    new_part = {"object_keys": ["door"], "role": "new_part", "name": "Door"}

    return Joining(model_id, incoming.say(page, shapes=[new_part]))


def _a_known_project_with_its_sliced_file(incoming: Incoming) -> Joining:
    """B84."""
    model_id = add_enclosure(incoming)
    sliced = export(
        *(
            plate(str(n), f"Plate {n}", grams="10", has_slice=True, objects=[name])
            for n, name in enumerate(("rail", "hood"), start=1)
        ),
        container=FileContainer.SLICED_3MF,
    )
    content = incoming.contents["nas-enclosure.3mf"]
    drop = UUID(int=84)
    first = incoming.send("nas-enclosure.3mf", content=content, drop=drop).json()
    incoming.send("nas-enclosure.gcode.3mf", sliced, drop=drop)
    incoming.read()
    page = incoming.get(first["id"])
    assert len(page["goes_with"]) == 1

    return Joining(model_id, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


def _a_project_for_a_plain_stl(incoming: Incoming) -> Joining:
    """The plate that Filamentry made for the STL gets a project."""
    shape = one_part().model_copy(update={"plates": ()})
    model_id = incoming.new_model("sleeve.stl", shape)
    page = incoming.one("sleeve.3mf", one_part())

    return Joining(model_id, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


def _a_second_part(incoming: Incoming) -> Joining:
    """The first part of the model gets its name because of it."""
    model_id = _sleeve(incoming)
    page = incoming.one("set.3mf", kit(sleeve="shape-sleeve", lid="s-lid"))
    page = incoming.say(page, belongs_to={"kind": "new_revision", "model_id": model_id})
    lid = {"object_keys": ["lid"], "role": "new_part", "name": "Lid"}

    return Joining(model_id, incoming.say(page, shapes=[lid]))


def _a_note(incoming: Incoming) -> Joining:
    model_id = _sleeve(incoming)
    page = incoming.one("sleeve.pdf")

    return Joining(model_id, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


WAYS: dict[str, Callable[[Incoming], Joining]] = {
    "a ticked .gcode (B9)": _a_ticked_gcode,
    "a new plate (B32.33)": _a_new_plate,
    "a new revision (B11)": _a_new_revision,
    "the same shape (B98)": _the_same_shape,
    "the project again (B33)": _the_project_again,
    "a known project with its sliced file (B84)": _a_known_project_with_its_sliced_file,
    "a project for a plain STL (B82)": _a_project_for_a_plain_stl,
    "a second part (B86)": _a_second_part,
    "a side file (B88)": _a_note,
}


@pytest.mark.parametrize("way", WAYS)
def test_undo_gives_the_model_back_as_it_was(incoming: Incoming, way: str) -> None:
    joining = WAYS[way](incoming)
    before = _everything(incoming)
    plates = incoming.plates(joining.model_id)
    added = incoming.added(joining.page)

    assert added["model_id"] == joining.model_id
    assert added["undo_until"] is not None
    assert _everything(incoming) != before

    undone = _take_back(incoming, joining.page["id"])
    assert undone.status_code == 200, undone.text
    after = _everything(incoming)

    for table, rows in before.items():
        assert after[table] == rows, table

    shown = incoming.plates(joining.model_id)
    assert {n: (one["total_grams"], one["state"], one["project"]) for n, one in shown.items()} == {
        n: (one["total_grams"], one["state"], one["project"]) for n, one in plates.items()
    }

    # It waits with its answers, and the bytes stayed: adding it again does the same.
    page = undone.json()
    assert page["draft"]["belongs_to"] == joining.page["draft"]["belongs_to"]
    assert page["review"]["outcome_key"] == joining.page["review"]["outcome_key"]
    # A second press changes nothing.
    assert _take_back(incoming, page["id"]).status_code == 200
    assert incoming.added(page)["model_id"] == joining.model_id


def _entries(incoming: Incoming, model_id: str) -> dict[str, dict[str, Any]]:
    """The newest ones about the model, by their ID."""
    answer = incoming.client.get("/api/v1/activity", params={"item_id": model_id, "limit": 50})
    assert answer.status_code == 200, answer.text

    return {one["id"]: one for one in answer.json()["items"]}


@pytest.mark.parametrize("way", WAYS)
def test_what_was_put_back_cannot_be_undone_once_more_from_the_history(
    incoming: Incoming, way: str
) -> None:
    joining = WAYS[way](incoming)
    before = _entries(incoming, joining.model_id)
    incoming.added(joining.page)
    assert _take_back(incoming, joining.page["id"]).status_code == 200
    of_the_file = [
        one for key, one in _entries(incoming, joining.model_id).items() if key not in before
    ]

    assert "import.taken_back" in [one["action"] for one in of_the_file]
    assert [one["action"] for one in of_the_file if one["undo"]["availability"] == "possible"] == []


# --- Refused --------------------------------------------------------------------------------------


def _type_figures(incoming: Incoming, model_id: str) -> None:
    [first, *_] = incoming.plates(model_id).values()
    typed = incoming.client.post(
        f"{API}/plates/{first['plate_id']}/estimates",
        json={"channels": [{"channel": 1, "grams": "3"}], "duration_s": 60},
        headers=incoming.key(),
    )
    assert typed.status_code == 201, typed.text


def _save_a_link(incoming: Incoming, model_id: str) -> None:
    saved = incoming.client.post(
        f"/api/v1/library/models/{model_id}/sources",
        json={"url": "https://example.invalid/sleeve"},
        headers=incoming.key(),
    )
    assert saved.status_code < 300, saved.text


@pytest.mark.parametrize("change", [_type_figures, _save_a_link])
def test_undo_is_refused_once_the_model_was_changed(
    incoming: Incoming, change: Callable[[Incoming, str], None]
) -> None:
    joining = _a_new_revision(incoming)
    incoming.added(joining.page)
    change(incoming, joining.model_id)
    before = _everything(incoming)
    refused = _take_back(incoming, joining.page["id"])

    assert (refused.status_code, refused.json()["code"]) == (409, "changed_since_added")
    assert _everything(incoming) == before


def test_looking_at_the_model_is_no_change(incoming: Incoming) -> None:
    joining = _a_new_revision(incoming)
    incoming.added(joining.page)
    model_url = f"/api/v1/library/models/{joining.model_id}"
    assert incoming.client.get(model_url).status_code == 200
    incoming.client.post(f"{model_url}/opened", headers=incoming.key())
    incoming.plates(joining.model_id)

    assert _take_back(incoming, joining.page["id"]).status_code == 200


def test_the_undo_ends_after_a_while(incoming: Incoming) -> None:
    joining = _a_new_revision(incoming)
    incoming.added(joining.page)
    assert incoming.record(joining.page["id"]).added_before is not None

    with unit_of_work(incoming.factory) as session:
        session.execute(
            update(ImportRecord)
            .where(ImportRecord.id == UUID(joining.page["id"]))
            .values(added_at=utc_now() - timedelta(minutes=1))
        )

    discarding.clean_up(incoming.factory)
    assert incoming.record(joining.page["id"]).added_before is None
    late = _take_back(incoming, joining.page["id"])
    assert (late.status_code, late.json()["code"]) == (409, "cannot_be_undone")


# --- A print of it --------------------------------------------------------------------------------


def _print(incoming: Incoming, plate_id: str, status: str = "started") -> None:
    logged = incoming.client.post(
        "/api/v1/printer/attempts",
        json={
            "plate_id": plate_id,
            "status": status,
            "started_at": (utc_now() - timedelta(minutes=5)).isoformat(),
        },
        headers=incoming.key(),
    )
    assert logged.status_code == 201, logged.text


def _refused(incoming: Incoming, import_id: str) -> str | None:
    """The reason that ``catalogue`` gives, if it was the one."""
    refused = _take_back(incoming, import_id)
    assert (refused.status_code, refused.json()["code"]) == (409, "changed_since_added")
    reason: str | None = refused.json()["context"].get("reason")

    return reason


def test_a_new_model_that_is_printing_stays(incoming: Incoming) -> None:
    page = incoming.one("sleeve.3mf", one_part())
    model_id = incoming.added(page)["model_id"]
    _print(incoming, incoming.plates(model_id)["1"]["plate_id"])

    assert _refused(incoming, page["id"]) == "printing_now"
    assert incoming.library_rows()["library_models"] == 1


def test_a_print_only_stands_in_the_way_of_what_the_file_added(incoming: Incoming) -> None:
    """The print of a plate that stays doesn't care."""
    joining = _a_new_plate(incoming)
    incoming.added(joining.page)
    plates = incoming.plates(joining.model_id)
    _print(incoming, plates["1"]["plate_id"])
    assert _take_back(incoming, joining.page["id"]).status_code == 200

    page = incoming.get(joining.page["id"])
    incoming.added(page)
    _print(incoming, incoming.plates(joining.model_id)["2"]["plate_id"])
    assert _refused(incoming, page["id"]) == "printing_now"


def test_a_revision_of_the_file_that_is_printing_stays(incoming: Incoming) -> None:
    joining = _a_new_revision(incoming)
    [revision_id] = incoming.added(joining.page)["revision_ids"]

    with unit_of_work(incoming.factory) as session:
        printing = NewAttempt(AttemptState.RUNNING, revision_id=UUID(revision_id))
        attempts.log(session, OWNER, printing)

    assert _refused(incoming, joining.page["id"]) == "printing_now"


def test_a_print_that_is_over_only_stands_in_the_way_of_what_the_file_added(
    incoming: Incoming,
) -> None:
    joining = _a_new_plate(incoming)
    incoming.added(joining.page)
    _print(incoming, incoming.plates(joining.model_id)["1"]["plate_id"], "finished")
    assert _take_back(incoming, joining.page["id"]).status_code == 200

    page = incoming.get(joining.page["id"])
    incoming.added(page)
    _print(incoming, incoming.plates(joining.model_id)["2"]["plate_id"], "finished")
    assert _refused(incoming, page["id"]) is None


def test_a_print_that_is_being_linked_is_waited_for(incoming: Incoming) -> None:
    joining = _a_new_plate(incoming)
    incoming.added(joining.page)
    plate_id = UUID(incoming.plates(joining.model_id)["2"]["plate_id"])

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(incoming.factory) as printing:
            library.lock_models_of_prints(printing, model_ids=[UUID(joining.model_id)])
            attempts.log(printing, OWNER, NewAttempt(AttemptState.RUNNING, plate_id=plate_id))
            undoing = pool.submit(_refused, incoming, joining.page["id"])
            wait_until_blocked(incoming.factory)

        assert undoing.result(timeout=30) == "printing_now"


# --- The planning list ----------------------------------------------------------------------------


def _plan(
    session: Session, model_id: str, *, plate_id: str | None = None, revision_id: str | None = None
) -> None:
    """An open project, as "Add to plan" makes it."""
    project = ProjectRow(model_id=UUID(model_id), sets=1)
    session.add(project)
    session.flush()

    if plate_id is not None:
        session.add(
            ProjectPlateRow(project_id=project.id, plate_id=UUID(plate_id), copies=1, position=0)
        )

    if revision_id is not None:
        [part] = library.parts_of(session, UUID(model_id))
        session.add(
            ProjectPartRow(
                project_id=project.id,
                part_id=part.part_id,
                revision_id=UUID(revision_id),
                needed=1,
                kind=part.kind,
            )
        )


@pytest.mark.parametrize(("number", "is_refused"), [("1", False), ("2", True)])
def test_a_planned_plate_of_the_file_stays(
    incoming: Incoming, number: str, is_refused: bool
) -> None:
    joining = _a_new_plate(incoming)
    incoming.added(joining.page)

    with unit_of_work(incoming.factory) as session:
        plate_id = incoming.plates(joining.model_id)[number]["plate_id"]
        _plan(session, joining.model_id, plate_id=plate_id)

    before = _everything(incoming)

    if is_refused:
        assert _refused(incoming, joining.page["id"]) == "planned"
        assert _everything(incoming) == before
    else:
        assert _take_back(incoming, joining.page["id"]).status_code == 200


def test_a_planned_revision_of_the_file_stays(incoming: Incoming) -> None:
    joining = _a_new_revision(incoming)
    [revision_id] = incoming.added(joining.page)["revision_ids"]

    with unit_of_work(incoming.factory) as session:
        _plan(session, joining.model_id, revision_id=revision_id)

    assert _refused(incoming, joining.page["id"]) == "planned"


@pytest.mark.parametrize("is_planned_before", [True, False])
def test_a_print_planned_with_the_figures_of_the_file_stays(
    incoming: Incoming, is_planned_before: bool
) -> None:
    """The plate was there. What was planned before the file came goes on as it was."""
    joining = _a_ticked_gcode(incoming)
    [known] = incoming.plates(joining.model_id).values()

    def plan() -> None:
        with unit_of_work(incoming.factory) as session:
            _plan(session, joining.model_id, plate_id=known["plate_id"])
            project_id = session.scalars(select(ProjectRow.id)).one()
            run = RunRow(
                project_id=project_id,
                plate_id=UUID(known["plate_id"]),
                copy_number=1,
                is_demo=False,
            )
            session.add(run)

    if is_planned_before:
        plan()

    incoming.added(joining.page)

    if is_planned_before:
        assert _take_back(incoming, joining.page["id"]).status_code == 200
        return

    plan()
    before = _everything(incoming)
    assert _refused(incoming, joining.page["id"]) == "planned"
    assert _everything(incoming) == before


def test_a_new_model_that_is_just_being_planned_stays(incoming: Incoming) -> None:
    page = incoming.one("sleeve.3mf", one_part())
    model_id = incoming.added(page)["model_id"]

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(incoming.factory) as planning:
            # As ``planner.add_item`` starts.
            library.lock_models_of_prints(planning, model_ids=[UUID(model_id)])
            _plan(planning, model_id)
            undoing = pool.submit(_refused, incoming, page["id"])
            wait_until_blocked(incoming.factory)

        assert undoing.result(timeout=30) == "planned"

    assert incoming.library_rows()["library_models"] == 1


# --- Other things that hang on a new model --------------------------------------------------------


def _decline_a_name(session: Session, model_id: UUID) -> None:
    session.add(DeclinedName(model_id=model_id, key="tube"))


def _name_a_filament(session: Session, model_id: UUID) -> None:
    session.add(ModelFilament(model_id=model_id, position=9, material="PLA"))


def _print_it_with_another_model(session: Session, model_id: UUID) -> None:
    other = library.create_model(session, OWNER, NewModel("Hook"))
    [part] = library.parts_of(session, model_id)
    assert part.best_revision is not None
    contents = (PlateContent(part.best_revision.revision_id, 1),)
    manual.create_plate(session, OWNER, NewPlate(other.model_id, "Both", contents))


@pytest.mark.parametrize(
    "change", [_decline_a_name, _name_a_filament, _print_it_with_another_model]
)
def test_a_new_model_with_something_of_the_owner_stays(
    incoming: Incoming, change: Callable[[Session, UUID], None]
) -> None:
    page = incoming.one("sleeve.3mf", one_part())
    model_id = incoming.added(page)["model_id"]

    with unit_of_work(incoming.factory) as session:
        change(session, UUID(model_id))

    before = _everything(incoming)
    assert _refused(incoming, page["id"]) is None
    assert _everything(incoming) == before


def _upload_to_model(incoming: Incoming, model_id: str) -> Any:
    """From the page of the model, with the bytes of a file that is known already."""
    return incoming.client.post(
        f"{API}/uploads",
        data={"target": "model", "model_id": model_id},
        files={"files": ("cap-again.3mf", incoming.contents["cap.3mf"])},
        headers=incoming.key(),
    )


def test_a_new_model_stays_while_another_file_was_sent_to_it(incoming: Incoming) -> None:
    """That file waits for "Keep both" or "Cancel", so nothing of the model shows it yet."""
    incoming.one("cap.3mf", one_part("cap"))
    page = incoming.one("sleeve.3mf", one_part())
    model_id = incoming.added(page)["model_id"]
    sent = _upload_to_model(incoming, model_id)
    assert sent.status_code == 201, sent.text
    other_id = sent.json()["records"][0]["id"]
    other = incoming.record(other_id)
    assert (other.status, other.model_id) == ("duplicate", None)

    assert _refused(incoming, page["id"]) is None
    assert incoming.record(other_id) is not None
    assert incoming.library_rows()["library_models"] == 1


def test_a_file_sent_to_a_model_that_is_being_taken_back_is_refused(incoming: Incoming) -> None:
    """Never accepted and then thrown away together with the model."""
    incoming.one("cap.3mf", one_part("cap"))
    page = incoming.one("sleeve.3mf", one_part())
    model_id = incoming.added(page)["model_id"]

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(incoming.factory) as undoing:
            removal.take_back_file(undoing, OWNER, UUID(page["id"]))
            sending = pool.submit(_upload_to_model, incoming, model_id)
            wait_until_blocked(incoming.factory)

        sent = sending.result(timeout=30)

    assert sent.status_code == 404, sent.text


@pytest.mark.parametrize("status", ["started", "finished"])
def test_a_print_logged_while_the_file_is_taken_back_is_not_lost_silently(
    incoming: Incoming, status: str
) -> None:
    """Its plate goes at that moment: the print is kept, or whoever logs it hears that it isn't."""
    joining = _a_new_plate(incoming)
    incoming.added(joining.page)
    plate_id = incoming.plates(joining.model_id)["2"]["plate_id"]
    body = {
        "plate_id": plate_id,
        "status": status,
        "started_at": (utc_now() - timedelta(minutes=5)).isoformat(),
    }

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(incoming.factory) as undoing:
            removal.take_back_file(undoing, OWNER, UUID(joining.page["id"]))
            logging = pool.submit(
                incoming.client.post,
                "/api/v1/printer/attempts",
                json=body,
                headers=incoming.key(),
            )
            # It waits for the undo, or it is done before that is stored.
            wait([logging], timeout=3)

        logged = logging.result(timeout=30)

    with incoming.factory() as session:
        kept = len(session.scalars(select(Attempt)).all())

    assert logged.status_code in (201, 404, 409), logged.text
    assert kept == (1 if logged.status_code == 201 else 0)


# --- The files that went with it ------------------------------------------------------------------


@pytest.mark.parametrize("is_new_model", [True, False])
def test_a_file_that_was_left_out_is_beside_the_import_again(
    incoming: Incoming, is_new_model: bool
) -> None:
    model_id = None if is_new_model else _sleeve(incoming)
    ids = incoming.drop({"sleeve-b.3mf": one_part("shape-b"), "photo.txt": None})
    page = incoming.get(ids[0])
    assert [one["id"] for one in page["goes_with"]] == [ids[1]]

    belongs = {"kind": "new_model" if is_new_model else "new_revision", "model_id": model_id}
    page = incoming.say(page, belongs_to=belongs, left_out_files=[ids[1]])
    incoming.added(page)
    alone = incoming.record(ids[1])
    assert (alone.goes_with_id, alone.kept_apart, alone.status) == (None, True, "ready")

    undone = _take_back(incoming, page["id"])
    assert undone.status_code == 200, undone.text
    assert [one["id"] for one in undone.json()["goes_with"]] == [ids[1]]
    together = incoming.record(ids[1])
    assert (str(together.goes_with_id), together.kept_apart) == (ids[0], False)


def test_a_file_that_was_left_out_and_discarded_stays_away(incoming: Incoming) -> None:
    ids = incoming.drop({"sleeve.3mf": one_part(), "photo.txt": None})
    page = incoming.say(incoming.get(ids[0]), left_out_files=[ids[1]])
    incoming.added(page)
    incoming.client.post(f"{API}/files/discard", json={"ids": [ids[1]]}, headers=incoming.key())
    undone = _take_back(incoming, page["id"])

    assert (undone.status_code, undone.json()["goes_with"]) == (200, [])


# --- The same press twice -------------------------------------------------------------------------


@pytest.mark.parametrize("way", [_a_new_revision, _a_note])
def test_undo_twice_with_the_same_key_is_one_undo(
    incoming: Incoming, way: Callable[[Incoming], Joining]
) -> None:
    joining = way(incoming)
    incoming.added(joining.page)
    url = f"{API}/files/{joining.page['id']}/take-back"
    key = incoming.key()
    first = incoming.client.post(url, headers=key)
    assert first.status_code == 200, first.text

    # Added again in between: the repeat answers for the undo that was, and takes nothing back.
    incoming.added(first.json())
    after = _everything(incoming)
    again = incoming.client.post(url, headers=key)

    assert again.status_code == 200, again.text
    assert again.json()["status"] == "added"
    assert _everything(incoming) == after
    actions = [one["action"] for one in _entries(incoming, joining.model_id).values()]
    assert actions.count("import.taken_back") == 1


# --- The list -------------------------------------------------------------------------------------


def test_undo_brings_a_row_back_that_was_taken_out_of_the_list(incoming: Incoming) -> None:
    page = incoming.one("comb.3mf", one_part())
    incoming.added(page)
    incoming.client.post(f"{API}/files/discard", json={"ids": [page["id"]]}, headers=incoming.key())
    assert incoming.client.get(f"{API}/files").json()["total"] == 0
    undone = _take_back(incoming, page["id"])

    assert (undone.status_code, undone.json()["status"]) == (200, "ready")
    assert incoming.client.get(f"{API}/files").json()["total"] == 1
