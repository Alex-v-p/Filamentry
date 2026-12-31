"""All imports, turned-down files, discarding and what is cleaned up (D5 to D10 of S2)."""

import threading
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import JobRegistry, Lane, enqueue, run_next_job
from filamentry.imports import checker, discarding, model_facts, pipeline
from filamentry.imports import jobs as import_jobs
from filamentry.imports.models import ImportRecord, TurnedDownFile
from filamentry.imports.parsing.types import ParseRefused
from filamentry.library import jobs as library_jobs
from filamentry.library import storage
from filamentry.library.models import StoredFile
from tests.test_imports_drafts_routes import a_project, a_sliced_3mf
from tests.test_imports_drafts_rules import gcode, one_part
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_support import channel

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres


def _list(incoming: Incoming, **query: Any) -> dict[str, Any]:
    answer = incoming.client.get(f"{API}/files", params=query)
    assert answer.status_code == 200, answer.text
    found: dict[str, Any] = answer.json()

    return found


def _post(incoming: Incoming, action: str, *ids: str) -> Any:
    return incoming.client.post(
        f"{API}/files/{action}", json={"ids": list(ids)}, headers=incoming.key()
    )


def _later(incoming: Incoming, import_id: str, **passed: float) -> None:
    """As if the import had been left alone for this long."""
    earlier = utc_now() - timedelta(**passed)

    with unit_of_work(incoming.factory) as session:
        record = session.get(ImportRecord, UUID(import_id))
        fields = {"updated_at": earlier}

        if record is not None and record.gone_at is not None:
            fields["gone_at"] = earlier

        session.execute(
            update(ImportRecord).where(ImportRecord.id == UUID(import_id)).values(**fields)
        )


def _remove_bytes(incoming: Incoming) -> None:
    registry = JobRegistry()
    library_jobs.register(registry)

    while run_next_job(incoming.factory, registry, Lane.BACKGROUND):
        pass


def _hash_of(incoming: Incoming, import_id: str) -> str:
    with incoming.factory() as session:
        record = session.get_one(ImportRecord, UUID(import_id))

        return session.get_one(StoredFile, record.stored_file_id).sha256


# --- Turned down ---


def test_good_and_bad_files_of_one_drop(incoming: Incoming) -> None:
    """Criterion 9: two ready, three kept but not read, two turned down and not stored."""
    drop = uuid4()

    for name in ("a.stl", "b.3mf"):
        incoming.send(name, one_part(f"shape-{name}"), drop=drop)

    for name, code in (
        ("c.stl", "damaged_mesh"),
        ("d.3mf", "password_protected"),
        ("e.3mf", "too_many_parts"),
    ):
        incoming.send(name, ParseRefused(code, "Not read."), drop=drop)

    stored = incoming.stored_files()
    refused = [
        incoming.send("setup.exe", content=b"MZ", drop=drop),
        incoming.send("empty.stl", content=b" ", drop=drop),
    ]
    incoming.read()

    assert incoming.stored_files() == stored
    assert [one.status_code for one in refused] == [201, 201]
    assert [(one.json()["status"], one.json()["reason_code"]) for one in refused] == [
        ("turned_down", "type_not_accepted"),
        ("turned_down", "cut_off_stl"),
    ]
    shown = _list(incoming)
    assert shown["counts"] == {
        "all": 7,
        "checking": 0,
        "needs_you": 5,
        "added": 0,
        "turned_down": 2,
    }
    by_name = {row["file_name"]: row for row in shown["items"]}
    assert [by_name[name]["status"] for name in ("a.stl", "b.3mf", "c.stl", "d.3mf")] == [
        "ready",
        "ready",
        "not_read",
        "not_read",
    ]
    # More than the limit: the number itself isn't known.
    assert (by_name["e.3mf"]["limit"], by_name["e.3mf"]["measured"]) == (10_000, None)


def test_the_same_refused_request_twice_is_one_row(incoming: Incoming) -> None:
    headers = incoming.key()
    drop = uuid4()

    for _ in range(2):
        incoming.send("setup.exe", content=b"MZ", drop=drop, headers=headers)

    assert _list(incoming)["counts"]["turned_down"] == 1


