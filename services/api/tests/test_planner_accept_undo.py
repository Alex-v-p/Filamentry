"""Undo after accepting, putting it back, removing the plan and stopping a project."""

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import undo_requests
from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.core.undo import UndoRegistry
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement
from filamentry.planner import draft, plan_store, plan_undoing, preferences, removing
from filamentry.planner.accepting import finishing
from filamentry.planner.accepting.undo import (
    is_about_a_plan,
    preview_undo_accepting,
    undo_accepting,
)
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import (
    AcceptedPlan,
    DraftKind,
    NewPlan,
    NightSwitches,
    PlanState,
    StoredPlan,
)
from filamentry.planner.schemas_draft import PinChange, field_of
from filamentry.printer.contracts import OwnerResult
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from tests.planner_scene import BY_NUMBER, MAIN_PLATES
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


def undo(desk: Desk, accepted: AcceptedPlan) -> UUID:
    assert accepted.event_id is not None
    done = undo_accepting(desk.session, OWNER, accepted.event_id)
    assert done.event_id is not None

    return done.event_id


def refused_undo(desk: Desk, accepted: AcceptedPlan) -> str:
    with pytest.raises(ConflictError) as refused:
        undo(desk, accepted)

    assert refused.value.code == "cannot_be_undone"

    return str(refused.value.context["reason"])


def plan_in(desk: Desk, plan_id: UUID) -> StoredPlan:
    plan = plan_store.read_plan(desk.session, plan_id)
    assert plan is not None

    return plan


# --- Undo -----------------------------------------------------------------------------------------


def test_c33_undo_opens_the_proposal_again_with_the_draft(desk: Desk) -> None:
    """D9, criterion 48: it frees the 1,209 g."""
    desk.leave_out("06")
    choices = draft_fields(desk.session)
    first = desk.accept(desk.propose(desk.without("06")))
    assert draft_fields(desk.session) == {}
    undo(desk, first)

    assert desk.reserved() == NOTHING
    assert draft_fields(desk.session) == choices
    assert plan_store.accepted_plan(desk.session) is None
    assert plan_in(desk, first.plan_id).state is PlanState.UNDONE

    proposal = plan_store.open_proposal(desk.session)
    assert proposal is not None
    # Nothing changed meanwhile, so it can be accepted. The number isn't used again.
    assert desk.accept(proposal.plan_id).number == 2


def test_undo_brings_back_the_plan_before_with_its_reservations_and_rules(desk: Desk) -> None:
    first = desk.accept()
    switches = NightSwitches(False, True)
    second = desk.accept(desk.propose(desk.without("06"), night_switches=switches))
    assert second.event_id is not None

    preview = preview_undo_accepting(desk.session, second.event_id)
    assert (preview.event_id, desk.reserved()["Black B"]) == (None, 0)
    assert preview.detail == "Reserved 1,059 g to 1,209 g."

    undo(desk, second)

    assert desk.reserved() == DESIGN
    assert plan_in(desk, first.plan_id).state is PlanState.ACCEPTED
    assert plan_store.open_proposal(desk.session) is None
    settings = preferences.get_preferences(desk.session)
    assert (settings.prints_may_run_overnight, settings.avoid_night_ends) == (True, False)
    assert plan_entries(desk.session)[0].summary.startswith("Undid the plan for NAS enclosure")


def test_undo_leaves_the_pins_of_the_plan_before_out_of_the_draft(desk: Desk) -> None:
    """The second plan took the pin over. It is no change of the owner since the first one."""
    pin = PinChange(kind=DraftKind.PIN, run_id=desk.run("06"), place=3)
    draft.change_draft(desk.session, [pin])
    first = desk.accept()
    pins = plan_in(desk, first.plan_id).draft
    assert list(pins) == [field_of(pin)]

    desk.leave_out("01")
    choices = draft_fields(desk.session)
    second = desk.accept(desk.propose(desk.without("01"), taken_over=pins))
    undo(desk, second)

    assert draft_fields(desk.session) == choices
    assert plan_in(desk, first.plan_id).draft == pins


