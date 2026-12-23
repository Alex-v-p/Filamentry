"""Every action the code records, and which of them still have no typed sentence.

The actions are read from the source, so a new one can't be forgotten: it needs a sentence, with a
row in docs/design/D9.md, "What is written down".
"""

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property
from importlib import import_module
from itertools import product
from pathlib import Path

import filamentry

SOURCE = Path(filamentry.__file__).parent

# Recorded with only a summary. THIS LIST ONLY GETS SHORTER: a module that gives an action its
# sentence takes it out here, and nothing is ever added.
WITHOUT_SENTENCE: dict[str, set[str]] = {
    "ai": {
        "ai.controls_changed",
        "ai.proposal_accepted",
        "ai.proposal_proposed",
        "ai.proposal_rejected",
        "ai.proposal_undone",
        "ai.run_cancelled",
        "ai.run_finished",
        "ai.run_retried",
        "detection.finding_raised",
        "detection.trial_created",
        "detection.trial_deleted",
        "detection.trial_finished",
        "detection.trial_started",
    },
    "alerts": {
        "alert.answered",
        "alert.closed",
        "alert.marked_new",
        "alert.opened",
        "alert.reopened",
        "alert.resolved",
        "alert.seen",
        "alert_kind.muted",
        "alert_kind.unmuted",
        "alerts.all_seen",
    },
    "auth": {
        "auth.failed",
        "auth.password_reset",
        "auth.password_set",
        "auth.signed_in",
        "auth.signed_out",
    },
    "imports": {
        "estimate.accepted",
        "estimate.set",
        "file.duplicate_linked",
        "file.imported",
        "folder.accepted",
        "folder.available",
        "folder.trusted",
        "folder.unavailable",
        "import.cancelled",
        "import.confirmed",
        "import.failed",
        "import.retried",
        "parts.linked",
        "plate.added",
        "plate.contents_changed",
        "scan.completed",
    },
    "library": {
        "file.attached",
        "file.missing",
        "file.returned",
        "model.added",
        "model.archived",
        "model.favourited",
        "model.restored",
        "model.unfavourited",
        "model.updated",
        "models.collected",
        "models.tagged",
        "part.added",
        "part.merged",
        "part.reordered",
        "part.split",
        "part.updated",
        "print.recorded",
        "revision.added",
        "revision.fit_recorded",
        "revision.preferred",
        "revision.unpreferred",
        "revision.updated",
        "source.updated",
        "tag.accepted",
        "tag.added",
        "tag.locked",
        "tag.rejected",
        "tag.removed",
        "tag.suggested",
        "tag.unlocked",
    },
    "printer": {
        "attempt.contents_changed",
        "attempt.logged",
        "attempt.matched",
        "attempt.merged",
        "attempt.observed",
        "attempt.photo_added",
        "attempt.state_changed",
        "attempt.unmatched",
        "attempt.updated",
        "printer.monitoring_paused",
        "printer.monitoring_resumed",
    },
    "spools": {
        "ledger.adjusted",
        "ledger.consumed",
        "ledger.corrected",
        "ledger.simulated",
        "reservation.awaiting_usage",
        "reservation.closed",
        "reservation.created",
        "reservation.released",
        "reservation.restored",
        "slot.assigned",
        "slot.cleared",
        "spool.added",
        "spool.amount_estimated",
        "spool.restored",
        "spool.retired",
        "spool.tare_corrected",
        "spool.updated",
        "spool.weighed",
        "spool_settings.updated",
    },
}

type Function = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(frozen=True, eq=False)
class Call:
    node: ast.Call
    # As written: ``activity.record``.
    called: str
    # The function it stands in, not the one it calls.
    function: Function | None


@dataclass(frozen=True, eq=False)
class SourceFile:
    path: Path
    tree: ast.Module

    @property
    def module(self) -> str:
        """The feature module it belongs to."""
        return self.path.relative_to(SOURCE).parts[0]

    @property
    def dotted(self) -> str:
        """The name it is imported by."""
        return ".".join(["filamentry", *self.path.relative_to(SOURCE).with_suffix("").parts])

    @cached_property
    def imports(self) -> dict[str, str]:
        """What each imported name stands for, in full."""
        return {
            alias.asname or alias.name: f"{node.module}.{alias.name}"
            for node in ast.walk(self.tree)
            if isinstance(node, ast.ImportFrom)
            for alias in node.names
        }

    def calls(self, home: str, name: str) -> Iterator[Call]:
        """The calls of the function ``name`` from the file ``home``."""
        for call in self._all_calls:
            first, _, rest = call.called.partition(".")
            full = self.imports.get(first, f"{self.dotted}.{first}")

            if f"{full}.{rest}".rstrip(".") == f"{home}.{name}":
                yield call

    @cached_property
    def _all_calls(self) -> list[Call]:
        return list(_calls_in(self.tree, None))


@dataclass(frozen=True)
class Place:
    """Where an expression stands, which decides what its names mean."""

    file: SourceFile
    function: Function | None


