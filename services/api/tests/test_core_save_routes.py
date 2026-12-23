"""Every request that changes something can be looked up by its key, or says here why not."""

from collections.abc import Iterator
from typing import Any

from filamentry.main import create_app

UNSAFE_METHODS = {"post", "put", "patch", "delete"}

# Adding a route here needs a reason: without a key, a page that gets no answer cannot find out
# whether its change was saved.
WITHOUT_A_KEY = {
    # Sign-in, setup and passwords: nothing about them may be stored, and the session tells.
    "auth_set_up": "secrets",
    "auth_sign_in": "secrets",
    "auth_change_password": "secrets",
    "auth_sign_out": "a state set; the session tells",
    "auth_sign_out_everywhere": "a state set; the session tells",
    # These only calculate or read; the body is too large or too structured for an address.
    "ai_apply_filters": "changes nothing",
    "spools_preview_weigh_in": "changes nothing",
    "spools_preview_tare": "changes nothing",
    # Refreshed by the app itself as well; nobody retries them.
    "ai_check_status": "stores only the latest state of the AI service",
    "library_mark_opened": "stores only when a model was last opened",
    "system_look_up_save_outcome": "is the look-up itself",
}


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