def test_the_history_undoes_a_plan_and_puts_it_back(desk: Desk) -> None:
    accepted = desk.accept()
    assert accepted.event_id is not None
    registry = UndoRegistry()
    plan_undoing.register(registry)

    preview = undo_requests.preview_undo(desk.session, registry, accepted.event_id)
    assert preview.facts["detail"] == "Reserved 1,209 g to 0 g."
    assert desk.reserved() == DESIGN

    undone = undo_requests.undo_entry(desk.session, registry, OWNER, accepted.event_id)
    assert desk.reserved() == NOTHING

    assert undone.event_id is not None
    undo_requests.undo_entry(desk.session, registry, OWNER, undone.event_id)
    assert desk.reserved() == DESIGN


def test_undo_puts_grams_back_on_a_spool_that_was_in_use_all_along(desk: Desk) -> None:
    """The label printed already when the plan was accepted, and nothing changed since."""
    desk.accept()
    desk.scene.start_label()
    second = desk.accept(desk.propose(desk.without("01")))
    assert desk.reserved()["Black A"] == 147

    undo(desk, second)
    assert desk.reserved() == DESIGN


def test_undo_is_too_late_once_a_spool_came_in_use(desk: Desk) -> None:
    desk.accept()
    second = desk.accept(desk.propose(desk.without("01")))
    desk.scene.start_label()

    assert refused_undo(desk, second) == "spool_in_use"
    assert desk.reserved()["Black A"] == 147


def test_undo_is_too_late_once_a_print_of_it_started(desk: Desk) -> None:
    first = desk.accept()
    desk.scene.set_clock("2026-01-15 20:00")
    desk.scene.start("01")

    assert refused_undo(desk, first) == "print_started"


def test_undo_is_too_late_after_a_weight_or_another_plan(desk: Desk) -> None:
    first = desk.accept()
    second = desk.accept(desk.propose(desk.without("06")))
    assert refused_undo(desk, first) == "changed_since"

    spool = desk.scene.spools["Black D"]
    spools.record_reading(desk.session, OWNER, spool, NewReading(rough_net_g=Decimal(200)))
    # The history says so itself, with the reason that weighings give everywhere.
    assert refused_undo(desk, second) == "newer_weighing"


def test_undoing_the_undo_accepts_it_again_under_its_own_number(desk: Desk) -> None:
    first = desk.accept()
    second = desk.accept(desk.propose(desk.without("06")))
    undone = undo(desk, second)
    assert is_about_a_plan(desk.session, undone)

    back = undo_accepting(desk.session, OWNER, undone)

    assert desk.reserved()["Black B"] == 0
    assert plan_in(desk, first.plan_id).state is PlanState.REPLACED
    accepted = plan_store.accepted_plan(desk.session)
    assert accepted is not None
    assert (accepted.plan_id, accepted.number) == (second.plan_id, 2)

    assert back.event_id is not None
    undo_accepting(desk.session, OWNER, back.event_id)
    assert desk.reserved() == DESIGN


def with_copies(desk: Desk, copies: int) -> NewPlan:
    """The plan with this many times plate 01. The others are on Black B, where 06 leaves room."""
    plan = desk.without("06")

    for number in range(2, copies + 1):
        plan = desk.added(plan, "01", "Black B", copy_number=number)

    return plan


def accept_copies(desk: Desk, copies: int) -> AcceptedPlan:
    desk.choose_copies("01", copies)

    return desk.accept(desk.propose(with_copies(desk, copies)))


def prints_of_01(desk: Desk) -> set[UUID]:
    desk.session.flush()
    plate_id = desk.scene.plates["01"]

    return set(desk.session.scalars(select(RunRow.id).where(RunRow.plate_id == plate_id)))


