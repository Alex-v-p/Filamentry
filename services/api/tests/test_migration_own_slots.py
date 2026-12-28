"""The slots of the source "Off" and of the own printer become one set, with all their history."""

import os
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from pydantic import TypeAdapter
from sqlalchemy import create_engine, make_url, select, text
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter, UndoAvailability
from filamentry.core.database import Base
from filamentry.core.signals import Provenance
from filamentry.printer import attempts, completion, filament_use
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt, Printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import (
    OWN_SLOTS,
    SlotChange,
    SlotColourAnswer,
    SlotKind,
    UsageLine,
)
from filamentry.spools.models import AttemptUsage, SlotInterval
from filamentry.spools.print_contracts import KnownContent
from tests.conftest import API_ROOT
from tests.filament_scene import Scene, at, empty_scene

pytestmark = pytest.mark.postgres

FEEDER = SlotKind.FEEDER
HOLDER = SlotKind.EXTERNAL

# What the migration may change: whose slots they are, and nothing about grams.
_MAY_CHANGE = {
    "activity_events",
    "printer_attempts",
    "spools_attempts",
    "spools_slot_colour_answers",
    "spools_slot_intervals",
}


class Before:
    """A database from before this migration, with what the owner said under both IDs."""

    def __init__(self, factory: sessionmaker[Session], config: Config) -> None:
        self.factory = factory
        self._config = config

        with factory.begin() as session:
            scene = empty_scene(session)

            for name, net_g in (("Black A", 192), ("Black C", 176), ("White", 584), ("Red", 500)):
                scene.add(name, net_g)

            self.printer_id: UUID = scene.printer.id
            self.spools = dict(scene.spools)

    def says(
        self,
        source: UUID,
        slot: int | None,
        spool: str | None,
        since: str,
        *,
        move: bool = False,
    ) -> UUID:
        """The ID of the entry."""
        with self.factory.begin() as session:
            spool_id = None if spool is None else self.spools[spool]
            kind = HOLDER if slot is None else FEEDER
            spools.assign_slot(
                session, OWNER, SlotChange(source, kind, slot, spool_id, at(since), move)
            )
            [entry], _ = activity.list_events(session, ActivityFilter(), limit=1)

            return entry.id

    def forgets(self, source: UUID, slot: int, since: str) -> None:
        with self.factory.begin() as session:
            assert spools.clear_slot(
                session, OWNER, SlotChange(source, FEEDER, slot, None, at(since))
            )

    def logs(self, name: str, used: dict[str, str], *, with_printer: bool) -> UUID:
        lines = tuple(
            UsageLine(self.spools[spool], None, Decimal(grams), Provenance.MANUAL)
            for spool, grams in used.items()
        )

        with self.factory.begin() as session:
            new = NewAttempt(
                AttemptState.SUCCEEDED,
                name=name,
                started_at=at("10:00"),
                ended_at=at("11:00"),
                printer_id=self.printer_id if with_printer else None,
                form=completion.Confirmation(lines=lines),
            )

            attempt = attempts.log(session, OWNER, new)

            if with_printer:
                self._knew_only_its_own_slots(session, attempt)

            return attempt.id

    def _knew_only_its_own_slots(self, session: Session, attempt: Attempt) -> None:
        """A print that was logged with the printer connected was told of its slots, and not of
        those that were set with "Off"."""
        known = TypeAdapter(list[KnownContent]).dump_python(
            spools.contents_so_far(session, self.printer_id), mode="json"
        )
        attempt.known_when_named = known
        used = session.get_one(AttemptUsage, attempt.id)
        assert used.uses
        used.uses = [{**use, "known_when_named": known} for use in used.uses]
        session.flush()

    def upgrade(self) -> None:
        with self.factory.begin() as session:
            # As it was stored then: the printer itself, or none.
            session.execute(
                text(
                    "UPDATE spools_attempts AS used SET printer_id = print.printer_id"
                    " FROM printer_attempts AS print WHERE print.id = used.attempt_id"
                )
            )
            rows_before = everything(session)

        command.upgrade(self._config, "head")

        with self.factory() as session:
            assert everything(session) == rows_before
            assert not session.scalar(
                select(SlotInterval.id).where(SlotInterval.printer_id != OWN_SLOTS).limit(1)
            )

    # --- After it ---

    def stays(self, slot: int | None) -> list[tuple[str | None, str, str | None]]:
        """Every content that counts, oldest first: the spool, since and until."""
        names = {spool_id: name for name, spool_id in self.spools.items()}

        with self.factory() as session:
            rows = spools.slots_during(session, OWN_SLOTS, at("00:00"), None)

        return [
            (
                None if row.spool_id is None else names[row.spool_id],
                f"{row.loaded_from:%H:%M}",
                None if row.loaded_until is None else f"{row.loaded_until:%H:%M}",
            )
            for row in rows
            if row.channel == slot
        ]