# --- The list ---


def test_filters_narrow_and_the_counts_follow_them(incoming: Incoming) -> None:
    added = incoming.one("comb_v2.3mf", one_part("s1"))
    incoming.added(added)
    incoming.one("Comb 100%.3mf", one_part("s2"))
    incoming.send("lamp.3mf", one_part("s3"))

    combs = _list(incoming, text="COMB")
    assert (combs["total"], combs["counts"]["checking"]) == (2, 0)
    assert _list(incoming, text="100%")["total"] == 1
    assert _list(incoming, text="b_v")["total"] == 1
    assert _list(incoming, status="added")["items"][0]["id"] == added["id"]
    assert _list(incoming, status="checking")["counts"]["all"] == 3
    assert _list(incoming, within="today")["total"] == 3
    assert _list(incoming, **{"from": "folder"})["total"] == 0
    assert _list(incoming)["waiting"] == 1
    names = [row["file_name"] for row in _list(incoming, sort="oldest", limit=2)["items"]]
    assert names == ["comb_v2.3mf", "Comb 100%.3mf"]


def test_a_pair_is_one_row_with_one_address(incoming: Incoming) -> None:
    first, second = incoming.drop(
        {
            "sleeve.stl": one_part().model_copy(update={"plates": ()}),
            "sleeve.gcode": gcode(channel("4")),
        }
    )
    shown = _list(incoming)

    assert shown["total"] == 1
    assert [one["file_name"] for one in shown["items"][0]["goes_with"]] == ["sleeve.gcode"]
    assert _list(incoming, text="gcode")["total"] == 1
    assert incoming.get(second)["id"] == first

    page = incoming.get(first)
    page = incoming.say(page, ticks=[page["review"]["plates"][0]["key"]])
    [only] = incoming.plates(incoming.added(page)["model_id"]).values()
    assert (only["total_grams"], only["state"]["state"]) == ("4", "current")


def test_the_list_counts_figures_from_the_matched_sliced_plates(incoming: Incoming) -> None:
    incoming.drop(
        {
            "rail.3mf": a_project("15", plates=2),
            "rail.gcode.3mf": a_sliced_3mf("15", grams="12.70"),
        }
    )

    [row] = _list(incoming)["items"]
    assert row["found"]["plates"] == 2
    assert row["found"]["plates_without_grams"] == 1
    assert row["found"]["known_grams"] == "12.7"


def test_a_duration_only_slice_keeps_the_projects_known_estimate(incoming: Incoming) -> None:
    sliced = a_sliced_3mf("15")
    duration_only = sliced.plates[0].model_copy(
        update={"channels": (), "total_grams": None, "duration_s": 7200}
    )
    incoming.drop(
        {
            "rail.3mf": a_project("15", grams="20"),
            "rail.gcode.3mf": sliced.model_copy(update={"plates": (duration_only,)}),
        }
    )

    [row] = _list(incoming)["items"]
    assert row["found"]["plates_without_grams"] == 0
    assert row["found"]["known_grams"] == "20"
    assert row["found"]["known_duration_s"] == 3600


def test_kept_apart_files_are_two_imports(incoming: Incoming) -> None:
    first, second = incoming.drop(
        {
            "sleeve.stl": one_part().model_copy(update={"plates": ()}),
            "sleeve.gcode": gcode(channel("4")),
        }
    )
    answer = incoming.client.post(f"{API}/files/{first}/keep-apart", headers=incoming.key())

    assert answer.json()["goes_with"] == []
    assert incoming.get(second)["id"] == second
    assert _list(incoming)["total"] == 2


def test_the_sign_of_life_of_the_checker(incoming: Incoming) -> None:
    assert _list(incoming)["checker_seen_at"] is None

    checker.sign_loop(incoming.factory)
    checker.sign_loop(incoming.factory)

    assert _list(incoming)["checker_seen_at"] is not None


# --- Discarding ---


