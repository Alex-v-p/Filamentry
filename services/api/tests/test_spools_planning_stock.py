"""What a new plan may use of every spool, and that ``replace_reservations`` goes by the same."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.spools import service as spools
from filamentry.spools.planning_stock import PlanningStock, WhyNotNew
from tests.test_spools_shelf_support import (
    LABEL_USES,
    WEIGHED_DURING,
    Shelf,
    fill_shelf,
    free,
    from_slot,
    over,
    planned,
    running,
    spool,
    tell,
    weigh_scale,
)
from tests.test_spools_support import states, stock_of

pytestmark = pytest.mark.postgres


def stock_on(session: Session, spool_id: UUID, *replanned: UUID) -> PlanningStock:
    return spools.stock_for_plan(session, planned_runs=replanned)[spool_id]


def grams_on(session: Session, spool_id: UUID, *replanned: UUID) -> tuple[object, ...]:
    """For everything together, for new lines, and why nothing new goes there."""
    found = stock_on(session, spool_id, *replanned)

    return found.available_g, found.new_g, found.why_not_new


# --- What the planner reads -----------------------------------------------------------------------


def test_planning_again_gives_back_what_these_prints_hold(session: Session) -> None:
    shelf = fill_shelf(session)
    stock = stock_on(session, shelf.black_a, shelf.plate_01)

    # The rear sleeve isn't planned again, so its 147 g stay reserved.
    assert stock.available_g == 45
    assert (stock.new_g, stock.why_not_new) == (None, None)
    [held] = stock.held
    assert (held.planned_run_id, held.channel) == (shelf.plate_01, 1)
    assert held.grams == 27
    assert stock.revision == stock_of(session, shelf.black_a).stock_revision


def test_a_spool_in_use_keeps_its_lines_and_gives_nothing_new(session: Session) -> None:
    shelf = fill_shelf(session)
    tell(session, running(*LABEL_USES))
    both = (shelf.plate_01, shelf.rear_sleeve)

    assert grams_on(session, shelf.black_a, *both) == (192, 0, WhyNotNew.IN_USE)
    kept = stock_on(session, shelf.black_b, shelf.plate_06)
    assert kept.available_g == 158
    assert kept.new_g is None


def test_a_print_with_an_estimate_only_takes_that(session: Session) -> None:
    """D5, K24.32: 192 - 174 - 17 = 1 g."""
    shelf = fill_shelf(session)
    tell(session, running(from_slot(1, "12.7")))

    assert free(session, shelf.black_a).new_plates_g == 1
    assert grams_on(session, shelf.black_a, shelf.plate_01, shelf.rear_sleeve) == (175, 1, None)


def test_a_spool_without_an_amount_is_unknown_and_never_0(session: Session) -> None:
    unknown = spool(session, "Mystery", None)

    assert grams_on(session, unknown) == (None, 0, WhyNotNew.NOT_WEIGHED)


def test_weighed_while_a_plate_prints_the_other_plates_there_can_stay(session: Session) -> None:
    """D5, "A spool weighed while a plate of the plan prints from it"."""
    shelf = fill_shelf(session)
    print_id = tell(session, running(from_slot(1, "133.14"), run_id=shelf.rear_sleeve))
    weigh_scale(session, shelf.black_a, 290, WEIGHED_DURING, print_id=print_id)

    # 90 g is left, and nobody knows how much of the sleeve's 147 g still has to come off.
    assert grams_on(session, shelf.black_a, shelf.plate_01) == (90, 0, None)


def test_a_used_up_spool_is_only_there_while_a_planned_print_holds_it(session: Session) -> None:
    empty = spool(session, "Empty", 100)
    spools.retire_spool(session, OWNER, empty)

    assert empty not in spools.stock_for_plan(session, planned_runs=[])


# --- Reserving goes by the same rule --------------------------------------------------------------


def label_prints(session: Session) -> Shelf:
    shelf = fill_shelf(session)
    tell(session, running(*LABEL_USES))

    return shelf


def test_a_plate_with_a_lower_estimate_stays_on_a_spool_in_use(session: Session) -> None:
    """D5, "Already had": for no more grams. The planner plans it so, so it can be accepted."""
    shelf = label_prints(session)
    lower = planned(shelf.black_a, "Plate 01", "20", "15.7", shelf.plate_01)
    spools.replace_reservations(session, OWNER, release_runs=[shelf.plate_01], reserve=[lower])

    assert free(session, shelf.black_a).reserved_g == 167
    # What it gave back isn't free for others: nobody knows what the label takes.
    assert grams_on(session, shelf.black_a, shelf.plate_01) == (45, 0, WhyNotNew.IN_USE)


def test_a_plate_with_a_higher_estimate_cannot_stay_on_a_spool_in_use(session: Session) -> None:
    """D5, criterion 45."""
    shelf = label_prints(session)
    higher = planned(shelf.black_a, "Plate 01", "28", "22.5", shelf.plate_01)

    with pytest.raises(ConflictError) as refused:
        spools.replace_reservations(session, OWNER, release_runs=[shelf.plate_01], reserve=[higher])

    assert refused.value.code == "not_enough_filament"
    assert free(session, shelf.black_a).reserved_g == 174


def test_what_a_plate_leaves_behind_on_a_spool_in_use_is_for_nobody(session: Session) -> None:
    """Also while the print outside the plan has an estimate: 1 g is free, before and after."""
    shelf = fill_shelf(session)
    tell(session, running(from_slot(1, "12.7")))
    other = planned(shelf.black_a, "Another plate", "2", "1")

    with pytest.raises(ConflictError) as refused:
        spools.replace_reservations(session, OWNER, release_runs=[shelf.plate_01], reserve=[other])

    assert refused.value.code == "not_enough_filament"


def test_a_lower_and_a_new_line_share_what_is_really_free(session: Session) -> None:
    shelf = fill_shelf(session)
    lower = planned(shelf.black_a, "Plate 01", "20", "15.7", shelf.plate_01)
    release = [shelf.plate_01]

    # 192 g less the sleeve's 147 and the 20 that stay.
    for reserved_g in ("26", "25"):
        other = planned(shelf.black_a, "Another plate", reserved_g, "1")

        if reserved_g == "26":
            with pytest.raises(ConflictError):
                spools.replace_reservations(
                    session, OWNER, release_runs=release, reserve=[lower, other]
                )
        else:
            spools.replace_reservations(
                session, OWNER, release_runs=release, reserve=[lower, other]
            )

    assert free(session, shelf.black_a).new_plates_g == 0


# --- A run with a print ---------------------------------------------------------------------------


@pytest.mark.parametrize("has_ended", [False, True])
def test_a_run_with_a_print_keeps_what_it_holds(session: Session, has_ended: bool) -> None:
    shelf = fill_shelf(session)
    report = running(from_slot(1, "21.54"), run_id=shelf.plate_01)
    tell(session, over(report) if has_ended else report)

    with pytest.raises(ConflictError) as refused:
        spools.replace_reservations(session, OWNER, release_runs=[shelf.plate_01], reserve=[])

    assert refused.value.code == "run_has_a_print"
    assert refused.value.context == {"planned_run_id": str(shelf.plate_01)}
    assert free(session, shelf.black_a).reserved_g == 174


def test_a_run_whose_print_is_unlinked_can_be_released_again(session: Session) -> None:
    shelf = fill_shelf(session)
    print_id = tell(session, running(from_slot(1, "21.54"), run_id=shelf.plate_01))
    spools.unlink_run(session, print_id, shelf.plate_01)
    spools.replace_reservations(session, OWNER, release_runs=[shelf.plate_01], reserve=[])

    assert states(session, shelf.plate_01) == ["released"]


# --- Undoing --------------------------------------------------------------------------------------


def test_undoing_puts_lines_back_on_a_spool_in_use_while_nothing_else_changed(
    session: Session,
) -> None:
    shelf = label_prints(session)
    line = planned(shelf.black_a, "Plate 01", "27", "21.54", shelf.plate_01)
    spools.replace_reservations(session, OWNER, release_runs=[shelf.plate_01], reserve=[])
    as_left = {shelf.black_a: stock_of(session, shelf.black_a).stock_revision}

    with pytest.raises(ConflictError):
        spools.replace_reservations(session, OWNER, release_runs=[], reserve=[line])

    spools.replace_reservations(
        session, OWNER, release_runs=[], reserve=[line], unchanged_since=as_left
    )

    assert free(session, shelf.black_a).reserved_g == 174


def test_undoing_goes_by_the_normal_rule_once_the_spool_changed(session: Session) -> None:
    shelf = fill_shelf(session)
    line = planned(shelf.black_b, "Plate 06", "150", "135.23", shelf.plate_06)
    spools.replace_reservations(session, OWNER, release_runs=[shelf.plate_06], reserve=[])
    as_left = {shelf.black_b: stock_of(session, shelf.black_b).stock_revision}
    taken = planned(shelf.black_b, "Another plate", "9", "5", uuid4())
    spools.replace_reservations(session, OWNER, release_runs=[], reserve=[taken])

    with pytest.raises(ConflictError) as refused:
        spools.replace_reservations(
            session, OWNER, release_runs=[], reserve=[line], unchanged_since=as_left
        )

    assert refused.value.code == "not_enough_filament"
