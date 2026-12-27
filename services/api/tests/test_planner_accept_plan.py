"""Accepting a plan: everything in one step or nothing, and never a gram twice."""

from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal
from importlib.util import find_spec
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, EstimateState
from filamentry.planner import draft, plan_store, preferences, removing
from filamentry.planner.accepting import accept as accepting
from filamentry.planner.accepting import turn_down
from filamentry.planner.accepting.extra_wanted import extra_wanted
from filamentry.planner.builds import pieces
from filamentry.planner.models import ProjectPlateRow, RunRow
from filamentry.planner.plan_contracts import (
    AcceptedPlan,
    DraftKind,
    NewPlan,
    NightSwitches,
    PlanRefusal,
    PlanState,
)
from filamentry.planner.problem import basis
from filamentry.planner.schemas_calculate import PrintedBeforeQuestion
from filamentry.planner.schemas_draft import PinChange
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from tests.planner_scene import BY_NUMBER, PlannerScene
from tests.test_planner_accept_support import (
    DESIGN,
    NOTHING,
    Desk,
    check_grams,
    draft_fields,
    new_desk,
    plan_entries,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def desk(session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[Desk]:
    made = new_desk(session, monkeypatch)
    yield made
    check_grams(session, made.scene.spools)


def weigh(scene: PlannerScene, spool: str, net_g: int) -> None:
    spools.record_reading(
        scene.session, OWNER, scene.spools[spool], NewReading(rough_net_g=Decimal(net_g))
    )


def state_of(session: Session, plan_id: UUID) -> PlanState:
    plan = plan_store.read_plan(session, plan_id)
    assert plan is not None

    return plan.state


# --- Accepting ------------------------------------------------------------------------------------


def test_c3_accepting_reserves_everything_at_once_and_twice_is_one_version(desk: Desk) -> None:
    plan_id = desk.propose()
    assert desk.reserved() == NOTHING

    first = desk.accept(plan_id)
    second = desk.accept(plan_id)

    assert desk.reserved() == DESIGN
    assert (first.number, float(first.reserved_g), first.spools) == (1, 1209, 5)
    assert (first.was_accepted, second.was_accepted) == (False, True)
    assert (second.number, float(second.reserved_g), second.spools) == (1, 1209, 5)
    # D9, criterion 52: one entry.
    [entry] = plan_entries(desk.session)
    assert entry.id == first.event_id
    assert entry.undo.availability == "possible"
    assert {item.name for item in entry.items if item.kind == "spool"} == set(DESIGN)
    assert "Reserved 1,209 g" in entry.summary


def test_a_new_plan_takes_the_place_of_the_old_one_in_one_step(desk: Desk) -> None:
    first = desk.accept()
    plan = desk.without("06")
    second = desk.accept(desk.propose(plan))

    assert second.number == 2
    assert desk.reserved() == {**DESIGN, "Black B": 0}
    assert state_of(desk.session, first.plan_id) is PlanState.REPLACED
    assert "Reserved 1,209 g to 1,059 g" in plan_entries(desk.session)[0].summary


def test_a_plan_with_nothing_to_print_cannot_be_accepted(desk: Desk) -> None:
    plan_id = desk.propose(desk.changed(lambda run: replace(run, had_started=True)))

    with pytest.raises(ConflictError) as refused:
        desk.accept(plan_id)

    assert refused.value.code == PlanRefusal.NOTHING_PLANNED


# --- Something changed since ----------------------------------------------------------------------


def test_c22_a_weight_saved_since_refuses_and_saves_nothing(desk: Desk) -> None:
    """Also of a spool that the plan doesn't use: more on it could have given another plan."""
    plan_id = desk.propose(desk.without("06"))
    weigh(desk.scene, "Black B", 400)

    with pytest.raises(ConflictError) as refused:
        desk.accept(plan_id)

    assert refused.value.code == PlanRefusal.PLAN_CHANGED
    assert refused.value.context["changed"] == ["weight"]
    assert desk.reserved() == NOTHING
    assert state_of(desk.session, plan_id) is PlanState.PROPOSAL


def test_a_weight_saved_after_the_comparison_refuses_too(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stock number of every spool is compared again under its lock."""
    plan_id = desk.propose(desk.without("06"))
    store = pieces.printed_before

    def weigh_halfway(session: Session, project_ids: list[UUID]) -> list[PrintedBeforeQuestion]:
        weigh(desk.scene, "Black B", 400)

        return store(session, project_ids)

    monkeypatch.setattr(pieces, "printed_before", weigh_halfway)

    with pytest.raises(ConflictError) as refused:
        desk.accept(plan_id)

    assert (refused.value.code, refused.value.context["changed"]) == ("plan_changed", ["weight"])
    assert desk.reserved() == NOTHING


def test_c44_a_pin_set_since_refuses_and_stays_in_the_draft(desk: Desk) -> None:
    plan_id = desk.propose()
    pin = PinChange(kind=DraftKind.PIN, run_id=desk.run("06"), place=3)
    draft.change_draft(desk.session, [pin])

    with pytest.raises(ConflictError) as refused:
        desk.accept(plan_id)

    assert refused.value.code == PlanRefusal.DRAFT_CHANGED
    assert desk.reserved() == NOTHING
    assert len(draft_fields(desk.session)) == 1


def test_another_plan_accepted_since_refuses(desk: Desk) -> None:
    plan_id = desk.propose()
    plan = plan_store.read_plan(desk.session, plan_id)
    assert plan is not None
    # The other device made its own from the same facts, and was first.
    first = desk.accept(desk.propose())

    with pytest.raises(ConflictError) as refused:
        accepting.accept(desk.session, OWNER, plan_id, seen_basis=plan.basis.fingerprint)

    assert refused.value.code == PlanRefusal.ACCEPTED_ELSEWHERE
    assert plan_store.accepted_plan(desk.session).plan_id == first.plan_id  # type: ignore[union-attr]


def test_a_page_that_showed_something_else_is_refused(desk: Desk) -> None:
    plan_id = desk.propose()

    with pytest.raises(ConflictError) as refused:
        accepting.accept(desk.session, OWNER, plan_id, seen_basis="another one")

    assert refused.value.code == PlanRefusal.PLAN_CHANGED


# --- Spools in use --------------------------------------------------------------------------------


def test_a_kept_plate_with_a_lower_estimate_can_be_accepted_on_a_spool_in_use(desk: Desk) -> None:
    desk.accept()
    desk.scene.start_label()
    desk.accept(desk.propose(desk.with_reserve("01", "15.7", "20")))

    assert desk.reserved() == {**DESIGN, "Black A": 167}
    assert desk.scene.amounts("Black A")[2] == 0


def test_c45_a_higher_estimate_never_gets_grams_on_a_spool_in_use(desk: Desk) -> None:
    desk.accept()
    desk.scene.start_label()

    with pytest.raises(ConflictError) as refused:
        desk.accept(desk.propose(desk.with_reserve("01", "22.5", "28")))

    assert refused.value.code == "not_enough_filament"
    assert desk.reserved() == DESIGN


# --- Which figures --------------------------------------------------------------------------------


def test_an_old_estimate_is_kept_and_never_newly_reserved(desk: Desk) -> None:
    old = desk.with_reserve("06", "135.23", "150", estimate_state=EstimateState.OLD)

    with pytest.raises(ConflictError) as refused:
        desk.accept(desk.propose(old))

    assert refused.value.context["changed"] == ["estimate"]

    desk.accept()
    # Now 06 has its spool already.
    assert desk.accept(desk.propose(old)).number == 2


def test_the_repeat_after_a_fit_check_may_have_an_old_estimate(desk: Desk) -> None:
    repeat = desk.with_reserve(
        "06", "135.23", "150", estimate_state=EstimateState.OLD, is_placeholder=True
    )

    assert desk.accept(desk.propose(repeat)).reserved_g == 1209


def test_c59_new_figures_that_ask_more_are_kept_from_others(desk: Desk) -> None:
    desk.accept()
    assert extra_wanted(desk.session) == ()
    channel = ChannelRequirement(1, "PETG", "Black", None, Decimal("146.4"))
    imports.set_manual_estimate(
        desk.session,
        OWNER,
        desk.scene.plates["06"],
        channels=[channel],
        total_grams=Decimal("146.4"),
        duration_s=BY_NUMBER["06"].duration_s,
    )

    [extra] = extra_wanted(desk.session)
    assert (extra.run_id, extra.spool_id) == (desk.run("06"), desk.scene.spools["Black B"])
    # 146.4 g asks 162 g, and 150 g is reserved. The reservation itself doesn't change.
    assert extra.extra_g == 12
    assert desk.reserved() == DESIGN


# --- What goes with it ----------------------------------------------------------------------------


def test_accepting_stores_the_draft_and_empties_it(desk: Desk) -> None:
    desk.leave_out("06")
    desk.accept(desk.propose(desk.without("06")))

    assert desk.session.get_one(RunRow, desk.run("06")).is_left_out
    assert draft_fields(desk.session) == {}


def test_a_plan_of_quieter_nights_saves_its_switches(desk: Desk) -> None:
    switches = NightSwitches(False, True, (desk.scene.plates["04"],))
    desk.accept(desk.propose(night_switches=switches))
    settings = preferences.get_preferences(desk.session)

    assert (settings.prints_may_run_overnight, settings.avoid_night_ends) == (False, True)
    assert overnight(desk, "04") == "always"


def overnight(desk: Desk, number: str) -> str:
    desk.session.expire_all()
    [plate] = desk.session.query(ProjectPlateRow).filter_by(plate_id=desk.scene.plates[number])

    return plate.overnight


def test_older_pieces_are_asked_about_before_the_first_build(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert desk.scene.project_id is not None
    question = PrintedBeforeQuestion(
        project_id=desk.scene.project_id,
        project_name="NAS enclosure",
        revision_id=uuid4(),
        part_name="Frame",
        revision_label="1",
        is_in_use=True,
        pieces=1,
    )
    monkeypatch.setattr(pieces, "printed_before", lambda session, project_ids: [question])

    with pytest.raises(ConflictError) as refused:
        desk.accept()

    assert refused.value.code == PlanRefusal.PIECES_NOT_ANSWERED
    assert desk.reserved() == NOTHING


# --- Without a proposal ---------------------------------------------------------------------------


def test_accept_change_makes_and_accepts_the_plan_and_leaves_an_open_proposal(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk.accept()
    open_id = desk.propose()
    waiting = plan_store.read_plan(desk.session, open_id)
    assert waiting is not None
    offered = replace(desk.without("06"), basis=waiting.basis)

    def plan_of_offer(session: Session, offer: str) -> NewPlan:
        return offered

    monkeypatch.setattr(accepting, "plan_of_offer", plan_of_offer)
    accepted = accepting.accept_change(desk.session, OWNER, "the offer")

    assert (accepted.number, float(accepted.reserved_g)) == (2, 1059)
    assert state_of(desk.session, open_id) is PlanState.PROPOSAL

    with pytest.raises(ConflictError):
        desk.accept(open_id)


def accept_offer(desk: Desk, monkeypatch: pytest.MonkeyPatch, plan: NewPlan) -> AcceptedPlan:
    offered = replace(plan, basis=basis.basis_now(desk.session))
    monkeypatch.setattr(accepting, "plan_of_offer", lambda session, offer: offered)

    return accepting.accept_change(desk.session, OWNER, "the offer")


def test_nothing_is_reserved_for_a_print_without_a_record(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing could free it again. The plan has a copy that isn't in its draft."""
    plan = desk.added(desk.without("06"), "01", "Black B", copy_number=2)

    with pytest.raises(ConflictError) as refused:
        accept_offer(desk, monkeypatch, plan)

    assert refused.value.code == PlanRefusal.PLAN_CHANGED
    assert refused.value.context["changed"] == ["project"]
    assert desk.reserved() == NOTHING


# Only while that part isn't here. Once it is, this fails until apply() makes the call.
@pytest.mark.xfail(
    find_spec("filamentry.planner.problem.added_prints") is None,
    strict=True,
    raises=ConflictError,
    reason="plan-accept issue 1: apply() has to call add_missing_prints of plan-calculate",
)
def test_a_new_second_try_is_freed_when_the_plan_is_removed(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = desk.added(desk.without("06"), "06", "Black B", try_number=2)
    accepted = accept_offer(desk, monkeypatch, plan)
    assert desk.reserved() == DESIGN

    removing.remove_plan(desk.session, OWNER, accepted.plan_id)
    assert desk.reserved() == NOTHING


# --- Keep my plan ---------------------------------------------------------------------------------


def test_a_plan_that_was_turned_down_can_still_be_accepted(desk: Desk) -> None:
    first = desk.accept()
    plan_id = desk.propose(desk.without("06"))
    plan = plan_store.read_plan(desk.session, plan_id)
    assert plan is not None

    for _ in range(2):
        turn_down.turn_down(desk.session, OWNER, plan_id, seen_basis=plan.basis.fingerprint)

    assert state_of(desk.session, plan_id) is PlanState.TURNED_DOWN
    assert state_of(desk.session, first.plan_id) is PlanState.ACCEPTED
    assert desk.reserved() == DESIGN
    assert [entry.action for entry in plan_entries(desk.session)][:2] == [
        "plan.turned_down",
        "plan.accepted",
    ]
    assert desk.accept(plan_id).number == 2


def test_without_a_plan_there_is_nothing_to_keep(desk: Desk) -> None:
    plan_id = desk.propose()
    plan = plan_store.read_plan(desk.session, plan_id)
    assert plan is not None

    with pytest.raises(ConflictError) as refused:
        turn_down.turn_down(desk.session, OWNER, plan_id, seen_basis=plan.basis.fingerprint)

    assert refused.value.code == PlanRefusal.NO_ACCEPTED_PLAN


def test_the_route_answers_a_repeat_with_the_first_answer(desk: Desk, client: TestClient) -> None:
    plan_id = desk.propose()
    plan = plan_store.read_plan(desk.session, plan_id)
    assert plan is not None
    desk.session.commit()
    address = f"/api/v1/planner/proposals/{plan_id}/accept"
    key = {"Idempotency-Key": str(uuid4())}
    body = {"basis": plan.basis.fingerprint}

    first = client.post(address, json=body, headers=key)
    again = client.post(address, json=body, headers=key)
    other = client.post(address, json=body)

    assert first.status_code == 200
    assert again.json() == first.json()
    assert (other.json()["was_accepted"], other.json()["event_id"]) == (True, None)
    assert Decimal(first.json()["reserved_g"]) == 1209
