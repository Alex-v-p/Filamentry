"""Every entry that says it can be undone has code that does it, or stands here with the reason.

Without a handler the history shows nothing about undo (``core/undo.py``), so a forgotten one would
go unnoticed. The actions and their undo rules are read from the source.
"""

import ast
from collections.abc import Iterator

import pytest

from filamentry.modules import build_undo_registry
from tests.test_activity_sentences_source import (
    SOURCE,
    ActionReader,
    Call,
    Given,
    Place,
    SourceFile,
    source_files,
)

_AI_TAG = "library: no public function gives a tag back as added by AI, which Put back needs (D8)"
_LIBRARY = "catalogue: the library can take it back, but it isn't registered yet"
_PRINTS = "printer: undone from its message only, by POST /printer/undo"
_IMPORTS = "imports: has no handlers yet"

# "Still missing": recorded as undoable, without a handler. Take an action off this list as soon as
# it has one. A new action belongs in the ``register`` of its module, not here.
STILL_MISSING = {
    "ai.proposal_accepted": _AI_TAG,
    # --- printer ---
    "attempt.contents_changed": _PRINTS,
    "attempt.kept_apart": _PRINTS,
    "attempt.logged": _PRINTS,
    "attempt.matched": _PRINTS,
    "attempt.photo_added": _PRINTS,
    "attempt.unmatched": _PRINTS,
    "attempt.updated": _PRINTS,
    # Not a gap: D9 offers it in the message right after it and nowhere else.
    "ledger.consumed_together": "D9, Prints, estimates accepted: only the message right after",
    # --- imports ---
    "estimate.accepted": _IMPORTS,
    "estimate.attached": _IMPORTS,
    "estimate.confirmed": _IMPORTS,
    "estimate.set": _IMPORTS,
    "estimate.shape_answered": _IMPORTS,
    "file.duplicate_linked": _IMPORTS,
    "file.forgotten": _IMPORTS,
    "file.moved_to_revision": _IMPORTS,
    "file.place_set": _IMPORTS,
    "folder.accepted": _IMPORTS,
    "parts.linked": _IMPORTS,
    "plate.added": _IMPORTS,
    "plate.changed": _IMPORTS,
    "plate.contents_changed": _IMPORTS,
    "plate.project_chosen": _IMPORTS,
    "plate.project_replaced": _IMPORTS,
    "plate.settings_changed": _IMPORTS,
    # --- library, registered by catalogue ---
    "file.renamed": _LIBRARY,
    "model.measured": _LIBRARY,
    "model.own_tags_only": _LIBRARY,
    "models.kept_apart": _LIBRARY,
    "models.linked": _LIBRARY,
    "revision.unit_set": _LIBRARY,
    "source.marked": _LIBRARY,
    "tag.kept": _LIBRARY,
}

# How a rule that allows no undo is written.
_NEVER = {"NO_UNDO", "SAMPLE_ENTRY"}


class UndoReader(ActionReader):
    """Works out which actions can be recorded with ``UndoRule(possible=True)``.

    An action counts as soon as one place can record it so. What can't be worked out counts too:
    better one action too many to look at than one that is forgotten.
    """

    def undoable(self) -> Iterator[str]:
        for file in self.files:
            for call in file.calls("filamentry.activity.contracts", "ActivityEvent"):
                rule = self._rule_of(call, file)
                action = self._argument(call.node, "action", 1)

                if rule is None:
                    continue

                assert action is not None, self._where(call.node, file)

                # The helper that records it can have several callers, each with its own rule.
                for one_action, one_rule in self._as_called(
                    Given(action, Place(file, call.function)), rule
                ):
                    if one_rule is not None and self._allows_undo(one_rule):
                        yield from self._values(one_action.node, one_action.place)

    def _rule_of(self, call: Call, file: SourceFile) -> Given | None:
        """None: the event has no rule, so it can't be undone."""
        rule = self._argument(call.node, "undo")

        if rule is None:
            return None

        place = Place(file, call.function)

        # A helper with this parameter makes the rule itself, and its callers decide.
        if call.function is not None and _has_parameter(call.function, "can_undo"):
            return Given(ast.Name("can_undo"), place)

        return Given(rule, place)

    def _handed_on(self, given: Given, helper: Place, caller: tuple[Call, SourceFile]) -> Given:
        """Also follows ``can_undo=before is not None`` to what ``before`` is."""
        handed = super()._handed_on(given, helper, caller)

        match handed.node:
            case ast.Compare(left=ast.Name() as name, ops=[ast.IsNot()], comparators=[right]):
                if isinstance(right, ast.Constant) and right.value is None:
                    return Given(name, handed.place)

        return handed

    def _allows_undo(self, rule: Given) -> bool:
        return any(self._is_possible(origin.node) for origin in self._origins(rule))

    @staticmethod
    def _is_possible(rule: ast.expr) -> bool:
        match rule:
            case ast.Constant(value=None | False):
                return False
            case ast.Name(id=name) | ast.Attribute(attr=name):
                return name not in _NEVER
            case ast.Call(func=ast.Name(id="UndoRule"), keywords=keywords):
                return not any(
                    keyword.arg == "possible"
                    and isinstance(keyword.value, ast.Constant)
                    and keyword.value.value is False
                    for keyword in keywords
                )

        return True


