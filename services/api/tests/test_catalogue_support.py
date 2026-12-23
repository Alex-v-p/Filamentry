"""A library for the catalogue tests. Holds no tests itself.

Models, parts, revisions and plates are real. What the library says about a whole list of models
(``ranked_models``, ``model_summaries``, …) is made up here from those, because the library's own
work on it is not part of this module.
"""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import (
    UNKNOWN,
    Choice,
    Filament,
    FilterChoices,
    LibraryCounts,
    LibraryQuery,
    LibrarySort,
    LicenceGroup,
    NewModel,
    NewPart,
    NewRevision,
    PartKind,
    PrintOutcome,
    Ranking,
    Reason,
    SourceKind,
)
from filamentry.library.schemas import PrintOut
from filamentry.library.schemas_browse import (
    ModelStanding,
    ModelSummary,
    PartStandingOut,
    PreviewState,
)

ADDED_AT = datetime(2026, 1, 1, tzinfo=UTC)

type Colours = Mapping[tuple[str | None, str | None], str | None]

BLACK = ("PETG", "Black")
WHITE = ("PETG", "White")


@dataclass
class MadeModel:
    model_id: UUID
    name: str
    filaments: list[Filament]
    revisions: dict[str | None, UUID]
    has_file: bool
    is_demo: bool
    is_archived: bool = False
    is_favourite: bool = False
    good_prints: int = 0
    last_print: PrintOut | None = None


@dataclass
class MadeLibrary:
    """Its models, the last opened one first."""

    session: Session
    models: list[MadeModel] = field(default_factory=list)
    asked: list[LibraryQuery] = field(default_factory=list)
    archived: list[tuple[list[UUID], bool]] = field(default_factory=list)

    def add(
        self,
        name: str,
        *filaments: tuple[str | None, str | None],
        parts: Mapping[str, PartKind] | None = None,
        quantity: int = 1,
        **details: Any,
    ) -> MadeModel:
        created = library.create_model(self.session, OWNER, NewModel(name))
        part_ids: dict[str | None, UUID] = {None: created.part_id}

        if quantity > 1:
            library.update_part(self.session, OWNER, created.part_id, quantity=quantity)

        if parts:
            part_ids = {
                part: library.add_part(
                    self.session, OWNER, NewPart(created.model_id, part, kind=kind)
                )
                for part, kind in parts.items()
            }

        made = MadeModel(
            model_id=created.model_id,
            name=name,
            filaments=[Filament(material, colour) for material, colour in filaments],
            revisions={part: self.revise(part_id) for part, part_id in part_ids.items()},
            has_file=details.pop("has_file", True),
            is_demo=details.pop("is_demo", False),
            **details,
        )
        self.models.append(made)

        return made

    def revise(self, part_id: UUID, label: str = "1") -> UUID:
        return library.add_revision(self.session, OWNER, NewRevision(part_id, label))

    def plate(
        self,
        model: MadeModel,
        number: str,
        colours: Colours,
        *parts: str,
        source: Provenance = Provenance.SLICER,
        contents: tuple[PlateContent, ...] | None = None,
    ) -> UUID:
        if contents is None:
            contents = tuple(PlateContent(model.revisions[part], 1) for part in parts or (None,))

        return imports.create_plate(
            self.session,
            OWNER,
            NewPlate(
                model_id=model.model_id,
                name=f"Plate {number}",
                contents=contents,
                channels=tuple(
                    ChannelRequirement(
                        channel, material, colour, None, None if grams is None else Decimal(grams)
                    )
                    for channel, ((material, colour), grams) in enumerate(colours.items(), start=1)
                ),
                slicer_plate_id=number,
                provenance=source,
            ),
        )

    # --- What the library answers ---

    def ranked_models(
        self, session: Session, query: LibraryQuery, *, among: Collection[UUID] | None = None
    ) -> Ranking:
        self.asked.append(query)
        found = [
            one
            for one in self.models
            if (among is None or one.model_id in among)
            and (query.include_archived or one.is_archived == query.archived_only)
            and (one.is_favourite or not query.favourites_only)
            and _has_filament(one, query)
        ]

        if query.sort is LibrarySort.NAME:
            found.sort(key=lambda one: one.name)

        return Ranking(tuple(one.model_id for one in found))

    def filter_choices(
        self, session: Session, query: LibraryQuery, *, among: Collection[UUID] | None = None
    ) -> FilterChoices:
        def counts(without: LibraryQuery, labels: Any) -> tuple[Choice, ...]:
            others = self.ranked_models(session, without, among=among)
            left = [one for one in self.models if one.model_id in others.model_ids]
            counted = Counter(label for one in left for label in set(labels(one)))

            return tuple(Choice(label, label, number) for label, number in counted.most_common())

        nothing: tuple[Choice, ...] = ()

        return FilterChoices(
            total=len(self.ranked_models(session, query, among=among).model_ids),
            materials=counts(
                replace(query, materials=()),
                lambda one: [item.material or UNKNOWN for item in one.filaments],
            ),
            colours=counts(
                replace(query, colours=()),
                lambda one: [item.colour_name or UNKNOWN for item in one.filaments],
            ),
            tags=nothing,
            collections=nothing,
            creators=nothing,
            source_kinds=nothing,
            licence_groups=nothing,
            fits=nothing,
            printers=nothing,
            last_results=nothing,
            printed_within=nothing,
            sizes=nothing,
            part_counts=nothing,
        )

    def model_summaries(
        self,
        session: Session,
        model_ids: Sequence[UUID],
        reasons: Mapping[UUID, Sequence[Reason]] | None = None,
    ) -> list[ModelSummary]:
        by_id = {one.model_id: one for one in self.models}

        return [self._summary(by_id[one]) for one in model_ids if one in by_id]

    def _summary(self, made: MadeModel) -> ModelSummary:
        parts = library.parts_of(self.session, made.model_id)
        needed = [part for part in parts if part.kind is PartKind.NEEDED]

        return ModelSummary(
            id=made.model_id,
            name=made.name,
            is_demo=made.is_demo,
            collections=[],
            tags=[],
            favourite=made.is_favourite,
            archived_at=ADDED_AT if made.is_archived else None,
            added_at=ADDED_AT,
            last_opened_at=None,
            creator=None,
            source_kind=SourceKind.FILE_ONLY,
            licence_group=LicenceGroup.UNKNOWN,
            is_simple=len(parts) == 1,
            proven=False,
            standing=ModelStanding(
                needed_parts=len(needed),
                in_use=[
                    PartStandingOut(
                        part_id=part.part_id,
                        part_name=part.name,
                        kind=part.kind,
                        quantity=part.quantity,
                        revision_id=part.best_revision.revision_id if part.best_revision else None,
                        revision_label=None,
                        fit=None,
                        has_failed=False,
                        is_printed=False,
                        trouble=None,
                    )
                    for part in needed
                ],
                parts_fitting=0,
                parts_failed=0,
                parts_poor_fit=0,
                parts_printed=0,
                pieces_missing=False,
                plates_unknown_contents=0,
                failed_unknown_contents=False,
                good_prints=made.good_prints,
                demo_prints=0,
                last_result=None,
                has_file=made.has_file,
                unreadable_file=False,
                has_holes=None,
                same_file_as=[],
            ),
            set_quantity=None,
            revisions_with_file=None,
            filaments=made.filaments,
            size_mm=None,
            preview_state=PreviewState.READY,
            preview_file_id=None,
            last_print=made.last_print,
            reasons=[],
        )