def everything(session: Session) -> dict[str, list[dict[str, Any]]]:
    """Every row that has to stay as it is, and how many there are of the others."""
    found = {}

    for table in Base.metadata.sorted_tables:
        rows = [dict(row) for row in session.execute(select(table)).mappings()]

        if table.name not in _MAY_CHANGE:
            found[table.name] = sorted(rows, key=str)
        elif table.name == "spools_attempts":
            left_out = {"printer_id", "uses"}
            found[table.name] = sorted(
                ({key: row[key] for key in row.keys() - left_out} for row in rows),
                key=lambda row: str(row["attempt_id"]),
            )
        elif table.name == "printer_attempts":
            found[table.name] = sorted(
                ({key: row[key] for key in row.keys() - {"known_when_named"}} for row in rows),
                key=lambda row: str(row["id"]),
            )
        elif table.name == "activity_events":
            words = ("id", "summary", "action", "occurred_at", "recorded_at", "facts", "items")
            found[table.name] = sorted(
                ({key: row[key] for key in words} for row in rows), key=lambda row: str(row["id"])
            )

    return found


@pytest.fixture
def before(monkeypatch: pytest.MonkeyPatch) -> Iterator[Before]:
    server_url = os.environ.get("FILAMENTRY_TEST_DATABASE_URL")

    if not server_url:
        pytest.skip("FILAMENTRY_TEST_DATABASE_URL is not set")

    name = f"filamentry_test_{uuid4().hex[:12]}"
    server = create_engine(server_url, isolation_level="AUTOCOMMIT")

    with server.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))

    url = make_url(server_url).set(database=name)
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url.render_as_string(hide_password=False))
    config = Config(str(API_ROOT / "alembic.ini"))
    engine = create_engine(url)

    try:
        command.upgrade(config, "0011_storage")
        yield Before(sessionmaker(engine), config)
    finally:
        engine.dispose()

        with server.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))

        server.dispose()


def test_slots_that_only_one_source_knew_stay_as_they_are(before: Before) -> None:
    before.says(OWN_SLOTS, None, "White", "08:00")
    before.says(before.printer_id, 1, "Black A", "08:10")
    before.says(before.printer_id, 1, "Black C", "09:00")
    entry_id = before.says(before.printer_id, 2, None, "09:30")

    before.upgrade()

    assert before.stays(None) == [("White", _utc("08:00"), None)]
    assert before.stays(1) == [
        ("Black A", _utc("08:10"), _utc("09:00")),
        ("Black C", _utc("09:00"), None),
    ]
    assert before.stays(2) == [(None, _utc("09:30"), None)]

    with before.factory.begin() as session:
        spools.undo(session, OWNER, entry_id)

    assert before.stays(2) == []


@pytest.mark.parametrize("last", ["off", "printer"])
def test_the_change_that_was_saved_last_counts(before: Before, last: str) -> None:
    first, second = OWN_SLOTS, before.printer_id

    if last == "off":
        first, second = second, first

    entry_id = before.says(first, 1, "Black A", "08:00")
    before.says(first, 2, "White", "08:00")
    before.says(second, 1, "Black C", "09:00")
    before.forgets(first, 2, "09:00")
    before.says(second, 2, None, "08:30")

    before.upgrade()

    assert before.stays(1) == [
        ("Black A", _utc("08:00"), _utc("09:00")),
        ("Black C", _utc("09:00"), None),
    ]
    # Empty was saved after "Unknown", and it is about the time from 08:30.
    assert before.stays(2) == [
        ("White", _utc("08:00"), _utc("08:30")),
        (None, _utc("08:30"), None),
    ]

    # The rows of this entry aren't there any more as it left them.
    with before.factory() as session:
        undo = activity.get_event(session, entry_id).undo
        assert undo.availability is UndoAvailability.IMPOSSIBLE


