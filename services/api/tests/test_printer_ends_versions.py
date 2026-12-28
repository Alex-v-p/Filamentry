"""The AI never calls a version unprinted while a print's parts are unknown (N5)."""

from dataclasses import replace
from uuid import UUID, uuid4

from filamentry.ai import comparisons, suggestions
from filamentry.ai.schemas_ask import line
from filamentry.library.contracts import (
    FitResult,
    ModelContext,
    PartContext,
    PartKind,
    PrintOutcome,
    RevisionContext,
    RevisionRef,
    UnknownContentsPrint,
)

UNKNOWN_REVISION = line("Which revision was on a plate of which the parts aren't known")


def _model(model_id: UUID) -> ModelContext:
    part_id = uuid4()
    revisions = tuple(
        RevisionContext(
            ref=RevisionRef(
                model_id, "Sleeve", part_id, None, uuid4(), label, FitResult.FIT_CONFIRMED
            ),
            notes=None,
            file_names=(),
            geometry=(),
            prints=(),
        )
        for label in ("a", "b")
    )

    return ModelContext(
        model_id=model_id,
        name="Sleeve",
        description=None,
        creator=None,
        origin=None,
        source_url=None,
        licence=None,
        notes=None,
        tags=(),
        aliases=(),
        collections=(),
        parts=(PartContext(part_id, None, 1, PartKind.NEEDED, revisions),),
    )


def test_a_version_without_a_print_is_only_named_when_that_is_known() -> None:
    context = _model(uuid4())
    unknown = UnknownContentsPrint(
        uuid4(), context.model_id, PrintOutcome.SUCCESS, None, material="PETG"
    )
    unsure = replace(context, prints_with_unknown_contents=(unknown,))

    known = comparisons.compare(context, is_demo=False)
    answer = comparisons.compare(unsure, is_demo=False)

    assert known is not None and answer is not None
    assert UNKNOWN_REVISION not in known.not_known
    assert UNKNOWN_REVISION in answer.not_known
    assert all(source.kind != "print" for source in answer.sources)


def test_a_summary_is_told_about_prints_with_unknown_parts() -> None:
    context = _model(uuid4())
    unknown = UnknownContentsPrint(
        uuid4(), context.model_id, PrintOutcome.FAILED, None, material="PETG"
    )

    data = suggestions.model_data(replace(context, prints_with_unknown_contents=(unknown,)))

    assert data["prints_with_unknown_parts"] == [{"outcome": "failed", "material": "PETG"}]
