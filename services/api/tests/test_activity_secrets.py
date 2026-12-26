"""No entry stores a password, a code, an address or what was asked of AI (D9, "Not written down").

The names of the stored values are read from the source, so a new kind of entry is covered too.
"""

import ast
import re

from tests.test_activity_sentences_source import source_files

_LOOKS_SECRET = re.compile(
    "password|secret|token|session|cookie|code|address|host|serial|prompt|question|answer"
)
# A stable code of the app, such as "reader_crashed".
_HARMLESS = {"reason_code"}


def _stored_names(tree: ast.AST) -> set[str]:
    """The keys written out in what is given as ``facts``, ``changes`` or ``ai``."""
    given = [
        argument.value
        for call in ast.walk(tree)
        if isinstance(call, ast.Call)
        for argument in call.keywords
        if argument.arg in ("facts", "changes", "ai")
    ]

    return {
        key.value
        for value in given
        for node in ast.walk(value)
        if isinstance(node, ast.Dict)
        for key in node.keys
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    }


def _suspicious(names: set[str]) -> set[str]:
    return {name for name in names - _HARMLESS if _LOOKS_SECRET.search(name)}


def test_no_entry_stores_a_value_that_looks_like_a_secret() -> None:
    stored = {name for file in source_files() for name in _stored_names(file.tree)}

    # The check still finds what the modules store.
    assert {"net_g", "favourite"} <= stored
    assert _suspicious(stored) == set()


def test_a_secret_would_be_found() -> None:
    tried = ast.parse('log(facts={"access_code": code, "nested": {"new_password": typed}})')

    assert _suspicious(_stored_names(tried)) == {"access_code", "new_password"}
