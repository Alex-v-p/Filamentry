"""Reads from the source which history entries the code records. Holds no tests itself."""

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from enum import IntEnum
from functools import cached_property
from importlib import import_module
from itertools import product
from pathlib import Path

import filamentry

SOURCE = Path(filamentry.__file__).parent


class SentenceForm(IntEnum):
    """How far the sentence of an entry is from finished; the lowest one counts."""

    MISSING = 0
    # Text without anything to link or mark: a str, or a template without values.
    PLAIN = 1
    # A template with values. Whether those are links and not just names in text is up to the tests
    # of the module that records the entry.
    TYPED = 2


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

    @cached_property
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
            if self.full_name(call.called) == f"{home}.{name}":
                yield call

    def full_name(self, called: str) -> str:
        first, _, rest = called.partition(".")
        full = self.imports.get(first, f"{self.dotted}.{first}")

        return f"{full}.{rest}".rstrip(".")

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


@dataclass(frozen=True)
class Given:
    """An expression and where it stands."""

    node: ast.expr
    place: Place


@dataclass(frozen=True)
class Recorded:
    """An action that some place in the code records."""

    module: str
    action: str
    sentence: SentenceForm


def source_files() -> list[SourceFile]:
    return [
        SourceFile(path, ast.parse(path.read_text(encoding="utf-8")))
        for path in sorted(SOURCE.rglob("*.py"))
    ]


