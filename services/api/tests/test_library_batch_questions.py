"""Questions of other modules about many models or revisions at once."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.library import service as library
from filamentry.library.contracts import (
    ImportedPrint,
    NewModel,
    NewPart,
    NewRevision,
    PartKind,
    PrintOutcome,
)

pytestmark = pytest.mark.postgres

FIRST_DAY = datetime(2026, 1, 1, tzinfo=UTC)


def add_revision(session: Session, name: str) -> UUID:
    """The only revision of a new model."""
    model = library.create_model(session, OWNER, NewModel(name))

    return library.add_revision(session, OWNER, NewRevision(model.part_id, "1"))


def add_print(
    session: Session,
    revision_id: UUID,
    grams: str,
    *,
    day: int | None,
    outcome: PrintOutcome = PrintOutcome.SUCCESS,
    copies_failed: int = 0,
    simulated: bool = False,
) -> None:
    library.record_imported_print(
        session,
        ImportedPrint(
            revision_id=revision_id,
            outcome=outcome,
            finished_at=None if day is None else FIRST_DAY + timedelta(days=day),
            grams=Decimal(grams),
            copies=2,
            copies_good=2 - copies_failed,
            copies_failed=copies_failed,
            simulated=simulated,
        ),
    )


# --- The parts of many models ---------------------------------------------------------------------


def test_the_parts_of_many_models_are_those_of_each_model(session: Session) -> None:
    rack = library.create_model(session, OWNER, NewModel("Rack"))
    library.add_part(session, OWNER, NewPart(rack.model_id, "Frame"))
    library.add_part(session, OWNER, NewPart(rack.model_id, "Clip", kind=PartKind.OPTIONAL))
    comb = library.create_model(session, OWNER, NewModel("Comb"))
    library.add_revision(session, OWNER, NewRevision(comb.part_id, "1"))
    model_ids = [rack.model_id, comb.model_id]

    found = library.parts_of_models(session, [*model_ids, uuid4()])

    assert found == {one: library.parts_of(session, one) for one in model_ids}
    assert [part.name for part in found[rack.model_id]] == ["Frame", "Clip"]


# --- The last Good print of many revisions --------------------------------------------------------


def test_the_last_good_print_of_each_revision(session: Session) -> None:
    comb, hook, never_good = (add_revision(session, name) for name in ("Comb", "Hook", "Rail"))
    add_print(session, comb, "12", day=1)
    add_print(session, comb, "11", day=2)
    add_print(session, comb, "3", day=3, outcome=PrintOutcome.FAILED)
    # Partly good.
    add_print(session, comb, "13", day=4, copies_failed=1)
    add_print(session, hook, "20", day=1)
    add_print(session, never_good, "5", day=1, outcome=PrintOutcome.CANCELLED)

    found = library.last_good_prints(session, [comb, hook, never_good, uuid4()])

    assert {one: found[one].grams for one in found} == {comb: Decimal(11), hook: Decimal(20)}


def test_a_good_print_without_a_date_is_the_oldest(session: Session) -> None:
    comb = add_revision(session, "Comb")
    add_print(session, comb, "12", day=1)
    add_print(session, comb, "11", day=None)

    assert library.last_good_prints(session, [comb])[comb].grams == Decimal(12)


def test_a_simulated_print_says_nothing_about_an_own_model(session: Session) -> None:
    comb = add_revision(session, "Comb")
    add_print(session, comb, "12", day=1)
    add_print(session, comb, "11", day=2, simulated=True)

    assert library.last_good_prints(session, [comb])[comb].grams == Decimal(12)
