"""How an entry of the history finds the code that can undo it.

One ``UndoRegistry`` is built when the application starts (``modules.build_undo_registry``) and
lives in ``app.state``. A route takes it with ``UndoRegistryDep`` and passes it on. So ``activity``
can offer Undo for every entry without importing the modules that record them, and those can go on
importing ``activity``.

**What is registered.** A module with something to undo has ``register(registry)`` in its
``undoing.py``, as it has one in ``jobs.py`` for background work. Handlers are found by the action
of an entry (``spool.weighed``), and an action has one handler. When several modules are needed for
the whole undo, the one that joins them registers it: ``catalogue`` for the library, because an undo
can archive a model that is printing, and ``filament`` for the spools, because a weighing can be
saved together with a print.

**Finding the handler.** Look up the action of the entry that a chain of undos started with, and
give the handler the ID of the entry that has to be undone, which can be an undo itself. The actions
of undos (``spool.undone``) are never registered. No handler means that the history offers no undo
for this kind, whatever the entry's own ``UndoRule`` says: read it as ``not_offered``.

**What a handler promises.**

- ``undo`` takes back exactly this entry, records the entry about that (``undoes_event_id``) and
  returns its ID. Undoing that one puts everything back.
- It calls ``activity.service.require_undoable`` itself and compares the present values, so the
  caller has nothing to check. It raises a ``ConflictError``: ``already_undone``,
  ``cannot_be_undone`` with a ``reason`` in the context, or a code of the module. After a refusal
  the caller's transaction must not be committed.
- ``preview`` gives the same effect or the same refusal, and leaves nothing behind.
- Neither commits, and neither knows about ``Idempotency-Key``: the route calls ``run_once``.
"""

from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated, Any
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    # Only for the types: core imports no module while the application runs.
    from filamentry.activity.contracts import ActivityEntry, Actor


@dataclass(frozen=True)
class UndoEffect:
    """What an undo does, or did.

    ``event_id`` is the new entry, None in a preview. ``changes`` has the form of
    ``ActivityEvent.changes``, from the present value to the one that comes back. ``facts`` is what
    else the module can tell about it, such as the amount of each spool. Both hold JSON values only.
    """

    event_id: UUID | None
    changes: dict[str, Any]
    facts: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class UndoHandler:
    preview: Callable[[Session, UUID], UndoEffect]
    undo: Callable[[Session, Actor, UUID], UndoEffect]


# Of these entries, which were recorded as "waiting for you", the IDs of those that still are. An
# entry about something that is gone doesn't wait any more. For many at once, because it is asked
# for every page of the history.
type StillWaiting = Callable[[Session, Sequence[ActivityEntry]], Collection[UUID]]


class UndoRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, UndoHandler] = {}
        self._still_waiting: dict[str, StillWaiting] = {}

    def add(self, actions: Iterable[str], handler: UndoHandler) -> None:
        for action in actions:
            _add_once(self._handlers, action, handler)

    def add_still_waiting(self, actions: Iterable[str], still_waiting: StillWaiting) -> None:
        for action in actions:
            _add_once(self._still_waiting, action, still_waiting)

    def handler_for(self, action: str) -> UndoHandler | None:
        """None: the history offers no undo for this kind."""
        return self._handlers.get(action)

    def still_waiting_for(self, action: str) -> StillWaiting | None:
        """None: nobody can tell, so the stored outcome counts."""
        return self._still_waiting.get(action)


def _add_once[T](known: dict[str, T], action: str, value: T) -> None:
    if action in known:
        raise ValueError(f"{action} is already registered.")

    known[action] = value


def _registry_of(request: Request) -> UndoRegistry:
    registry = request.app.state.undo_registry
    assert isinstance(registry, UndoRegistry)  # noqa: S101 - set by ``main.create_app``

    return registry


UndoRegistryDep = Annotated[UndoRegistry, Depends(_registry_of)]
