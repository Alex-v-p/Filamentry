"""The AI never calls a version unprinted while a print's parts are unknown (N5)."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.ai import suggestions, tools
from filamentry.library import service as library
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

NOT_EVERY_VERSION = "Sleeve: not every version has a recorded print."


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


def _gaps(context: ModelContext, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setattr(library, "model_context", lambda session, model_id: context)
    asked = tools.Asked(model_id=context.model_id)

    return tools.compare_versions(Session(), tools.ModelArgs(), asked).gaps


def test_a_version_without_a_print_is_only_named_when_that_is_known(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = _model(uuid4())
    unknown = UnknownContentsPrint(
        uuid4(), context.model_id, PrintOutcome.SUCCESS, None, material="PETG"
    )
    unsure = replace(context, prints_with_unknown_contents=(unknown,))

    assert _gaps(context, monkeypatch) == [NOT_EVERY_VERSION]

    [gap] = _gaps(unsure, monkeypatch)
    assert gap != NOT_EVERY_VERSION
    assert "1 print" in gap


def test_a_summary_is_told_about_prints_with_unknown_parts() -> None:
    context = _model(uuid4())
    unknown = UnknownContentsPrint(
        uuid4(), context.model_id, PrintOutcome.FAILED, None, material="PETG"
    )

    data = suggestions.model_data(replace(context, prints_with_unknown_contents=(unknown,)))

    assert data["prints_with_unknown_parts"] == [{"outcome": "failed", "material": "PETG"}]