def test_a_discarded_file_can_be_put_back_and_goes_after_that(incoming: Incoming) -> None:
    page = incoming.one("comb.3mf", one_part())
    sha256 = _hash_of(incoming, page["id"])
    assert _post(incoming, "discard", page["id"]).status_code == 200
    assert _list(incoming)["total"] == 0

    # The undo hasn't passed, so nothing is removed yet.
    discarding.clean_up(incoming.factory)
    assert _post(incoming, "put-back", page["id"]).status_code == 204
    assert incoming.get(page["id"])["status"] == "ready"

    _post(incoming, "discard", page["id"])
    _later(incoming, page["id"], minutes=1)
    discarding.clean_up(incoming.factory)
    assert incoming.stored_files() == 0
    # The row went first; the bytes go by the job.
    assert storage.original_path(sha256).exists()
    _remove_bytes(incoming)
    assert not storage.original_path(sha256).exists()

    late = _post(incoming, "put-back", page["id"])
    assert (late.status_code, late.json()["code"]) == (409, "too_late")


def test_bytes_that_something_else_uses_stay(incoming: Incoming) -> None:
    page = incoming.one("comb.3mf", one_part())
    incoming.added(page)
    copy = incoming.send("copy.3mf", content=incoming.contents["comb.3mf"]).json()
    incoming.read()
    _post(incoming, "discard", copy["id"])
    _later(incoming, copy["id"], minutes=1)
    discarding.clean_up(incoming.factory)
    _remove_bytes(incoming)

    assert incoming.stored_files() == 1
    assert storage.original_path(_hash_of(incoming, page["id"])).exists()


def test_a_file_added_again_while_its_bytes_are_removed_survives(incoming: Incoming) -> None:
    """Between the row and the bytes, and with two sessions at once."""
    page = incoming.one("comb.3mf", one_part())
    sha256 = _hash_of(incoming, page["id"])
    _post(incoming, "discard", page["id"])
    _later(incoming, page["id"], minutes=1)

    with unit_of_work(incoming.factory) as session:
        records = session.scalars(select(ImportRecord)).all()
        discarding.remove_records(session, records)
        # The upload waits for this transaction, and then stores a record of its own.
        answers: list[Any] = []
        upload = threading.Thread(
            target=lambda: answers.append(
                incoming.send("again.3mf", content=incoming.contents["comb.3mf"])
            )
        )
        upload.start()
        upload.join(timeout=1)
        assert upload.is_alive()

    upload.join(timeout=30)
    assert answers[0].status_code == 201
    _remove_bytes(incoming)

    assert storage.original_path(sha256).exists()
    assert incoming.stored_files() == 1


def test_discarding_a_file_that_is_read_throws_the_result_away(incoming: Incoming) -> None:
    sent = incoming.send("comb.3mf", one_part()).json()
    _post(incoming, "discard", sent["id"])
    incoming.read()

    assert incoming.record(sent["id"]).found is None
    assert incoming.library_rows()["library_models"] == 0

    _post(incoming, "put-back", sent["id"])
    incoming.read()
    assert incoming.get(sent["id"])["status"] == "ready"


def test_discarding_an_added_file_only_takes_the_row_away(incoming: Incoming) -> None:
    page = incoming.one("comb.3mf", one_part())
    incoming.added(page)
    _post(incoming, "discard", page["id"])
    _later(incoming, page["id"], days=1)
    discarding.clean_up(incoming.factory)

    assert _list(incoming)["total"] == 0
    assert incoming.library_rows()["library_models"] == 1
    assert incoming.stored_files() == 1


def test_what_waits_90_days_goes_and_added_rows_stay(incoming: Incoming) -> None:
    waiting = incoming.one("comb.3mf", one_part("s1"))
    recent = incoming.one("lamp.3mf", one_part("s2"))
    added = incoming.one("hook.3mf", one_part("s3"))
    incoming.added(added)
    incoming.send("setup.exe", content=b"MZ")
    _later(incoming, waiting["id"], days=91)
    _later(incoming, recent["id"], days=89)
    _later(incoming, added["id"], days=91)

    with unit_of_work(incoming.factory) as session:
        session.execute(update(TurnedDownFile).values(created_at=utc_now() - timedelta(days=91)))

    discarding.clean_up(incoming.factory)
    shown = {row["id"] for row in _list(incoming)["items"]}
    assert shown == {recent["id"], added["id"]}