def _calls_in(node: ast.AST, function: Function | None) -> Iterator[Call]:
    if isinstance(node, ast.Call):
        yield Call(node, ast.unparse(node.func), function)

    inside = node if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) else function

    for child in ast.iter_child_nodes(node):
        yield from _calls_in(child, inside)


def _source_files() -> list[SourceFile]:
    return [
        SourceFile(path, ast.parse(path.read_text(encoding="utf-8")))
        for path in sorted(SOURCE.rglob("*.py"))
        # The history module itself records nothing.
        if path.relative_to(SOURCE).parts[0] != "activity"
    ]


class ActionReader:
    """Works out which texts an ``action`` can be, through variables and through callers."""

    def __init__(self, files: list[SourceFile]) -> None:
        self.files = files

    def recorded(self) -> Iterator[tuple[str, str, bool]]:
        """Module, action and whether it has a sentence, for every event that is made."""
        for file in self.files:
            for call in file.calls("filamentry.activity.contracts", "ActivityEvent"):
                given = {keyword.arg for keyword in call.node.keywords}
                action = self._argument(call.node, "action", 1)
                assert action is not None and None not in given, self._where(call.node, file)

                has_summary = self._argument(call.node, "summary", 4) is not None
                has_sentence = "sentence" in given and not has_summary

                for value in self._values(action, Place(file, call.function)):
                    yield file.module, value, has_sentence

    def _where(self, node: ast.expr, file: SourceFile) -> str:
        return (
            f"{file.path.relative_to(SOURCE)}:{node.lineno}: can't work out the action. Write it "
            "out, or pass it on as a plain argument."
        )

    @staticmethod
    def _argument(call: ast.Call, name: str, position: int) -> ast.expr | None:
        for keyword in call.keywords:
            if keyword.arg == name:
                return keyword.value

        return call.args[position] if position < len(call.args) else None

    def _values(self, node: ast.expr, place: Place) -> set[str]:
        match node:
            case ast.Constant(value=str(text)):
                return {text}
            case ast.IfExp():
                return self._values(node.body, place) | self._values(node.orelse, place)
            case ast.JoinedStr():
                pieces = [self._values(piece, place) for piece in node.values]
                return {"".join(chosen) for chosen in product(*pieces)}
            case ast.FormattedValue():
                return self._values(node.value, place)
            case ast.Call(func=ast.Name(id="str"), args=[argument]):
                return self._values(argument, place)
            case ast.Attribute(value=ast.Name(id=owner)) if owner in place.file.imports:
                # A member of an enum.
                module, _, name = place.file.imports[owner].rpartition(".")
                values = {str(getattr(getattr(import_module(module), name), node.attr))}
            case ast.Name() if place.function is not None:
                values = self._named(node.id, place.function, place.file)
            case _:
                values = set()

        assert values, self._where(node, place.file)

        return values

    def _named(self, name: str, function: Function, file: SourceFile) -> set[str]:
        parameters = [one.arg for one in [*function.args.posonlyargs, *function.args.args]]
        keyword_only = [one.arg for one in function.args.kwonlyargs]

        if name in parameters or name in keyword_only:
            position = parameters.index(name) if name in parameters else len(parameters)
            return self._passed(name, position, function, file)

        assigned = [value for node in ast.walk(function) for value in _assigned(node, name)]
        place = Place(file, function)

        return {text for value in assigned for text in self._values(value, place)}

    def _passed(self, name: str, position: int, function: Function, home: SourceFile) -> set[str]:
        """What the callers give for this parameter."""
        texts = set()

        for file in self.files:
            for call in file.calls(home.dotted, function.name):
                argument = self._argument(call.node, name, position)
                assert argument is not None, self._where(call.node, file)
                texts |= self._values(argument, Place(file, call.function))

        return texts


def _assigned(node: ast.AST, name: str) -> Iterator[ast.expr]:
    """The expressions this statement can give to a variable."""
    match node:
        case ast.Assign(targets=[target], value=value):
            yield from _matched(target, value, name)
        case ast.For(target=target, iter=ast.Tuple(elts=rows) | ast.List(elts=rows)):
            for row in rows:
                yield from _matched(target, row, name)


def _matched(target: ast.expr, value: ast.expr, name: str) -> Iterator[ast.expr]:
    match target, value:
        case ast.Name(id=found), _ if found == name:
            yield value
        case ast.Tuple(elts=targets), ast.Tuple(elts=values):
            for one_target, one_value in zip(targets, values, strict=True):
                yield from _matched(one_target, one_value, name)


def test_every_recorded_action_has_a_sentence_or_is_still_waiting_for_one() -> None:
    recorded = list(ActionReader(_source_files()).recorded())
    waiting: dict[str, set[str]] = {}

    # One place without a sentence is enough: that action isn't finished yet.
    for module, action, has_sentence in recorded:
        if not has_sentence:
            waiting.setdefault(module, set()).add(action)

    assert recorded
    assert waiting == WITHOUT_SENTENCE