def test_a_slot_that_was_set_to_unknown_last_is_unknown(before: Before) -> None:
    before.says(OWN_SLOTS, 1, "Black A", "08:00")
    before.says(before.printer_id, 1, "Black C", "09:00")
    before.forgets(before.printer_id, 1, "10:00")

    before.upgrade()

    assert before.stays(1) == [
        ("Black A", _utc("08:00"), _utc("09:00")),
        ("Black C", _utc("09:00"), _utc("10:00")),
    ]


def test_a_spool_that_went_from_one_source_to_the_other_is_still_there(before: Before) -> None:
    """The slot that it left became empty by itself, which says nothing about the same slot of the
    other source."""
    before.says(OWN_SLOTS, 1, "Black A", "08:00")
    before.says(OWN_SLOTS, 2, "White", "08:00")
    before.says(before.printer_id, 1, "Black A", "09:00", move=True)
    before.says(before.printer_id, 2, "Red", "09:30")
    before.says(before.printer_id, 3, "White", "10:00", move=True)

    before.upgrade()

    assert before.stays(1) == [
        ("Black A", _utc("08:00"), _utc("09:00")),
        ("Black A", _utc("09:00"), None),
    ]
    assert before.stays(2) == [
        ("White", _utc("08:00"), _utc("09:30")),
        ("Red", _utc("09:30"), None),
    ]
    assert before.stays(3) == [("White", _utc("10:00"), None)]


def test_a_content_that_is_cut_in_two_keeps_both_parts(before: Before) -> None:
    before.says(OWN_SLOTS, 1, "Black A", "08:00")
    before.says(before.printer_id, 1, "Black C", "09:00")
    before.says(before.printer_id, 2, "Black C", "10:00", move=True)

    with before.factory.begin() as session:
        # The printer reported fewer slots, which is no answer of the owner about slot 1.
        session.execute(text("DELETE FROM spools_slot_intervals WHERE spool_id IS NULL"))

    before.upgrade()

    assert before.stays(1) == [
        ("Black A", _utc("08:00"), _utc("09:00")),
        ("Black C", _utc("09:00"), _utc("10:00")),
        ("Black A", _utc("10:00"), None),
    ]


@pytest.mark.parametrize("with_printer", [True, False])
def test_confirmed_prints_keep_their_grams_and_ask_nothing_new(
    before: Before, with_printer: bool
) -> None:
    before.says(OWN_SLOTS, 1, "Black A", "08:00")
    before.says(OWN_SLOTS, 3, "White", "08:00")
    before.says(before.printer_id, 1, "Black C", "10:30")
    print_id = before.logs("Clip", {"Black A": "9", "White": "6"}, with_printer=with_printer)
    free = _new_plates(before)
    assert (free["Black A"], free["White"]) == (Decimal(183), Decimal(578))

    before.upgrade()

    assert _new_plates(before) == free

    with before.factory.begin() as session:
        assert session.get_one(AttemptUsage, print_id).printer_id == OWN_SLOTS
        assert spools.prints_with_open_lines(session) == set()
        # What the app tells every minute from now on says the same.
        attempt = session.get_one(Attempt, print_id)
        filament_use.report(session, attempt)
        assert attempt.settlement_complete

    assert _new_plates(before) == free


def test_an_observed_print_and_the_answer_about_a_colour_move_along(before: Before) -> None:
    before.says(before.printer_id, 1, "White", "08:00")

    with before.factory.begin() as session:
        answer = SlotColourAnswer(
            before.printer_id, FEEDER, 1, before.spools["White"], reported_colour="Black"
        )
        spools.keep_slot_spool(session, OWNER, answer)
        printer = session.get_one(Printer, before.printer_id)
        scene = Scene(session, printer, dict(before.spools))
        scene.confirm(scene.end(scene.start_print("Clip", 1)), {"White": "9"})

    before.upgrade()

    with before.factory() as session:
        [kept] = spools.slot_colour_answers(session, OWN_SLOTS)
        assert (kept.spool_id, kept.reported_colour) == (before.spools["White"], "Black")
        assert spools.prints_with_open_lines(session) == set()

    assert _new_plates(before)["White"] == 575


def _new_plates(before: Before) -> dict[str, Decimal | None]:
    with before.factory() as session:
        free = spools.free_filament(session, before.spools.values())

    return {name: free[spool_id].new_plates_g for name, spool_id in before.spools.items()}


def _utc(clock: str) -> str:
    moment: datetime = at(clock)

    return f"{moment:%H:%M}"
