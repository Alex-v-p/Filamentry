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

**Finding the handler.** ``activity`` looks up the action of the entry that a chain of undos started
with, and gives the handler the ID of the entry that has to be undone, which can be an undo itself.
The actions of undos (``spool.undone``) are never registered. Without a handler the history offers
no undo for this kind, also when the entry's own ``UndoRule`` allows one: it reads ``not_offered``.
A reason that was stored when it happened (``pictures_deleted``) stays, handler or not, until the
demo data that it is about is removed: then every entry gives that as the reason.

**What else is registered here**, because only the owner of a thing knows it now: whether an entry
still waits for an answer (``add_still_waiting``) and which things still exist (``add_items``).
Whoever builds these for a module adds them in the same ``register``.

**What a handler promises.**

- ``undo`` takes back exactly this entry, records the entry about that (``undoes_event_id``) and
  returns its ID. Undoing that one puts everything back.
- It calls ``activity.service.require_undoable`` itself and compares the present values, so the
  caller has nothing to check. It raises a ``ConflictError``: ``already_undone``,
  ``cannot_be_undone`` with a ``reason`` in the context, or a code of the module. After a refusal
  the caller's transaction must not be committed.
- ``preview`` can give a finished ``detail`` in its facts, for values without words on the page.
- ``preview`` gives the same effect or the same refusal, and leaves nothing behind.
- Neither commits, and neither knows about ``Idempotency-Key``: the route calls ``run_once``.
"""

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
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
    # The ``newer_changes`` of a refusal in words, with their names. None: the page has them.
    newer_detail: Callable[[Mapping[str, Any]], str] | None = None
    # Older entries of this action may lack the facts needed to undo them.
    supports_entry: Callable[[ActivityEntry], bool] | None = None


class Waiting(StrEnum):
    """What became of the question of an entry, such as "How did this print go?"."""

    OPEN = "open"  # it still waits for the owner
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    # Nothing left to answer, for example because the thing is gone.
    OVER = "over"


# Of these entries, the ones that ask the owner something. An entry that is left out asks nothing,
# and reads as it was stored. For many at once, because it is asked for every page of the history.
type StillWaiting = Callable[[Session, Sequence[ActivityEntry]], Mapping[UUID, Waiting]]

# Of these IDs, the things that still exist, each with whether it came with the demo data. None:
# the module doesn't keep that.
type FindItems = Callable[[Session, Collection[UUID]], Mapping[UUID, bool | None]]


@dataclass(frozen=True)
class ItemKind:
    """One kind of ``LinkedItem``.

    ``can_come_back``: deleting it has an undo itself, as for a collection. Entries about a thing
    that is gone for good have no undo.
    """

    find: FindItems
    can_come_back: bool


class UndoRegistry:
    def __init__(self) -> None:
        # Print changes already have a durable, separately guarded Undo endpoint.
        self.preview_print_undo: Callable[[Session, UUID], UndoEffect] | None = None
        self.print_undos: Callable[[Session, Collection[UUID]], Mapping[UUID, UUID]] | None = None
        self._handlers: dict[str, UndoHandler] = {}
        self._still_waiting: dict[str, StillWaiting] = {}
        self._items: dict[str, ItemKind] = {}

    def add(self, actions: Iterable[str], handler: UndoHandler) -> None:
        for action in actions:
            _add_once(self._handlers, action, handler)

    def add_still_waiting(self, actions: Iterable[str], still_waiting: StillWaiting) -> None:
        for action in actions:
            _add_once(self._still_waiting, action, still_waiting)

    def add_items(self, kind: str, find: FindItems, *, can_come_back: bool = False) -> None:
        _add_once(self._items, kind, ItemKind(find, can_come_back))

    def handler_for(self, action: str) -> UndoHandler | None:
        """None: the history offers no undo for this kind."""
        return self._handlers.get(action)

    def still_waiting_for(self, action: str) -> StillWaiting | None:
        """None: nobody can tell, so the stored outcome counts."""
        return self._still_waiting.get(action)

    @property
    def actions_that_wait(self) -> Collection[str]:
        return self._still_waiting.keys()

    def items_of(self, kind: str) -> ItemKind | None:
        """None: nobody can tell, so these count as still there."""
        return self._items.get(kind)


def _add_once[T](known: dict[str, T], action: str, value: T) -> None:
    if action in known:
        raise ValueError(f"{action} is already registered.")

    known[action] = value


def _registry_of(request: Request) -> UndoRegistry:
    registry = request.app.state.undo_registry
    assert isinstance(registry, UndoRegistry)  # noqa: S101 - set by ``main.create_app``

    return registry


UndoRegistryDep = Annotated[UndoRegistry, Depends(_registry_of)]