# --- Replacing the file ---


def test_replacing_the_file_keeps_what_was_typed(incoming: Incoming) -> None:
    page = incoming.one("hinge.stl", ParseRefused("damaged_mesh", "Damaged."))
    page = incoming.say(page, tags=["door"])
    assert page["filled_in"]["name"] == "Hinge"
    url = f"{API}/uploads/files/{page['id']}/replacement"
    answer = incoming.send("door-hinge.3mf", one_part(), url=url)
    assert answer.status_code == 200, answer.text
    incoming.read()
    page = incoming.get(page["id"])

    assert (page["status"], page["filled_in"]["name"]) == ("ready", "Door hinge")
    assert page["draft"]["tags"] == ["door"]
    assert incoming.stored_files() == 2

    undone = incoming.client.post(
        f"{API}/files/{page['id']}/undo-replacement", headers=incoming.key()
    )
    assert undone.status_code == 200, undone.text
    incoming.read()
    assert incoming.get(page["id"])["file_name"] == "hinge.stl"


def test_the_first_file_goes_after_a_while(incoming: Incoming) -> None:
    page = incoming.one("hinge.stl", one_part("s1"))
    incoming.send("b.stl", one_part("s2"), url=f"{API}/uploads/files/{page['id']}/replacement")
    incoming.read()

    with unit_of_work(incoming.factory) as session:
        record = session.get_one(ImportRecord, UUID(page["id"]))
        earlier = utc_now() - timedelta(minutes=1)
        record.replaced_file = {**(record.replaced_file or {}), "at": earlier.isoformat()}

    discarding.clean_up(incoming.factory)
    assert incoming.stored_files() == 1


def test_only_a_gcode_can_be_added_to_a_review(incoming: Incoming) -> None:
    page = incoming.one("knob.stl", one_part().model_copy(update={"plates": ()}))
    url = f"{API}/uploads/files/{page['id']}/sliced"
    refused = incoming.send("other.stl", one_part("s2"), url=url)
    assert (refused.status_code, refused.json()["code"]) == (409, "only_gcode")

    assert incoming.send("whatever.gcode", gcode(channel("7")), url=url).status_code == 201
    incoming.read()
    page = incoming.get(page["id"])
    assert page["review"]["plates"][0]["after"]["total_grams"] == "7"


def test_a_waiting_import_is_no_model_being_added(incoming: Incoming) -> None:
    incoming.one("comb.3mf", one_part())

    with incoming.factory() as session:
        assert model_facts.watched_progress(session) is None


def test_a_read_that_is_delivered_twice_changes_nothing(incoming: Incoming) -> None:
    """A23: also when the owner discarded or added the file in between."""
    page = incoming.one("comb.3mf", one_part())
    model_id = incoming.added(page)["model_id"]
    registry = JobRegistry()
    import_jobs.register(registry)

    with unit_of_work(incoming.factory) as session:
        enqueue(session, pipeline.PARSE_JOB, {"record_id": page["id"], "is_again": False})

    assert run_next_job(incoming.factory, registry, Lane.PARSING)
    assert incoming.get(page["id"])["status"] == "added"
    assert incoming.library_rows()["library_models"] == 1
    assert str(incoming.record(page["id"]).model_id) == model_id


def test_two_devices_add_the_same_import_at_once(incoming: Incoming) -> None:
    page = incoming.one("comb.3mf", one_part())
    answers: list[Any] = []
    devices = [
        threading.Thread(target=lambda: answers.append(incoming.add(page))) for _ in range(2)
    ]

    for device in devices:
        device.start()

    for device in devices:
        device.join(timeout=60)

    assert sorted(one.status_code for one in answers) == [200, 409]
    assert incoming.library_rows()["library_models"] == 1