def test_undo_brings_back_the_copies_that_the_plan_took_away(desk: Desk) -> None:
    accept_copies(desk, 3)
    before = (desk.reserved(), prints_of_01(desk))
    assert (desk.reserved()["Black B"], len(prints_of_01(desk))) == (54, 3)

    second = accept_copies(desk, 1)
    assert (desk.reserved()["Black B"], len(prints_of_01(desk))) == (0, 1)
    assert second.event_id is not None
    preview = preview_undo_accepting(desk.session, second.event_id)
    assert preview.detail == "Reserved 1,059 g to 1,113 g."
    assert len(prints_of_01(desk)) == 1

    undo(desk, second)
    assert (desk.reserved(), prints_of_01(desk)) == before


def test_undo_frees_the_copies_that_the_plan_added_and_they_can_come_back(desk: Desk) -> None:
    desk.accept(desk.propose(desk.without("06")))
    second = accept_copies(desk, 3)
    added = prints_of_01(desk)
    undone = undo(desk, second)
    assert (desk.reserved()["Black B"], len(prints_of_01(desk))) == (0, 1)

    back = undo_accepting(desk.session, OWNER, undone)
    assert (desk.reserved()["Black B"], prints_of_01(desk)) == (54, added)

    assert back.event_id is not None
    undo_accepting(desk.session, OWNER, back.event_id)
    assert (desk.reserved()["Black B"], len(prints_of_01(desk))) == (0, 1)


def test_a_refused_undo_leaves_the_draft_and_the_prints_alone(desk: Desk) -> None:
    desk.choose_copies("01", 2)
    plan = desk.added(desk.without("06", "05"), "01", "Black A", copy_number=2)
    desk.accept(desk.propose(plan))
    desk.choose_copies("01", 1)
    second = desk.accept(desk.propose(desk.without("06", "05")))
    desk.scene.start_label()

    # The second copy would get its grams on Black A again.
    assert refused_undo(desk, second) == "spool_in_use"
    assert (draft_fields(desk.session), len(prints_of_01(desk))) == ({}, 1)


def test_a_plan_with_other_figures_by_now_cannot_be_put_back(desk: Desk) -> None:
    """It would newly reserve an old estimate."""
    accepted = desk.accept()
    undone = undo(desk, accepted)
    imports.set_manual_estimate(
        desk.session,
        OWNER,
        desk.scene.plates["06"],
        channels=[ChannelRequirement(1, "PETG", "Black", None, Decimal(60))],
        total_grams=Decimal(60),
        duration_s=BY_NUMBER["06"].duration_s,
    )

    assert refused_putting_back(desk, undone) == "changed_since"
    assert desk.reserved() == NOTHING


def test_a_plan_whose_first_start_has_passed_cannot_be_put_back(desk: Desk) -> None:
    accepted = desk.accept()
    undone = undo(desk, accepted)
    desk.scene.set_clock("2026-01-17 12:00")

    assert refused_putting_back(desk, undone) == "changed_since"
    assert desk.reserved() == NOTHING


def refused_putting_back(desk: Desk, undone: UUID) -> str:
    with pytest.raises(ConflictError) as refused:
        undo_accepting(desk.session, OWNER, undone)

    assert refused.value.code == "cannot_be_undone"

    return str(refused.value.context["reason"])


# --- Removing the plan ----------------------------------------------------------------------------


def test_removing_the_plan_frees_nothing_on_spools_in_use(desk: Desk) -> None:
    """D5, K27.7 at Thursday 18:16: 470 g on Black B, C and D."""
    accepted = desk.accept()
    desk.scene.set_clock("2026-01-15 18:16")
    desk.scene.start_label()
    preview = removing.preview_removal(desk.session)

    assert (int(preview.freed_g), int(preview.kept_g)) == (470, 0)
    assert [one.spool.label for one in preview.freed] == ["Black B", "Black C", "Black D"]
    assert {one.label for one in preview.still_in_use} == {"Black A", "White"}

    done = removing.remove_plan(desk.session, OWNER, accepted.plan_id)

    assert (int(done.freed_g), done.has_open_project) == (470, True)
    assert desk.reserved() == NOTHING
    assert [int(desk.scene.amounts(name)[2] or 0) for name in ("Black A", "Black B")] == [0, 158]
    assert "Cancelled the plan for NAS enclosure" in plan_entries(desk.session)[0].summary


