"""Undoing an entry of any module through the one registry of the application."""

from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter, UndoAvailability
from filamentry.catalogue import undoing as catalogue_undoing
from filamentry.core.errors import ConflictError
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry
from filamentry.filament import service as filament
from filamentry.filament import undoing as filament_undoing
from filamentry.filament.schemas_weighing import WeighQuestion, WeighRequest
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from filamentry.main import create_app
from filamentry.planner import service as planner
from filamentry.printer.contracts import AttemptState
from filamentry.spools.undo_steps import TAKE_BACK
from tests.filament_scene import enclosure_scene, follow
from tests.test_activity_sentences_source import ActionReader, source_files

# Recorded by the library without an undo. A new action goes here, or in
# ``catalogue.undoing.UNDOABLE_ACTIONS``.
LIBRARY_WITHOUT_UNDO = {
    "file.attached",
    "file.missing",
    "file.returned",
    "library.undone",
    "model.added",
    "model.deleted",
    "print.recorded",
    "tag.suggested",
}

type Saved = tuple[str, UUID]


@pytest.fixture
def registry() -> UndoRegistry:
    found = create_app().state.undo_registry
    assert isinstance(found, UndoRegistry)

    return found


# --- What is registered ---------------------------------------------------------------------------


def test_every_action_of_the_library_can_be_undone_or_says_why_not() -> None:
    recorded = {
        entry.action
        for entry in ActionReader(source_files()).recorded()
        if entry.module == "library"
    }

    assert recorded == {*catalogue_undoing.UNDOABLE_ACTIONS, *LIBRARY_WITHOUT_UNDO}


def test_everything_that_spools_can_take_back_is_registered() -> None:
    assert set(filament_undoing.UNDOABLE_ACTIONS) == {*TAKE_BACK, "ledger.consumed"}


def test_an_action_has_one_handler() -> None:
    def never(*_: object) -> UndoEffect:
        raise AssertionError

    registry = UndoRegistry()
    registry.add(["spool.weighed"], UndoHandler(preview=never, undo=never))

    with pytest.raises(ValueError, match=r"spool\.weighed"):
        registry.add(["spool.weighed"], UndoHandler(preview=never, undo=never))


def test_a_kind_without_a_handler_offers_nothing(registry: UndoRegistry) -> None:
    # An undo is found by the entry that it started from; the other one is only in its message.
    assert registry.handler_for("spool.undone") is None
    assert registry.handler_for("ledger.consumed_together") is None
    assert registry.still_waiting_for("spool.weighed") is None


# --- What a handler does --------------------------------------------------------------------------


def _newest(session: Session, action: str) -> Saved:
    [entry], _ = activity.list_events(session, ActivityFilter(actions=(action,)), limit=1)

    return action, entry.id


def _make_favourite(session: Session, _: pytest.MonkeyPatch) -> Saved:
    model_id = library.create_model(session, OWNER, NewModel(name="Cable comb")).model_id
    library.set_favourite(session, OWNER, model_id, True)

    return _newest(session, "model.favourited")


def _change_settings(session: Session, _: pytest.MonkeyPatch) -> Saved:
    settings = planner.get_preferences(session)
    values = replace(settings, swap_time_s=1200)
    planner.save_preferences(session, OWNER, values, version=settings.version)

    return _newest(session, "settings.changed")


def _weigh_with_a_print(session: Session, monkeypatch: pytest.MonkeyPatch) -> Saved:
    """The entry of the print: undoing it takes the weighing back too."""
    follow(monkeypatch)
    scene = enclosure_scene(session)
    scene.load(1, "Black B", "08:06")
    hood = scene.start_print("Front hood and grille", 1, run="Plate 06")
    scene.end(hood, state=AttemptState.FAILED)
    request = WeighRequest(
        gross_g=Decimal(315),
        seen_question=WeighQuestion.MEASURED_PRINT,
        seen_attempt_id=hood.id,
        use_for_print=True,
    )
    filament.save_weighing(session, OWNER, scene.spools["Black B"], request, "weigh")

    return _newest(session, "ledger.consumed")


@pytest.mark.postgres
@pytest.mark.parametrize("save", [_make_favourite, _change_settings, _weigh_with_a_print])
def test_a_preview_changes_nothing_and_says_what_the_undo_does(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    registry: UndoRegistry,
    save: Callable[[Session, pytest.MonkeyPatch], Saved],
) -> None:
    action, event_id = save(session, monkeypatch)
    handler = registry.handler_for(action)
    assert handler is not None

    entries_before = activity.count_entries(session)
    preview = handler.preview(session, event_id)
    assert preview.event_id is None
    assert preview.changes or preview.facts
    assert activity.count_entries(session) == entries_before
    assert _undo_state(session, event_id) is UndoAvailability.POSSIBLE

    done = handler.undo(session, OWNER, event_id)
    assert done.event_id is not None
    assert (done.changes, done.facts) == (preview.changes, preview.facts)
    assert _undo_state(session, event_id) is UndoAvailability.UNDONE

    for refused in (handler.preview, lambda *given: handler.undo(given[0], OWNER, given[1])):
        with pytest.raises(ConflictError) as refusal:
            refused(session, event_id)

        assert refusal.value.code == "already_undone"

    # Undoing the undo puts it back, with the handler of the first entry.
    handler.undo(session, OWNER, done.event_id)
    assert _undo_state(session, event_id) is UndoAvailability.POSSIBLE


def _undo_state(session: Session, event_id: UUID) -> UndoAvailability:
    return activity.get_event(session, event_id).undo.availability


# --- How many entries there are -------------------------------------------------------------------


@pytest.mark.postgres
def test_entries_are_counted_without_the_kinds_that_do_not_count(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert activity.count_entries(session) == 0

    _make_favourite(session, monkeypatch)

    assert activity.count_entries(session) == 2
    assert activity.count_entries(session, without_actions={"model.favourited"}) == 1
