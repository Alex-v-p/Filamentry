"""Which version of a part fit, and what changed between its versions."""

from typing import Any

from filamentry.ai.answers import Comparison, PrintEvidence, RevisionComparison
from filamentry.library.contracts import ModelContext, PartContext, RevisionContext


def _part_name(context: ModelContext, part: PartContext) -> str | None:
    """Parts are only mentioned when a model has more than one."""
    return part.name if len(context.parts) > 1 else None


def _revision_evidence(
    context: ModelContext, part: PartContext, revision: RevisionContext
) -> dict[str, Any]:
    return {
        "part_name": _part_name(context, part),
        "revision_id": revision.ref.revision_id,
        "label": revision.ref.revision_label,
        "fit": revision.ref.fit,
        "notes": revision.notes,
    }


def _sizes(revision: RevisionContext) -> list[str]:
    return [
        f"{size.size_x:f} × {size.size_y:f} × {size.size_z:f} {size.unit or '(unit unknown)'}"
        for size in revision.geometry
    ]


def _changes(before: RevisionContext | None, after: RevisionContext) -> list[str]:
    if before is None:
        return []

    changes = []

    if after.notes and after.notes != before.notes:
        changes.append(f"Note: {after.notes}")

    if _sizes(before) and _sizes(after) and _sizes(before) != _sizes(after):
        changes.append(f"Size: {', '.join(_sizes(before))} → {', '.join(_sizes(after))}")

    materials = [
        sorted({fact.material for fact in revision.prints if fact.material})
        for revision in (before, after)
    ]

    if all(materials) and materials[0] != materials[1]:
        changes.append(f"Material: {', '.join(materials[0])} → {', '.join(materials[1])}")

    return changes


def unknown_prints_note(context: ModelContext) -> str | None:
    """Prints of the model that may have been of any version, so none is known to be unprinted."""
    count = len(context.prints_with_unknown_contents)

    if not count:
        return None

    prints = "1 print" if count == 1 else f"{count} prints"

    return f"{context.name}: {prints} where the parts aren't known, so of any version."


def lacks_recorded_print(context: ModelContext, part: PartContext) -> bool:
    """Whether some version is known to have no print. False while that is unknown."""
    if context.prints_with_unknown_contents:
        return False

    return any(not revision.prints for revision in part.revisions)


def compare_part(context: ModelContext, part: PartContext) -> Comparison:
    previous: list[RevisionContext | None] = [None, *part.revisions]
    revisions = [
        RevisionComparison(
            **_revision_evidence(context, part, revision),
            prints=[
                PrintEvidence(
                    outcome=fact.outcome,
                    material=fact.material,
                    grams=fact.grams,
                    finished_at=fact.finished_at,
                )
                for fact in revision.prints
            ],
            sizes=_sizes(revision),
            changes=_changes(before, revision),
        )
        for before, revision in zip(previous, part.revisions, strict=False)
    ]

    return Comparison(
        model_id=context.model_id,
        model_name=context.name,
        part_name=_part_name(context, part),
        revisions=revisions,
    )
