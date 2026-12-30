"""Every request that changes something can be looked up by its key, or says here why not."""

from collections.abc import Callable, Iterator
from types import FunctionType
from typing import Any

from fastapi.dependencies.utils import get_dependant
from fastapi.routing import iter_route_contexts

from filamentry.core.idempotency import _read_key, change_once, run_once
from filamentry.main import create_app

UNSAFE_METHODS = {"post", "put", "patch", "delete"}

# Adding a route here needs a reason: without a key, a page that gets no answer cannot find out
# whether its change was saved.
WITHOUT_A_KEY = {
    # The session tells whether it worked.
    "auth_sign_in": "secrets",
    "auth_sign_out": "a state set; the session tells",
    "auth_sign_out_everywhere": "a state set; the session tells",
    # These only calculate or read; the body is too large or too structured for an address.
    "catalogue_work_out_print_again": "changes nothing",
    "filament_preview_slot_change": "changes nothing",
    "filament_preview_undo": "changes nothing",
    "filament_preview_weigh_in": "changes nothing",
    "planner_preview_change": "changes nothing",
    "printer_get_draft_form": "changes nothing",
    "printer_preview_confirm": "changes nothing",
    "printer_preview_log": "changes nothing",
    "spools_preview_tare": "changes nothing",
    "ai_search_by_meaning": "calculates results with AI health and queue bookkeeping only",
    # Refreshed by the app itself as well; nobody retries them.
    "ai_check_status": "stores only the latest state of the AI service",
    "library_mark_opened": "stores only when a model was last opened",
    # Each sets one state; the page reads it again, and setting it twice is the same.
    "alerts_set_alert_seen": "a state set",
    "auth_look_up_setup": "is the look-up itself",
    "system_look_up_save_outcome": "is the look-up itself",
}

READ_ONLY = {
    "/api/v1/planner/queue/forecast": "projects the queue without holding stock",
    "/api/v1/filament/slot-reviews": "reads unanswered swaps without moving usage",
    "/api/v1/imports/drops/{drop_id}": "counts stored originals and refusals",
    "/api/v1/planner/estimate-reality": "compares saved settings with confirmed print results",
}


def test_listed_read_only_routes_only_accept_get() -> None:
    paths = create_app().openapi()["paths"]

    for path, reason in READ_ONLY.items():
        assert path in paths and set(paths[path]) == {"get"}, (path, reason)


def _unsafe_operations() -> Iterator[dict[str, Any]]:
    for operations in create_app().openapi()["paths"].values():
        for method, operation in operations.items():
            if method in UNSAFE_METHODS:
                yield operation


def _requires_a_key(operation: dict[str, Any]) -> bool:
    return any(
        parameter["in"] == "header"
        and parameter["name"].lower() == "idempotency-key"
        and parameter["required"]
        for parameter in operation.get("parameters", [])
    )


def test_every_route_that_changes_something_requires_a_key_or_has_a_reason() -> None:
    without_a_key = {
        operation["operationId"]
        for operation in _unsafe_operations()
        if not _requires_a_key(operation)
    }

    assert without_a_key == set(WITHOUT_A_KEY)


def _saves_once(function: Callable[..., Any]) -> bool:
    """Whether the function, or a helper next to it, calls ``run_once`` or ``change_once``."""
    if not isinstance(function, FunctionType):
        return False

    called = [function.__globals__.get(name) for name in function.__code__.co_names]

    return any(
        one in (run_once, change_once)
        or (getattr(one, "__module__", None) == function.__module__ and _saves_once(one))
        for one in called
        if callable(one)
    )


def test_every_route_that_takes_a_key_saves_under_it() -> None:
    """Otherwise the look-up says "nothing was saved" about a change that was saved."""
    endpoints = [
        context.endpoint
        for context in iter_route_contexts(create_app().routes)
        if context.endpoint is not None
        and any(
            dependency.call is _read_key
            for dependency in get_dependant(path="/", call=context.endpoint).dependencies
        )
    ]
    required = [operation for operation in _unsafe_operations() if _requires_a_key(operation)]

    assert len(endpoints) == len(required) > 0
    assert [endpoint.__name__ for endpoint in endpoints if not _saves_once(endpoint)] == []


def _with_a_helper_that_saves() -> None:
    _that_saves()


def _that_saves() -> None:
    change_once(None, scope="", key="", request={}, operation=list)  # type: ignore[arg-type]


def test_the_check_sees_a_route_that_forgets_to_save_under_its_key() -> None:
    assert _saves_once(_with_a_helper_that_saves)
    assert not _saves_once(_unsafe_operations)
