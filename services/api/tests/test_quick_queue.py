"""One wish survives missing files, duplicate taps and later planner edits."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ChangedElsewhereError, ConflictError, InvalidInputError
from filamentry.core.quick_contracts import QueueCreate, QueueItem, QueuePatch
from filamentry.imports import service as imports
from filamentry.imports.contracts import NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewPart, NewRevision, PartKind
from filamentry.planner import add_models
from filamentry.planner.builds import adding, draft_rows, following, undoing
from filamentry.planner.models import ProjectPartRow, RunRow
from filamentry.planner.plan_contracts import DraftKind
from filamentry.planner.queue import service
from filamentry.planner.schemas_builds import AddModelsFilter, NewProject
from filamentry.planner.schemas_draft import CopiesChange, PartsChange
from filamentry.spools.contracts import ReservationState
from tests.test_planner_builds_pieces import finish_all
from tests.test_planner_builds_support import PartsScene, enclosure_with_parts
from tests.test_planner_items import BLACK, new_shop
from tests.test_planner_stopping import reserve, states_of

pytestmark = pytest.mark.postgres
QUEUE = "/api/v1/planner/queue"


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> PartsScene:
    return enclosure_with_parts(session, monkeypatch)


def patch(session: Session, item: QueueItem, operation: str) -> QueueItem:
    request = QueuePatch.model_validate({"version": item.version, "operation": operation})

    return service.change(session, item.item_id, request)


def test_twelve_plates_and_one_missing_part(scene: PartsScene) -> None:
    session = scene.session
    lid = library.add_part(session, OWNER, NewPart(scene.model_id, "Lid"))
    foot = library.add_part(session, OWNER, NewPart(scene.model_id, "Foot"))
    revision = library.add_revision(session, OWNER, NewRevision(foot, "1"))
    imports.create_plate(
        session,
        OWNER,
        NewPlate(scene.model_id, "Foot", (PlateContent(revision, 1),), duration_s=60),
    )
    preview = add_models.models_to_add(
        session, search="", chosen=AddModelsFilter.ALL, limit=24, offset=0
    )
    assert next(row.plates for row in preview.items if row.model_id == scene.model_id) == 12
    item = service.add(session, QueueCreate(model_id=scene.model_id))

    assert len(set(item.run_ids)) == len(item.run_ids) == 12
    assert item.missing_part_ids == [lid]
    assert item.project_id is not None
    assert scene.plates["12"] not in {session.get_one(RunRow, run).plate_id for run in item.run_ids}
    assert not scene.progress(item.project_id).is_complete

    lid_revision = library.add_revision(session, OWNER, NewRevision(lid, "1"))
    imports.create_plate(
        session, OWNER, NewPlate(scene.model_id, "Lid", (PlateContent(lid_revision, 1),))
    )
    service.refresh_waiting(session)
    service.refresh_waiting(session)
    filled = service.add(session, QueueCreate(model_id=scene.model_id))
    assert filled.item_id == item.item_id and not filled.missing_part_ids
    assert len(filled.run_ids) == 13 and set(item.run_ids) < set(filled.run_ids)


def test_file_later_materializes_once_and_keeps_revision(session: Session) -> None:
    model = library.create_model(session, OWNER, NewModel("Handle"))
    request = QueueCreate(model_id=model.model_id)
    waiting = service.add(session, request)
    assert waiting.project_id is None and not waiting.run_ids
    assert waiting.state == "waiting" and waiting.missing_part_ids == [model.part_id]
    assert waiting.reasons

    revision = library.add_revision(session, OWNER, NewRevision(model.part_id, "1"))
    imports.create_plate(
        session,
        OWNER,
        NewPlate(model.model_id, "Handle", (PlateContent(revision, 1),), duration_s=120),
    )
    service.refresh_waiting(session)
    service.refresh_waiting(session)
    [now] = service.list_items(session)
    assert now.item_id == waiting.item_id and len(now.run_ids) == 1
    assert service.add(session, request).run_ids == now.run_ids
    other = library.add_revision(session, OWNER, NewRevision(model.part_id, "2"))
    following.revision_in_use(session, model.part_id, other)
    assert session.scalar(select(ProjectPartRow.revision_id)) == revision


def test_repeated_taps_another_set_and_undo(scene: PartsScene) -> None:
    session = scene.session
    request = QueueCreate(model_id=scene.model_id, priority="next")
    first = service.add(session, request)
    assert service.add(session, request).run_ids == first.run_ids
    assert first.project_id and scene.project(first.project_id).sets == 1
    extra = service.add(session, QueueCreate(model_id=scene.model_id, mode="another_set"))
    assert extra.project_id != first.project_id and extra.undo
    undoing.undo(session, OWNER, extra.undo.id)
    assert [row.item_id for row in service.list_items(session)].count(first.item_id) == 1
    assert extra.item_id not in {row.item_id for row in service.list_items(session)}


def test_copies_priority_skip_remove_resume_and_stale_device(scene: PartsScene) -> None:
    session = scene.session
    initial = service.add(session, QueueCreate(model_id=scene.model_id))
    more = patch(session, initial, "increment")
    assert len(more.run_ids) == 20
    assert set(initial.run_ids) <= set(more.run_ids)
    with pytest.raises(ChangedElsewhereError):
        patch(session, initial, "increment")
    fewer = patch(session, more, "decrement")
    assert fewer.run_ids == initial.run_ids
    with pytest.raises(ConflictError, match="Remove"):
        patch(session, fewer, "decrement")
    skipped = patch(session, fewer, "skip")
    assert skipped.state == "skipped" and skipped.run_ids == initial.run_ids
    front = patch(session, skipped, "next")
    assert service.list_items(session)[0].item_id == front.item_id
    removed = patch(session, front, "remove")
    assert removed.state == "removed"
    assert patch(session, removed, "resume").run_ids == initial.run_ids


def test_explicit_target_and_started_copy_stay_put(scene: PartsScene) -> None:
    session = scene.session
    request = QueueCreate(model_id=scene.model_id, plate_id=scene.plates["04"], sets=2)
    item = service.add(session, request)
    assert item.project_id and len(item.run_ids) == 2
    scene.print_plate("04", item.project_id, copy=2)
    fewer = patch(session, item, "decrement")
    assert fewer.run_ids == [item.run_ids[1]]
    assert fewer.undo
    undoing.undo(session, OWNER, fewer.undo.id)
    assert service.add(session, request).run_ids == item.run_ids

    with pytest.raises(InvalidInputError) as refused:
        service.add(session, QueueCreate(model_id=scene.model_id, part_id=uuid4()))
    assert refused.value.context["issues"][0]["field"] == "part_id"


def test_over_limit_is_kept(session: Session) -> None:
    model = library.create_model(session, OWNER, NewModel("Tiles"))
    item = service.add(session, QueueCreate(model_id=model.model_id, sets=100))
    assert item.state == "waiting" and "99" in item.reasons[0]
    assert patch(session, item, "decrement").item_id == item.item_id


def test_nine_builds_and_a_wish(scene: PartsScene) -> None:
    for _ in range(9):
        scene.build(another=True)

    item = service.add(scene.session, QueueCreate(model_id=scene.model_id, mode="another_set"))
    assert item.project_id is None and "9" in item.reasons[0]


def test_two_devices_and_lost_answer(scene: PartsScene, client: TestClient) -> None:
    scene.print_plate("04")
    first = service.add(scene.session, QueueCreate(model_id=scene.model_id))
    second = service.add(scene.session, QueueCreate(model_id=scene.model_id, mode="another_set"))
    assert first.project_id and second.project_id
    assert scene.progress(first.project_id).pieces_ready == 0
    scene.session.commit()

    def take(item: QueueItem) -> int:
        response = client.patch(
            f"{QUEUE}/{item.item_id}",
            headers={"Idempotency-Key": str(uuid4())},
            json={"version": item.version, "operation": "reuse_pieces"},
        )
        status = response.status_code
        assert isinstance(status, int)
        return status

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(take, (first, second))) == [200, 409]

    headers = {"Idempotency-Key": str(uuid4())}
    body = {"model_id": str(scene.model_id), "mode": "another_set"}
    added = client.post(QUEUE, headers=headers, json=body)
    assert added.status_code == 200
    assert client.post(QUEUE, headers=headers, json=body).json() == added.json()
    assert client.post(QUEUE, headers=headers, json={**body, "sets": 2}).status_code == 409


def test_queue_reads_past_two_hundred(session: Session) -> None:
    ids: set[UUID] = set()
    for number in range(201):
        model = library.create_model(session, OWNER, NewModel(f"Clip {number}"))
        ids.add(service.add(session, QueueCreate(model_id=model.model_id)).item_id)

    assert {row.item_id for row in service.list_items(session)} == ids


def test_decrement_releases_only_dropped_hold_and_undo_restores_it(session: Session) -> None:
    shop = new_shop(session)
    shop.plate(BLACK)
    spool = shop.spool("Guard black")
    initial = service.add(session, QueueCreate(model_id=shop.model_id, sets=2))
    first, last = initial.run_ids
    reserve(shop, first, spool, 29)
    reserve(shop, last, spool, 29)
    fewer = patch(session, initial, "decrement")
    assert fewer.run_ids == [first]
    assert states_of(shop, first) == [ReservationState.HELD]
    assert states_of(shop, last) == [ReservationState.RELEASED]
    assert fewer.undo
    undoing.undo(session, OWNER, fewer.undo.id)
    assert states_of(shop, last).count(ReservationState.HELD) == 1
    assert states_of(shop, first) == [ReservationState.HELD]


def test_a_partial_plate_is_not_a_complete_build(scene: PartsScene) -> None:
    item = service.add(
        scene.session, QueueCreate(model_id=scene.model_id, plate_id=scene.plates["03"])
    )
    assert item.project_id
    scene.print_plate("03", item.project_id, good={"Drive rail": 1})
    assert not scene.progress(item.project_id).is_complete


def test_reuse_requires_the_physical_pieces_still_offered(scene: PartsScene) -> None:
    scene.print_plate("04")
    item = service.add(scene.session, QueueCreate(model_id=scene.model_id))
    assert item.project_id
    stale = QueuePatch(version=item.version, operation="reuse_pieces", piece_ids=[uuid4()])
    with pytest.raises(ConflictError, match="no longer free"):
        service.change(scene.session, item.item_id, stale)
    stale_count = QueuePatch(version=item.version, operation="reuse_pieces", basis="old")
    with pytest.raises(ConflictError, match="free pieces changed"):
        service.change(scene.session, item.item_id, stale_count)
    used = patch(scene.session, item, "reuse_pieces")
    assert used.undo and scene.progress(item.project_id).pieces_ready == 1
    undoing.undo(scene.session, OWNER, used.undo.id)
    assert scene.progress(item.project_id).pieces_ready == 0


def test_undo_a_resize_that_made_a_waiting_build_executable(session: Session) -> None:
    shop = new_shop(session)
    shop.plate(BLACK)
    waiting = service.add(session, QueueCreate(model_id=shop.model_id, sets=100))
    available = patch(session, waiting, "decrement")
    assert len(available.run_ids) == 99 and available.undo
    reversed_change = undoing.undo(session, OWNER, available.undo.id)
    [now] = service.list_items(session)
    assert now.item_id == waiting.item_id and now.project_id is None and not now.run_ids
    assert now.version > available.version and "100" in now.reasons[0]
    assert reversed_change.event_id
    undoing.undo(session, OWNER, reversed_change.event_id)
    [again] = service.list_items(session)
    assert again.run_ids == available.run_ids


def test_plate_and_part_shortcuts_reuse_the_existing_copy(scene: PartsScene) -> None:
    session = scene.session
    model = service.add(session, QueueCreate(model_id=scene.model_id))
    for request in (
        QueueCreate(model_id=scene.model_id, part_id=scene.parts["Frame"]),
        QueueCreate(model_id=scene.model_id, revision_id=scene.revisions["Frame"]),
        QueueCreate(model_id=scene.model_id, plate_id=scene.plates["04"]),
    ):
        assert service.add(session, request).run_ids == model.run_ids

    for request in (
        QueueCreate(model_id=scene.model_id, revision_id=uuid4()),
        QueueCreate(model_id=scene.model_id, plate_id=uuid4()),
        QueueCreate(
            model_id=scene.model_id,
            revision_id=scene.revisions["Frame"],
            plate_id=scene.plates["05"],
        ),
    ):
        with pytest.raises(InvalidInputError):
            service.add(session, request)


@pytest.mark.parametrize("shortcut", ["part", "revision", "plate"])
def test_print_next_reuses_a_shortcut_for_the_whole_model(session: Session, shortcut: str) -> None:
    shop = new_shop(session)
    plate = shop.plate(BLACK)
    target = {"part": shop.part_id, "revision": shop.revision_id, "plate": plate}[shortcut]
    first = service.add(
        session, QueueCreate.model_validate({"model_id": shop.model_id, f"{shortcut}_id": target})
    )
    again = service.add(session, QueueCreate(model_id=shop.model_id, priority="next"))
    assert first.item_id == again.item_id and first.run_ids == again.run_ids
    assert len(service.list_items(session)) == 1


def test_a_partial_shortcut_does_not_replace_a_whole_model(scene: PartsScene) -> None:
    first = service.add(
        scene.session, QueueCreate(model_id=scene.model_id, part_id=scene.parts["Frame"])
    )
    whole = service.add(scene.session, QueueCreate(model_id=scene.model_id, priority="next"))
    assert first.item_id != whole.item_id
    assert len(whole.run_ids) == 11


def test_putting_back_the_same_build_does_not_block_its_next_undo(session: Session) -> None:
    shop = new_shop(session)
    shop.plate(BLACK)
    first = service.add(session, QueueCreate(model_id=shop.model_id))
    assert first.undo
    removed = undoing.undo(session, OWNER, first.undo.id)
    assert removed.event_id and not service.list_items(session)
    returned = undoing.undo(session, OWNER, removed.event_id)
    assert returned.event_id and service.list_items(session)[0].run_ids == first.run_ids
    undoing.undo(session, OWNER, returned.event_id)
    assert not service.list_items(session)


@pytest.mark.parametrize(("extend", "hold"), [(True, False), (True, True), (False, True)])
def test_undo_creation_keeps_later_detailed_copies_and_holds(
    session: Session, extend: bool, hold: bool
) -> None:
    shop = new_shop(session)
    shop.plate(BLACK)
    spool = shop.spool("Guard black")
    item = service.add(session, QueueCreate(model_id=shop.model_id))
    assert item.undo
    if extend:
        added = adding.add_projects(
            session, OWNER, [NewProject(model_id=shop.model_id, printed_before=[])]
        )
        assert added.project_ids == [item.item_id]
    [extended] = service.list_items(session)
    assert len(extended.run_ids) == (2 if extend else 1)
    last = extended.run_ids[-1]
    if hold:
        reserve(shop, last, spool, 29)
    with pytest.raises(ConflictError, match="build changed"):
        undoing.undo(session, OWNER, item.undo.id)
    assert service.list_items(session) == [extended]
    assert states_of(shop, last) == ([ReservationState.HELD] if hold else [])


def test_reuse_never_acknowledges_a_different_explicit_quantity(session: Session) -> None:
    shop = new_shop(session)
    shop.plate(BLACK)
    first = service.add(session, QueueCreate(model_id=shop.model_id))
    with pytest.raises(ConflictError) as refused:
        service.add(session, QueueCreate(model_id=shop.model_id, sets=3))
    assert refused.value.code == "queue_sets"
    assert refused.value.context["issues"][0]["field"] == "sets"
    [kept] = service.list_items(session)
    assert kept.run_ids == first.run_ids
    three = service.add(session, QueueCreate(model_id=shop.model_id, sets=3, mode="another_set"))
    assert len(three.run_ids) == 3 and three.item_id != first.item_id
    assert (
        service.add(session, QueueCreate(model_id=shop.model_id, sets=3)).run_ids == three.run_ids
    )


def test_draft_totals_follow_the_actual_set_and_plate_changes_and_undo(scene: PartsScene) -> None:
    session = scene.session
    first = service.add(session, QueueCreate(model_id=scene.model_id))
    project = first.item_id
    copies = CopiesChange(
        kind=DraftKind.COPIES, project_id=project, plate_id=scene.plates["04"], copies=3
    )
    parts = PartsChange(kind=DraftKind.PARTS, project_id=project, sets=3, parts=scene.choices())
    draft_rows.write(session, [copies, parts])
    version = draft_rows.bump(session)

    def totals() -> tuple[int, int]:
        entries = [one.change for one in draft_rows.read_all(session)]
        return (
            next(one.copies for one in entries if isinstance(one, CopiesChange)),
            next(one.sets for one in entries if isinstance(one, PartsChange)),
        )

    more = patch(session, first, "increment")
    assert more.undo and totals() == (4, 4)
    assert draft_rows.version_of(session) > version
    reverse = undoing.undo(session, OWNER, more.undo.id)
    assert reverse.event_id and totals() == (3, 3)
    undoing.undo(session, OWNER, reverse.event_id)
    assert totals() == (4, 4)
    latest = next(row for row in service.list_items(session) if row.item_id == project)
    fewer = patch(session, latest, "decrement")
    assert fewer.undo and totals() == (3, 3)
    undoing.undo(session, OWNER, fewer.undo.id)
    assert totals() == (4, 4)


def test_draft_limit_never_silently_truncates_a_quantity(session: Session) -> None:
    shop = new_shop(session)
    plate = shop.plate(BLACK)
    first = service.add(session, QueueCreate(model_id=shop.model_id))
    draft = CopiesChange(kind=DraftKind.COPIES, project_id=first.item_id, plate_id=plate, copies=99)
    draft_rows.write(session, [draft])
    with pytest.raises(ConflictError, match="draft"):
        patch(session, first, "increment")
    assert draft_rows.read_all(session)[0].change == draft
    assert service.list_items(session)[0].run_ids == first.run_ids


def test_alternative_plate_is_not_added_to_preview_or_filament_check(session: Session) -> None:
    shop = new_shop(session)
    shop.spool("Black guard")
    fast = shop.plate(BLACK, duration_s=600)
    shop.plate(("PETG", "Black", "900"), duration_s=1800)
    library.add_part(
        session,
        OWNER,
        NewPart(shop.model_id, "Optional", kind=PartKind.OPTIONAL, first_part_name="Guard"),
    )
    preview = add_models.models_to_add(
        session, search="", chosen=AddModelsFilter.FITS_FILAMENT, limit=24, offset=0
    )
    row = next(one for one in preview.items if one.model_id == shop.model_id)
    assert (row.plates, row.grams, row.duration_s) == (1, Decimal("12.50"), 600)
    item = service.add(session, QueueCreate(model_id=shop.model_id))
    assert [session.get_one(RunRow, run).plate_id for run in item.run_ids] == [fast]
    refreshed = add_models.models_to_add(
        session, search="", chosen=AddModelsFilter.FITS_FILAMENT, limit=24, offset=0
    )
    queued = next(one for one in refreshed.items if one.model_id == shop.model_id)
    assert queued.is_in_plan and (queued.plates, queued.grams) == (1, Decimal("12.50"))


@pytest.mark.parametrize("archive", [True, False])
def test_missing_part_edit_finishes_the_build_and_undo_reopens_it(
    scene: PartsScene, archive: bool
) -> None:
    session = scene.session
    part = library.add_part(session, OWNER, NewPart(scene.model_id, "Missing lid"))
    item = service.add(session, QueueCreate(model_id=scene.model_id))
    assert item.missing_part_ids == [part]
    finish_all(scene, item.item_id)
    assert scene.project(item.item_id).state == "open"
    edit = uuid4()
    if archive:
        library.update_part(session, OWNER, part, archived=True)
    else:
        library.update_part(session, OWNER, part, kind=PartKind.OPTIONAL)
    following.part_edited(session, scene.model_id, part, edit_id=edit)
    assert scene.project(item.item_id).state == "finished"
    library.update_part(session, OWNER, part, archived=False, kind=PartKind.NEEDED)
    following.part_edited(session, scene.model_id, part, edit_id=uuid4(), undoes_id=edit)
    reopened = next(row for row in service.list_items(session) if row.item_id == item.item_id)
    assert reopened.item_id == item.item_id and reopened.missing_part_ids == [part]
    assert reopened.run_ids == item.run_ids


def test_waiting_wish_does_not_restore_a_removed_part_when_a_file_arrives(session: Session) -> None:
    model = library.create_model(session, OWNER, NewModel("Handle"))
    lid = library.add_part(session, OWNER, NewPart(model.model_id, "Lid", first_part_name="Grip"))
    waiting = service.add(session, QueueCreate(model_id=model.model_id))
    assert set(waiting.missing_part_ids) == {model.part_id, lid}
    library.update_part(session, OWNER, lid, archived=True)
    following.part_edited(session, model.model_id, lid)
    assert service.list_items(session)[0].missing_part_ids == [model.part_id]
    revision = library.add_revision(session, OWNER, NewRevision(model.part_id, "1"))
    imports.create_plate(
        session, OWNER, NewPlate(model.model_id, "Handle", (PlateContent(revision, 1),))
    )
    service.refresh_waiting(session)
    [now] = service.list_items(session)
    assert now.project_id == waiting.item_id and not now.missing_part_ids