def _has_filament(made: MadeModel, query: LibraryQuery) -> bool:
    return any(
        (not query.materials or (one.material or UNKNOWN) in query.materials)
        and (not query.colours or (one.colour_name or UNKNOWN) in query.colours)
        for one in made.filaments or [Filament(None, None)]
    )


def printed(
    made: MadeModel,
    grams: str | None,
    *,
    copies: int | None = 1,
    outcome: PrintOutcome = PrintOutcome.SUCCESS,
    copies_failed: int = 0,
    revision_id: UUID | None = None,
) -> PrintOut:
    material = made.filaments[0].material if made.filaments else None
    colour = made.filaments[0].colour_name if made.filaments else None

    return PrintOut(
        attempt_id=None,
        revision_id=revision_id or made.revisions[None],
        outcome=outcome,
        copies=copies,
        copies_good=None,
        copies_failed=copies_failed,
        finished_at=ADDED_AT,
        printer_name=None,
        material=material,
        colour_name=colour,
        grams=None if grams is None else Decimal(grams),
        grams_provenance=None,
        plate_grams=None,
        duration_s=None,
        notes=None,
        simulated=False,
    )


@pytest.fixture
def made_library(session: Session, monkeypatch: pytest.MonkeyPatch) -> MadeLibrary:
    made = MadeLibrary(session)
    counts = LibraryCounts(13, 3, 6, 3, 11)

    for name in ("ranked_models", "filter_choices", "model_summaries"):
        monkeypatch.setattr(library, name, getattr(made, name))

    monkeypatch.setattr(library, "library_counts", lambda session: counts)
    monkeypatch.setattr(library, "list_collections", lambda session: [])
    monkeypatch.setattr(library, "list_saved_searches", lambda session: [])

    return made