def on_saturday_evening(desk: Desk) -> AcceptedPlan:
    accepted = desk.accept()
    desk.scene.set_clock("2026-01-17 19:00")

    for number in ("01", "02", "10"):
        desk.scene.finish(number)

    desk.scene.end("04")
    desk.scene.start("03")

    return accepted


def test_c27_on_saturday_removing_the_plan_frees_602_g_and_keeps_363(desk: Desk) -> None:
    accepted = on_saturday_evening(desk)
    preview = removing.preview_removal(desk.session)

    assert (int(preview.freed_g), int(preview.kept_g)) == (602, 363)
    assert preview.kept_for == ["Frame", "First rail pair"]

    removing.remove_plan(desk.session, OWNER, accepted.plan_id)
    assert desk.reserved() == {**NOTHING, "White": 363}


def test_c27_stopping_the_project_does_the_same_and_ends_the_plan(desk: Desk) -> None:
    accepted = on_saturday_evening(desk)
    plan_store.lock_planner(desk.session)
    removing.take_out_of_plan(desk.session, OWNER, list(desk.scene.runs.values()))

    assert desk.reserved() == {**NOTHING, "White": 363}
    assert plan_store.accepted_plan(desk.session) is None
    assert plan_in(desk, accepted.plan_id).state is PlanState.FINISHED


def test_a_plan_with_something_left_goes_on_and_loses_its_undo(desk: Desk) -> None:
    accepted = desk.accept()
    plan_store.lock_planner(desk.session)
    removing.take_out_of_plan(desk.session, OWNER, [desk.run("06")])
    plan = plan_store.accepted_plan(desk.session)

    assert plan is not None
    assert desk.run("06") not in {run.run_id for run in plan.runs}
    assert desk.reserved() == {**DESIGN, "Black B": 0}
    assert refused_undo(desk, accepted) == "changed_since"


def test_a_plan_whose_project_was_stopped_cannot_come_back(desk: Desk) -> None:
    desk.accept()
    second = desk.accept(desk.propose(desk.without("06")))
    project = desk.session.get_one(ProjectRow, desk.scene.project_id)
    project.state, project.stopped_at = "stopped", utc_now()
    desk.session.flush()

    assert refused_undo(desk, second) == "changed_since"


# --- Finishing ------------------------------------------------------------------------------------


def finish_all(desk: Desk, *besides: str) -> None:
    desk.accept()
    desk.scene.set_clock("2026-01-20 19:00")

    for number in MAIN_PLATES:
        if number not in besides:
            desk.scene.finish(number)


def test_a_plan_is_finished_when_every_plate_is_good(desk: Desk) -> None:
    finish_all(desk, "06")
    assert not finishing.finish_if_done(desk.session, utc_now())

    desk.scene.finish("06")
    assert finishing.finish_if_done(desk.session, utc_now())

    assert plan_store.accepted_plan(desk.session) is None
    assert desk.reserved() == NOTHING
    assert "11 of 11 plates printed" in plan_entries(desk.session)[0].summary


def test_a_failed_plate_keeps_the_plan_open_until_it_is_left_out(desk: Desk) -> None:
    finish_all(desk, "06")
    desk.scene.finish("06", result=OwnerResult.FAILED, used_g="44")
    assert not finishing.finish_if_done(desk.session, utc_now())

    desk.session.get_one(RunRow, desk.run("06")).is_left_out = True
    desk.session.flush()
    assert finishing.finish_if_done(desk.session, utc_now() + timedelta(minutes=1))


def test_a_plan_made_again_after_removing_needs_a_new_calculation(desk: Desk) -> None:
    """Every plate of a removed plan is new (D5, "Already had")."""
    accepted = desk.accept()
    proposed = desk.propose()
    removing.remove_plan(desk.session, OWNER, accepted.plan_id)

    with pytest.raises(ConflictError) as refused:
        desk.accept(proposed)

    assert refused.value.code == "plan_changed"
