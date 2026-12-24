"""What the filters and orders need to know about every model, read in a few queries for all.

A library holds hundreds of models, so the filters run here and not in SQL: each rule then stands
once, for the list, its counts and a saved search.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from filamentry.library.contracts import (
    RECENTLY_OPENED,
    Filament,
    FitResult,
    FitState,
    LicenceGroup,
    ResultChoice,
    SourceKind,
)
from filamentry.library.filaments import needed_filaments
from filamentry.library.files import file_facts
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.models import (
    CollectionMember,
    Model,
    ModelFile,
    SourceLink,
    Tag,
    TagName,
)
from filamentry.library.outcomes import ModelPrint, load_prints
from filamentry.library.sizes import longest_of_model
from filamentry.library.standings import (
    PartStanding,
    load_standings,
    model_is_proven,
    needed_parts,
)
from filamentry.library.text import fold, words

# Names in Dutch order, without capitals and with numbers by value (migration 0003).
NAME_ORDER = "library_names"

_OWN_DESIGN = "own design"
_NO_COMMERCIAL_USE = (
    {"nc"},
    {"noncommercial"},
    {"non", "commercial"},
    {"personal", "use"},
)


@dataclass(frozen=True)
class ModelTraits:
    id: UUID
    is_demo: bool
    is_archived: bool
    is_favourite: bool
    # Among the last 30 models that were opened and aren't archived.
    is_recent: bool
    added_at: datetime
    updated_at: datetime
    opened_at: datetime | None

    tag_ids: frozenset[UUID]
    collection_ids: frozenset[UUID]
    creator: str | None
    source_kind: SourceKind
    licence_group: LicenceGroup

    filaments: tuple[Filament, ...]
    longest_mm: Decimal | None
    part_count: int
    fit: FitState

    # Of the prints that count for this model.
    printers: frozenset[str | None]
    last_printed_at: datetime | None
    last_print_is_demo: bool
    last_result: ResultChoice


def licence_group(licence: str | None, origin: str | None) -> LicenceGroup:
    """Every licence that forbids commercial use is "Not for sale"."""
    known = fold(licence or "")

    if known == _OWN_DESIGN or (not known and fold(origin or "") == _OWN_DESIGN):
        return LicenceGroup.OWN_WORK

    if known in ("", "unknown"):
        return LicenceGroup.UNKNOWN

    in_licence = set(words(known))

    if any(phrase <= in_licence for phrase in _NO_COMMERCIAL_USE):
        return LicenceGroup.NOT_FOR_SALE

    return LicenceGroup.CREDIT_MAKER


def source_kind(model: Model, *, has_link: bool, has_file: bool) -> SourceKind:
    if licence_group(model.licence, model.origin) is LicenceGroup.OWN_WORK:
        return SourceKind.OWN_DESIGN

    if fold(model.origin or "") == _OWN_DESIGN:
        return SourceKind.OWN_DESIGN

    if has_link:
        return SourceKind.WEB_LINK

    return SourceKind.FILE_ONLY if has_file else SourceKind.UNKNOWN


def fit_state(parts: Sequence[PartStanding]) -> FitState:
    """A revision that was printed and only ever failed counts as failed, also without a verdict."""
    if model_is_proven(parts):
        return FitState.FITS

    is_bad = any(
        item.fit is FitResult.POOR_FIT or item.has_failed
        for part in needed_parts(parts)
        if not part.is_proven
        for item in part.live_revisions
    )

    return FitState.POOR_OR_FAILED if is_bad else FitState.NOT_CHECKED


def _last_print(prints: Sequence[ModelPrint]) -> tuple[datetime | None, bool, ResultChoice]:
    if not prints:
        return None, False, ResultChoice.NEVER

    newest = prints[-1]

    return newest.records[0].finished_at, newest.simulated, ResultChoice(newest.result)


def _ids_by_model(rows: Iterable[Any]) -> Mapping[UUID, set[UUID]]:
    by_model: dict[UUID, set[UUID]] = defaultdict(set)

    for model_id, other_id in rows:
        by_model[model_id].add(other_id)

    return by_model


def load_traits(session: Session) -> list[ModelTraits]:
    """All models, also archived ones, by name and then by the day they were added.

    Every other order starts from this one, so that equal models stand by name (D1, "Sort").
    """
    has_link = exists().where(SourceLink.model_id == Model.id)
    rows = session.execute(
        select(Model, has_link).order_by(
            func.lower(Model.name).collate(NAME_ORDER), Model.created_at, Model.id
        )
    ).all()
    ids = [model.id for model, _ in rows]

    standings = load_standings(session, ids)
    prints = load_prints(session, ids)
    filaments = needed_filaments(session, ids)
    files: dict[UUID, list[ModelFile]] = defaultdict(list)

    for file in session.scalars(select(ModelFile).order_by(ModelFile.created_at, ModelFile.id)):
        files[file.model_id].append(file)

    facts = file_facts(session, [one.stored_file_id for some in files.values() for one in some])
    tags = _ids_by_model(
        session.execute(
            select(Tag.model_id, TagName.id)
            .join(TagName, TagName.key == Tag.key)
            .where(Tag.state.in_(VISIBLE_TAG_STATES))
        ).all()
    )
    collections = _ids_by_model(
        session.execute(select(CollectionMember.model_id, CollectionMember.collection_id)).all()
    )
    recent = _recently_opened([model for model, _ in rows])
    traits = []

    for model, is_linked in rows:
        parts = standings.get(model.id, [])
        own_prints = prints.get(model.id, [])
        last_printed_at, last_print_is_demo, last_result = _last_print(own_prints)
        traits.append(
            ModelTraits(
                id=model.id,
                is_demo=model.is_demo,
                is_archived=model.archived_at is not None,
                is_favourite=model.favourited_at is not None,
                is_recent=model.id in recent,
                added_at=model.created_at,
                updated_at=model.updated_at,
                opened_at=model.last_opened_at,
                tag_ids=frozenset(tags.get(model.id, ())),
                collection_ids=frozenset(collections.get(model.id, ())),
                creator=(model.creator or "").strip() or None,
                source_kind=source_kind(model, has_link=is_linked, has_file=bool(files[model.id])),
                licence_group=licence_group(model.licence, model.origin),
                filaments=filaments[model.id],
                longest_mm=longest_of_model(
                    needed_parts(parts), files[model.id], facts, part_count=len(parts)
                ),
                part_count=len(parts),
                fit=fit_state(parts),
                printers=frozenset(
                    record.printer_name for one in own_prints for record in one.records
                ),
                last_printed_at=last_printed_at,
                last_print_is_demo=last_print_is_demo,
                last_result=last_result,
            )
        )

    return traits


def _recently_opened(models: Sequence[Model]) -> set[UUID]:
    opened = [
        (model.last_opened_at, model.id)
        for model in models
        if model.last_opened_at is not None and model.archived_at is None
    ]

    return {model_id for _, model_id in sorted(opened, reverse=True)[:RECENTLY_OPENED]}