def _has_parameter(function: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> bool:
    arguments = function.args

    return any(one.arg == name for one in [*arguments.args, *arguments.kwonlyargs])


def test_every_undoable_action_has_a_handler_or_a_reason() -> None:
    registry = build_undo_registry()
    undoable = set(UndoReader(source_files()).undoable())
    without_handler = {action for action in undoable if registry.handler_for(action) is None}

    forgotten = without_handler - STILL_MISSING.keys()
    assert forgotten == set(), "Register these in undoing.py of their module."

    done_or_gone = STILL_MISSING.keys() - without_handler
    assert done_or_gone == set(), "These have a handler, or no undo any more: take them off."


def test_the_reader_tells_undoable_from_not() -> None:
    undoable = set(UndoReader(source_files()).undoable())

    assert undoable >= {
        "ai.controls_changed",
        "alert.answered",
        "alert_kind.muted",
        "alerts.all_seen",
        "dates.added",
        "settings.changed",
        "spool.weighed",
        "tag.accepted",
    }
    # Most of these go through a helper that also records undoable ones.
    assert undoable.isdisjoint(
        {"ai.proposal_rejected", "alert.opened", "import.read", "model.deleted", "tag.suggested"}
    )


# A module of ours, with the call of its helper left open.
_MODULE = """
from filamentry.activity.contracts import NO_UNDO, ActivityEvent, UndoRule

def while_unchanged(value):
    return UndoRule(possible=True, depends_on=(value,))

def note(action, *, undo=NO_UNDO):
    ActivityEvent(OWNER, action, "spool", None, sentence="Tried it", undo=undo)

def log(action, *, can_undo=False):
    rule = UndoRule(possible=True) if can_undo else NO_UNDO
    ActivityEvent(OWNER, action, "spool", None, sentence="Tried it", undo=rule)

def log_rows(action, before=None):
    log(action, can_undo=before is not None)

def save(rows, is_new):
    note("spool.other")
    log("spool.other")
    log_rows("spool.other")
    {call}
"""


@pytest.mark.parametrize(
    ("call", "is_undoable"),
    [
        ('note("spool.tried")', False),
        ('note("spool.tried", undo=NO_UNDO)', False),
        ('note("spool.tried", undo=UndoRule(possible=False, reason="gone"))', False),
        ('note("spool.tried", undo=UndoRule(possible=True))', True),
        ('note("spool.tried", undo=while_unchanged("a"))', True),
        ('note("spool.tried", undo=while_unchanged("a") if is_new else NO_UNDO)', True),
        ('log("spool.tried")', False),
        ('log("spool.tried", can_undo=True)', True),
        ('log("spool.tried", can_undo=is_new == 1)', True),
        ('log_rows("spool.tried")', False),
        ('log_rows("spool.tried", before=[1])', True),
    ],
)
def test_a_new_undoable_action_is_noticed(call: str, is_undoable: bool) -> None:
    tried = SourceFile(SOURCE / "spools" / "tried.py", ast.parse(_MODULE.format(call=call)))
    undoable = set(UndoReader([tried]).undoable())

    assert undoable == ({"spool.tried"} if is_undoable else set())
    assert "spool.tried" not in STILL_MISSING
    assert build_undo_registry().handler_for("spool.tried") is None
