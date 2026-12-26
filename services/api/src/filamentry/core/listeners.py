"""Telling other modules that something changed, without knowing who they are.

The module that owns a value announces the change, and a module that depends on it listens. Both run
in the same transaction: a listener that fails undoes the change as well. This is only for calls
that would go against the direction of the modules (docs/architecture/README.md); everything else
calls a service function.
"""

from collections import defaultdict
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

type Listener[Event] = Callable[[Session, Event], None]

_listeners: defaultdict[type, list[Listener[Any]]] = defaultdict(list)


def subscribe[Event](topic: type[Event], function: Listener[Event]) -> None:
    """Called once, when the modules are loaded. The same function twice is one listener."""
    if function not in _listeners[topic]:
        _listeners[topic].append(function)


def announce(session: Session, event: object) -> None:
    """Runs every listener now, in the order in which they subscribed."""
    for listener in list(_listeners[type(event)]):
        listener(session, event)
