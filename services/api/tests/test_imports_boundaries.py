"""What the imports module may know: no plans, no reservations, no printer."""

import ast
from pathlib import Path

import filamentry.imports as imports_module

SOURCE = Path(imports_module.__file__).parent


def _imported(path: Path) -> set[str]:
    names = set()

    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module:
            names |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
        elif isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}

    return names


def _uses(folder: Path, modules: tuple[str, ...]) -> list[str]:
    return [
        f"{path.relative_to(SOURCE)} uses {name}"
        for path in sorted(folder.rglob("*.py"))
        for name in sorted(_imported(path))
        if any(name == module or name.startswith(f"{module}.") for module in modules)
    ]


def test_imports_knows_no_spools_plans_or_printers() -> None:
    """So nothing here can change what an accepted plan reserved (D3, criterion 58)."""
    others = tuple(f"filamentry.{name}" for name in ("spools", "planner", "printer", "ai"))

    assert _uses(SOURCE, others) == []


def test_the_figures_rule_has_no_database_and_no_clock() -> None:
    outside = ("sqlalchemy", "filamentry.core", "filamentry.library", "filamentry.imports.models")

    assert _uses(SOURCE / "figures", outside) == []