class ActionReader:
    """Works out which actions are recorded and how their sentences are written.

    It follows variables, the callers of a helper and the functions that make a sentence. What it
    can't follow fails with the place to write more plainly.
    """

    def __init__(self, files: list[SourceFile]) -> None:
        self.files = files

    def recorded(self) -> Iterator[Recorded]:
        """Every event that is made, once for each caller of a helper that makes it."""
        for file in self.files:
            # The history module itself records nothing.
            if file.module == "activity":
                continue

            for call in file.calls("filamentry.activity.contracts", "ActivityEvent"):
                place = Place(file, call.function)
                action = self._argument(call.node, "action", 1)
                sentence = self._argument(call.node, "sentence")
                assert action is not None, self._where(call.node, file)
                assert all(keyword.arg for keyword in call.node.keywords), self._where(
                    call.node, file
                )

                pairs = self._as_called(
                    Given(action, place), None if sentence is None else Given(sentence, place)
                )

                for one_action, one_sentence in pairs:
                    form = self._form(one_sentence)

                    for value in self._values(one_action.node, one_action.place):
                        yield Recorded(file.module, value, form)

    # --- How a sentence is written ---

    def _as_called(
        self, action: Given, sentence: Given | None
    ) -> Iterator[tuple[Given, Given | None]]:
        """The action together with the sentence that the same caller of a helper gives."""
        if _is_parameter(action):
            helper = action.place
        elif sentence is not None and _is_parameter(sentence):
            helper = sentence.place
        else:
            yield action, sentence
            return

        for caller in self._callers(helper):
            handed_action = self._handed_on(action, helper, caller)
            handed_sentence = sentence and self._handed_on(sentence, helper, caller)

            yield from self._as_called(handed_action, handed_sentence)

    def _callers(self, helper: Place) -> list[tuple[Call, SourceFile]]:
        assert helper.function is not None
        callers = [
            (call, file)
            for file in self.files
            for call in file.calls(helper.file.dotted, helper.function.name)
        ]
        assert callers, f"{helper.file.dotted}.{helper.function.name} is never called by its name."

        return callers

    def _handed_on(self, given: Given, helper: Place, caller: tuple[Call, SourceFile]) -> Given:
        """What the caller passes for a parameter of the helper; anything else stays as it is."""
        if given.place != helper or not _is_parameter(given):
            return given

        assert isinstance(given.node, ast.Name)
        assert helper.function is not None
        call, file = caller
        name = given.node.id
        argument = self._argument(call.node, name, _position(helper.function, name))

        if argument is not None:
            return Given(argument, Place(file, call.function))

        default = _default(helper.function, name)
        assert default is not None, self._where(call.node, file)

        return Given(default, helper)

    def _form(self, sentence: Given | None) -> SentenceForm:
        """The weakest form that it can have."""
        if sentence is None:
            return SentenceForm.MISSING

        return min(self._form_of(origin) for origin in self._origins(sentence))

    def _form_of(self, origin: Given) -> SentenceForm:
        match origin.node:
            case ast.Constant(value=None):
                return SentenceForm.MISSING
            case ast.Constant() | ast.JoinedStr() | ast.BinOp():
                return SentenceForm.PLAIN
            case ast.TemplateStr(values=pieces):
                has_values = any(isinstance(piece, ast.Interpolation) for piece in pieces)
                return SentenceForm.TYPED if has_values else SentenceForm.PLAIN
            case ast.Call() if self._makes_text(origin):
                return SentenceForm.PLAIN

        raise AssertionError(
            f"{self._line(origin.node, origin.place.file)}: can't work out how this sentence is "
            'written. Use t"…" here, or a function of ours that returns one.'
        )

    def _origins(self, given: Given, followed: frozenset[int] = frozenset()) -> Iterator[Given]:
        """The expressions where a value is written, seen from where it is used.

        ``followed`` are the expressions on the way here. One that leads back to itself, as in
        ``row = still_open(row)``, is written nowhere new.
        """
        node, place = given.node, given.place

        if id(node) in followed:
            return

        followed |= {id(node)}

        match node:
            case ast.IfExp():
                found = [Given(node.body, place), Given(node.orelse, place)]
            case ast.Name() if _is_parameter(given):
                found = [self._handed_on(given, place, caller) for caller in self._callers(place)]
            case ast.Name():
                scope = place.function or place.file.tree
                found = [
                    Given(value, place)
                    for statement in ast.walk(scope)
                    for value in _assigned(statement, node.id)
                ]
            case ast.Attribute():
                # A field of an object that a function made: ``words.sentence``.
                found = [
                    Given(value, made.place)
                    for made in self._origins(Given(node.value, place), followed)
                    if isinstance(made.node, ast.Call)
                    if (value := self._argument(made.node, node.attr)) is not None
                ]
            case ast.Call() if not self._makes_text(given):
                found = self._returned(given)
            case _:
                found = []

        if not found:
            yield given

        for one in found:
            yield from self._origins(one, followed)

    def _returned(self, call: Given) -> list[Given]:
        maker = self._maker(call)

        if maker is None or maker.function is None:
            return []

        return [
            Given(node.value, maker)
            for node in ast.walk(maker.function)
            if isinstance(node, ast.Return) and node.value is not None
        ]

    def _makes_text(self, call: Given) -> bool:
        maker = self._maker(call)

        if maker is None or maker.function is None or maker.function.returns is None:
            return False

        return ast.unparse(maker.function.returns) == "str"

    def _maker(self, call: Given) -> Place | None:
        """The function of ours that is called."""
        assert isinstance(call.node, ast.Call)
        full_name = call.place.file.full_name(ast.unparse(call.node.func))

        for file in self.files:
            for node in file.tree.body:
                if (
                    isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                    and f"{file.dotted}.{node.name}" == full_name
                ):
                    return Place(file, node)

        return None

    # --- Which texts an action can be ---

    def _where(self, node: ast.expr, file: SourceFile) -> str:
        return (
            f"{self._line(node, file)}: can't work out the action. Write it out, or pass it on as "
            "a plain argument."
        )

    @staticmethod
    def _line(node: ast.expr, file: SourceFile) -> str:
        return f"{file.path.relative_to(SOURCE)}:{node.lineno}"

    @staticmethod
    def _argument(call: ast.Call, name: str, position: int | None = None) -> ast.expr | None:
        for keyword in call.keywords:
            if keyword.arg == name:
                return keyword.value

        if position is None or position >= len(call.args):
            return None

        return call.args[position]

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
        if name in _parameters(function):
            return self._passed(name, function, file)

        assigned = [value for node in ast.walk(function) for value in _assigned(node, name)]
        place = Place(file, function)

        return {text for value in assigned for text in self._values(value, place)}

    def _passed(self, name: str, function: Function, home: SourceFile) -> set[str]:
        """What the callers give for this parameter."""
        texts = set()

        for file in self.files:
            for call in file.calls(home.dotted, function.name):
                argument = self._argument(call.node, name, _position(function, name))
                assert argument is not None, self._where(call.node, file)
                texts |= self._values(argument, Place(file, call.function))

        return texts


def _parameters(function: Function) -> list[str]:
    arguments = function.args

    return [one.arg for one in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]]


def _position(function: Function, name: str) -> int | None:
    """None for a parameter that is only given by name."""
    by_position = [one.arg for one in [*function.args.posonlyargs, *function.args.args]]

    return by_position.index(name) if name in by_position else None


def _default(function: Function, name: str) -> ast.expr | None:
    arguments = function.args
    by_position = [*arguments.posonlyargs, *arguments.args]
    without = len(by_position) - len(arguments.defaults)
    defaults: list[tuple[ast.arg, ast.expr | None]] = [
        *zip(by_position[without:], arguments.defaults, strict=True),
        *zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True),
    ]

    return next((default for one, default in defaults if one.arg == name), None)


def _is_parameter(given: Given) -> bool:
    function = given.place.function

    return (
        function is not None
        and isinstance(given.node, ast.Name)
        and given.node.id in _parameters(function)
    )


def _assigned(node: ast.AST, name: str) -> Iterator[ast.expr]:
    """The expressions this statement can give to a variable."""
    match node:
        case ast.Assign(targets=[target], value=value):
            yield from _matched(target, value, name)
        case ast.AnnAssign(target=ast.Name(id=found), value=ast.expr() as value) if found == name:
            yield value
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
