"""Adding prints to the planning list. Nothing is reserved.

One item is a project of a model with one part, or more copies in its open project. Both change the
model's projects, so both lock the model first. Whatever is about spools and figures belongs to
``spools`` and ``imports``; here is only what a planned print needs before it can be planned.
Services never commit.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, NoReturn
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    ActivityEvent,
    Actor,
    LinkedItem,
    NamePart,
)
from filamentry.activity.sentences import change, counted
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    FilamentChoice,
    NotPlannable,
    PlanFigures,
    PlateRequirement,
)
from filamentry.library import service as library
from filamentry.library.contracts import PartInfo
from filamentry.library.schemas_browse import ModelSummary
from filamentry.planner.contracts import (
    ChosenSpool,
    ItemRefusal,
    NewPlanItem,
    PlanItemRef,
    PlannedSpool,
)
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.projects import (
    PROJECT,
    STILL_RESERVED,
    lock_model,
    model_item,
    plate_value,
)
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock

MOST_COPIES = 99

_BY_STATE = {
    None: ItemRefusal.NO_ESTIMATE,
    EstimateState.OLD: ItemRefusal.OLD_ESTIMATE,
    EstimateState.NOT_CONFIRMED: ItemRefusal.NOT_CONFIRMED,
    EstimateState.COULDNT_COMPARE: ItemRefusal.COULDNT_COMPARE,
    EstimateState.INCOMPLETE: ItemRefusal.INCOMPLETE_ESTIMATE,
}
_ESTIMATE_DETAILS = {
    ItemRefusal.NO_ESTIMATE: "has no estimate yet.",
    ItemRefusal.OLD_ESTIMATE: "has an old estimate. Slice it again.",
    ItemRefusal.NOT_CONFIRMED: "has an estimate that you haven't confirmed yet.",
    ItemRefusal.COULDNT_COMPARE: "has an estimate that couldn't be compared. Slice it again.",
    ItemRefusal.INCOMPLETE_ESTIMATE: "needs the grams of every colour and the print time.",
}


# --- Adding ---------------------------------------------------------------------------------------


def add_item(session: Session, actor: Actor, item: NewPlanItem) -> PlanItemRef:
    """Adds these plates, once per set, or refuses with an ``ItemRefusal`` and adds nothing.

    Each call adds: the caller keeps a repeated request apart with ``run_once``.
    """
    _check_request(item)
    # Two devices that add the same model wait for each other, so they fill one project.
    lock_model(session, item.model_id)

    model, part = _model_to_print(session, item)
    of_model = imports.plates_for_model(session, item.model_id)
    plates = _plates_to_print(of_model, item)
    is_demo = model.is_demo and printer.source_state(session).kind is SourceKind.DEMO
    choices = _ItemChoices(session, item, is_demo=is_demo)
    # Per plate one list of spools for each set.
    chosen = {plate.plate_id: choices.per_set(plate) for plate in plates}

    project = _open_project(session, model.id)
    is_new = project is None

    if project is None:
        project = ProjectRow(model_id=model.id, sets=item.sets)
        session.add(project)
        session.flush()

    before = _copies_of(session, project.id)
    put_back = _clear_removed_plates(session, project.id, item.plate_ids)
    _write_part(session, project.id, part)
    runs = _add_runs(session, project.id, plates, chosen, put_back, is_demo=is_demo)
    after = _copies_of(session, project.id)

    # A new project has them already. More of only some plates finishes no other model.
    if not is_new and before.keys() <= set(item.plate_ids):
        project.sets += item.sets

    # A new version, also when only another plate was added.
    project.updated_at = utc_now()
    session.flush()

    _record_added(session, actor, project, model, plates, before, after, put_back, is_new=is_new)
    _record_approvals(session, actor, project, model, choices, has_one_plate=len(of_model) == 1)

    return PlanItemRef(project.id, tuple(run.id for run in runs))


def _check_request(item: NewPlanItem) -> None:
    if not 1 <= item.sets <= MOST_COPIES:
        raise InvalidInputError(f"Choose 1 to {MOST_COPIES} copies.")

    if not item.plate_ids or len(set(item.plate_ids)) != len(item.plate_ids):
        raise InvalidInputError("Choose at least one plate, and each plate once.")

    places = [(one.plate_id, one.channel, one.set_number) for one in item.spools]

    if len(set(places)) != len(places):
        raise InvalidInputError("Choose one spool per colour.")

    for one in item.spools:
        is_known_set = one.set_number is None or 1 <= one.set_number <= item.sets

        if one.plate_id not in item.plate_ids or not is_known_set:
            raise InvalidInputError("A spool is chosen for a print that isn't added.")


def _refuse(code: ItemRefusal, detail: str, **context: Any) -> NoReturn:
    raise ConflictError(detail, code=code, context=context)


def _refuse_plate(code: ItemRefusal, plate: PlateRequirement, detail: str, **more: Any) -> NoReturn:
    _refuse(
        code, f"{plate.name} {detail}", plate_id=str(plate.plate_id), plate_name=plate.name, **more
    )


def _model_to_print(session: Session, item: NewPlanItem) -> tuple[ModelSummary, PartInfo]:
    summaries = library.model_summaries(session, [item.model_id])

    if not summaries:
        raise NotFoundError("This model does not exist.")

    [model] = summaries

    if model.archived_at is not None:
        _refuse(ItemRefusal.MODEL_ARCHIVED, "This model is archived. Put it back first.")

    if not model.is_simple:
        _refuse(ItemRefusal.SEVERAL_PARTS, "Choose which parts to print first.")

    [part] = library.parts_of(session, item.model_id)
    in_use = part.best_revision

    # ASSUMPTION(older-revision): a plate prints the revision in use, and ``imports`` only gives
    # figures for that one. Printing an older one waits for the project's own answer about it.
    if in_use is None or item.revision_id not in (None, in_use.revision_id):
        _refuse(ItemRefusal.REVISION_NOT_IN_USE, "Another revision is in use now.")

    return model, part


def _plates_to_print(
    of_model: Sequence[PlateRequirement], item: NewPlanItem
) -> list[PlateRequirement]:
    """In the order of the slicer, whatever the order of the request."""
    plates = [plate for plate in of_model if plate.plate_id in item.plate_ids]
    gone = set(item.plate_ids) - {plate.plate_id for plate in plates}

    if gone:
        _refuse(
            ItemRefusal.PLATE_GONE,
            "One of these plates isn't there any more.",
            plate_id=str(min(gone)),
        )

    return plates


# --- Figures and spools ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Approval:
    plate: PlateRequirement
    instead_of: FilamentChoice
    choice: PlannedSpool


class _ItemChoices:
    """Checks the spools of one item together with the figures that go with them."""

    def __init__(self, session: Session, item: NewPlanItem, *, is_demo: bool) -> None:
        self._session = session
        self._item = item
        self._is_demo = is_demo
        self.stock = {
            stock.spool_id: stock
            for stock in spools.list_stock(session, sorted({one.spool_id for one in item.spools}))
        }
        # Once per plate, colour and filament.
        self.approvals: dict[tuple[UUID, int, FilamentChoice], _Approval] = {}
        self._figures: dict[tuple[UUID, tuple[FilamentChoice, ...] | None], PlanFigures] = {}

    def per_set(self, plate: PlateRequirement) -> list[tuple[PlannedSpool, ...]]:
        return [self._for_set(plate, number) for number in range(1, self._item.sets + 1)]

    def _for_set(self, plate: PlateRequirement, set_number: int) -> tuple[PlannedSpool, ...]:
        chosen = self._chosen_for(plate.plate_id, set_number)
        needed = _filaments_of(plate)
        planned: dict[int, PlannedSpool] = {}

        for channel, choice in sorted(chosen.items()):
            # With figures only for another filament nobody knows what the plate itself has.
            if needed and channel not in needed:
                raise InvalidInputError(f"{plate.name} doesn't have this colour.")

            spool = self._usable_spool(choice)
            own = needed.get(channel, FilamentChoice(None, None))
            approved = _other_filament(own, spool)
            planned[channel] = PlannedSpool(channel, choice.spool_id, approved)

            if approved is not None:
                self._approve(plate, own, choice, planned[channel])

        self._check_figures(plate, needed, planned)

        return tuple(planned.values())

    def _chosen_for(self, plate_id: UUID, set_number: int) -> dict[int, ChosenSpool]:
        of_plate = [one for one in self._item.spools if one.plate_id == plate_id]
        for_all = {one.channel: one for one in of_plate if one.set_number is None}
        for_this = {one.channel: one for one in of_plate if one.set_number == set_number}

        return for_all | for_this

    def _usable_spool(self, choice: ChosenSpool) -> SpoolStock:
        spool = self.stock.get(choice.spool_id)

        if spool is None:
            _refuse(
                ItemRefusal.SPOOL_GONE,
                "This spool isn't there any more.",
                spool_id=str(choice.spool_id),
            )

        about = {"spool_id": str(spool.spool_id), "spool_name": spool.label}

        if spool.retired:
            _refuse(ItemRefusal.SPOOL_USED_UP, f"{spool.label} is used up.", **about)

        if spool.simulated != self._is_demo:
            detail = (
                "A sample print uses sample spools only."
                if self._is_demo
                else f"{spool.label} is a sample spool. Choose one of your own."
            )
            _refuse(ItemRefusal.OTHER_KIND_OF_SPOOL, detail, **about)

        return spool

    def _approve(
        self,
        plate: PlateRequirement,
        own: FilamentChoice,
        choice: ChosenSpool,
        planned: PlannedSpool,
    ) -> None:
        assert planned.approved is not None  # noqa: S101 - the caller only asks about another one

        if not choice.is_approved:
            _refuse_plate(
                ItemRefusal.FILAMENT_NOT_APPROVED,
                plate,
                "is made for another filament than this spool has.",
                channel=choice.channel,
                spool_id=str(choice.spool_id),
            )

        key = (plate.plate_id, choice.channel, planned.approved)
        self.approvals.setdefault(key, _Approval(plate, own, planned))

    def _check_figures(
        self,
        plate: PlateRequirement,
        needed: Mapping[int, FilamentChoice],
        planned: Mapping[int, PlannedSpool],
    ) -> None:
        """Only current and complete figures can be planned, made for these filaments."""
        # Without figures of its own nobody knows the plate's filament: the spools fill it in (D2).
        is_told_by_spools = plate.estimate_id is None and bool(planned)
        other = {number: one.approved for number, one in planned.items() if one.approved}
        filaments: tuple[FilamentChoice, ...] | None = None

        if is_told_by_spools:
            filaments = tuple(_filament_on(self.stock[one.spool_id]) for one in planned.values())
        elif other:
            filaments = tuple(other.get(number, own) for number, own in needed.items())

        key = (plate.plate_id, filaments)

        if key not in self._figures:
            self._figures[key] = self._current_figures(plate, filaments)

        if is_told_by_spools:
            self._check_channels(plate, self._figures[key], planned)

        if any(
            None in (own.material, own.colour_name) and number not in planned
            for number, own in needed.items()
        ):
            _refuse_plate(ItemRefusal.SPOOL_NEEDED, plate, "has an unknown colour. Choose a spool.")

    def _check_channels(
        self,
        plate: PlateRequirement,
        figures: PlanFigures,
        planned: Mapping[int, PlannedSpool],
    ) -> None:
        """Figures are found by their filaments, whatever the order. Each has its own channel."""
        made_for = _filaments_of(figures)
        is_same = made_for.keys() == planned.keys() and all(
            _other_filament(made_for[number], self.stock[one.spool_id]) is None
            for number, one in planned.items()
        )

        if not is_same:
            _refuse_other_filament(plate)

    def _current_figures(
        self, plate: PlateRequirement, filaments: tuple[FilamentChoice, ...] | None
    ) -> PlanFigures:
        figures = imports.figures_for_new_plan(
            self._session,
            [plate.plate_id],
            filaments=None if filaments is None else {plate.plate_id: filaments},
        )[plate.plate_id]

        if isinstance(figures, NotPlannable):
            has_any = plate.estimate_id is not None or bool(plate.beside)

            if filaments is not None and figures.state is None and has_any:
                _refuse_other_filament(plate)

            code = _BY_STATE[figures.state]
            _refuse_plate(code, plate, _ESTIMATE_DETAILS[code])

        grams = [channel.grams for channel in figures.channels]
        # The total says enough for one colour, also when the file doesn't name it.
        is_total_enough = len(grams) <= 1 and figures.total_grams is not None
        has_grams = is_total_enough or (bool(grams) and None not in grams)

        if figures.duration_s is None or not has_grams:
            code = ItemRefusal.INCOMPLETE_ESTIMATE
            _refuse_plate(code, plate, _ESTIMATE_DETAILS[code])

        return figures


def _refuse_other_filament(plate: PlateRequirement) -> NoReturn:
    _refuse_plate(
        ItemRefusal.NO_ESTIMATE_FOR_FILAMENT, plate, "has no estimate for this filament yet."
    )


def _filaments_of(figures: PlateRequirement | PlanFigures) -> dict[int, FilamentChoice]:
    """The filaments of a plate's own figures, or of these, by channel. A known 0 g isn't used.

    When only the total is known there is one filament that nobody knows. A plate without any
    figures of its own has none.
    """
    used = [channel for channel in figures.channels if channel.grams != 0]

    if not used and figures.total_grams is not None:
        return {1: FilamentChoice(None, None)}

    return {channel.channel: _filament(channel) for channel in used}


def _filament(channel: ChannelRequirement) -> FilamentChoice:
    return FilamentChoice(
        channel.material, imports.colour_name(channel.colour_name, channel.colour_hex)
    )


def _filament_on(spool: SpoolStock) -> FilamentChoice:
    return FilamentChoice(spool.material, imports.colour_name(spool.colour_name, spool.colour_hex))


def _other_filament(own: FilamentChoice, spool: SpoolStock) -> FilamentChoice | None:
    """The filament of the spool, when it isn't the plate's own.

    What isn't known on either side is no difference: the owner's spool fills it in (D2).
    """
    on_spool = _filament_on(spool)
    differs = _is_other_name(own.material, on_spool.material) or _is_other_name(
        own.colour_name, on_spool.colour_name
    )

    return on_spool if differs else None


def _is_other_name(one: str | None, other: str | None) -> bool:
    return one is not None and other is not None and one.casefold() != other.casefold()


# --- Storing --------------------------------------------------------------------------------------


def _open_project(session: Session, model_id: UUID) -> ProjectRow | None:
    """The oldest open one, locked."""
    return session.scalars(
        select(ProjectRow)
        .where(ProjectRow.model_id == model_id, ProjectRow.state == "open")
        .order_by(ProjectRow.created_at, ProjectRow.id)
        .limit(1)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()


def _copies_of(session: Session, project_id: UUID) -> dict[UUID, int]:
    rows = session.scalars(
        select(ProjectPlateRow).where(
            ProjectPlateRow.project_id == project_id, ProjectPlateRow.is_removed.is_(False)
        )
    )

    return {row.plate_id: row.copies for row in rows}


def _clear_removed_plates(
    session: Session, project_id: UUID, plate_ids: Sequence[UUID]
) -> dict[UUID, int]:
    """Those of these plates that were removed from the project, each with the copies that it
    starts again with: only those that have a print by now.

    Their planned prints were only kept for Undo. One that holds filament or has a print stays,
    because other modules refer to it. The copies that are added now use the former first.
    """
    printed: dict[UUID, int] = {}
    removed = session.scalars(
        select(ProjectPlateRow).where(
            ProjectPlateRow.project_id == project_id,
            ProjectPlateRow.plate_id.in_(plate_ids),
            ProjectPlateRow.is_removed,
        )
    ).all()

    for row in removed:
        tries: defaultdict[int, list[RunRow]] = defaultdict(list)

        for run in session.scalars(
            select(RunRow)
            .where(RunRow.project_id == project_id, RunRow.plate_id == row.plate_id)
            .order_by(RunRow.copy_number, RunRow.try_number)
        ):
            tries[run.copy_number].append(run)

        run_ids = [run.id for runs in tries.values() for run in runs]
        started = {one.planned_run_id for one in printer.attempts_for_runs(session, run_ids)}
        holding = {
            run_id
            for run_id, held in spools.reservations_for_runs(session, run_ids).items()
            if any(one.state in STILL_RESERVED for one in held)
        }
        with_print = [runs for runs in tries.values() if any(one.id in started for one in runs)]
        only_holding = [
            runs
            for runs in tries.values()
            if runs not in with_print and any(one.id in holding for one in runs)
        ]
        kept = [*with_print, *only_holding]

        for runs in tries.values():
            if runs not in kept:
                for run in runs:
                    session.delete(run)

        printed[row.plate_id] = len(with_print)

        if kept:
            row.is_removed = False
            _number_again(session, dict(enumerate(kept, start=1)))
        else:
            session.delete(row)

    session.flush()

    return printed


def _number_again(session: Session, copies: Mapping[int, Sequence[RunRow]]) -> None:
    """By their new number. In two steps, because no two may have the same number meanwhile."""
    highest = max(*copies, *(run.copy_number for runs in copies.values() for run in runs))

    for aside in (highest, 0):
        session.flush()

        for number, runs in copies.items():
            for run in runs:
                run.copy_number = number + aside

    session.flush()


def _write_part(session: Session, project_id: UUID, part: PartInfo) -> None:
    """Only once: more copies never change what the project is made with.

    Whether it goes on with a revision that came into use since is the owner's answer.
    """
    assert part.best_revision is not None  # noqa: S101 - checked before anything is stored
    row = session.scalars(
        select(ProjectPartRow).where(
            ProjectPartRow.project_id == project_id, ProjectPartRow.part_id == part.part_id
        )
    ).one_or_none()

    if row is None:
        session.add(
            ProjectPartRow(
                project_id=project_id,
                part_id=part.part_id,
                revision_id=part.best_revision.revision_id,
                needed=part.quantity,
                kind=part.kind.value,
            )
        )


def _add_runs(
    session: Session,
    project_id: UUID,
    plates: Sequence[PlateRequirement],
    chosen: Mapping[UUID, Sequence[tuple[PlannedSpool, ...]]],
    put_back: Mapping[UUID, int],
    *,
    is_demo: bool,
) -> list[RunRow]:
    """Set by set, so that the first finished model comes first.

    Copy numbers of a plate have no gaps. One above the plate's copies is no longer asked for, but
    still holds filament for the accepted plan: the next copy uses it again.
    """
    rows = {
        row.plate_id: row
        for row in session.scalars(
            select(ProjectPlateRow).where(ProjectPlateRow.project_id == project_id)
        )
    }
    spare: dict[tuple[UUID, int], RunRow] = {}
    copies_before: dict[UUID, int] = {}
    position = max((row.position for row in rows.values()), default=0)

    for plate in plates:
        added = len(chosen[plate.plate_id])
        row = rows.get(plate.plate_id)
        already = 0 if row is None else put_back.get(plate.plate_id, row.copies)
        copies_before[plate.plate_id] = already
        spare |= _spare_runs(
            session, project_id, plate.plate_id, already, already + added, is_demo=is_demo
        )

        if already + added > MOST_COPIES:
            _refuse_plate(
                ItemRefusal.TOO_MANY_COPIES,
                plate,
                f"can be printed at most {MOST_COPIES} times.",
                most_sets=MOST_COPIES - already,
            )

        if row is None:
            position += 1
            session.add(
                ProjectPlateRow(
                    project_id=project_id, plate_id=plate.plate_id, copies=added, position=position
                )
            )
        else:
            row.copies = already + added

    runs = []

    for index in range(len(chosen[plates[0].plate_id])):
        for plate in plates:
            copy_number = copies_before[plate.plate_id] + index + 1
            run = spare.get((plate.plate_id, copy_number)) or RunRow(
                project_id=project_id,
                plate_id=plate.plate_id,
                copy_number=copy_number,
                is_demo=is_demo,
            )
            run.chosen_spools = [_stored(one) for one in chosen[plate.plate_id][index]]
            runs.append(run)

    session.add_all(runs)
    session.flush()

    return runs


def _spare_runs(
    session: Session,
    project_id: UUID,
    plate_id: UUID,
    already: int,
    wanted: int,
    *,
    is_demo: bool,
) -> dict[tuple[UUID, int], RunRow]:
    """The planned prints above the plate's copies that can be used again, by plate and copy.

    One of the other kind can't: a sample print uses sample spools. It keeps its filament, and
    gets a number above the ``wanted`` copies.
    """
    copies: defaultdict[int, list[RunRow]] = defaultdict(list)

    for run in session.scalars(
        select(RunRow)
        .where(
            RunRow.project_id == project_id,
            RunRow.plate_id == plate_id,
            RunRow.copy_number > already,
        )
        .order_by(RunRow.copy_number, RunRow.try_number)
    ):
        copies[run.copy_number].append(run)

    usable = [runs for runs in copies.values() if all(run.is_demo == is_demo for run in runs)]
    others = [runs for runs in copies.values() if runs not in usable]

    if others:
        first_other = max(wanted, already + len(usable)) + 1
        numbered = dict(enumerate(usable, start=already + 1))
        _number_again(session, numbered | dict(enumerate(others, start=first_other)))

    return {(plate_id, runs[-1].copy_number): runs[-1] for runs in usable}


def _stored(choice: PlannedSpool) -> dict[str, Any]:
    approved = choice.approved

    return {
        "channel": choice.channel,
        "spool_id": str(choice.spool_id),
        "approved": None if approved is None else asdict(approved),
    }


def read_spool(stored: Mapping[str, Any]) -> PlannedSpool:
    approved = stored["approved"]

    return PlannedSpool(
        channel=stored["channel"],
        spool_id=UUID(stored["spool_id"]),
        approved=None if approved is None else FilamentChoice(**approved),
    )


# --- History --------------------------------------------------------------------------------------


def _record_added(
    session: Session,
    actor: Actor,
    project: ProjectRow,
    model: ModelSummary,
    plates: Sequence[PlateRequirement],
    before: Mapping[UUID, int],
    after: Mapping[UUID, int],
    put_back: Mapping[UUID, int],
    *,
    is_new: bool,
) -> None:
    item = model_item(model.id, model.name)
    prints = counted(sum(after.values()), "print")

    if is_new:
        # Nothing prints yet: a print that starts says "Started printing".
        sentence = t"Added {item} to your planning list"
        detail = f"{prints}."
    else:
        sentence = t"Changed {item}"
        detail = f"{counted(sum(before.values()), 'print')} to {prints}."

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="project.started" if is_new else "project.changed",
            target_type=PROJECT,
            target_id=project.id,
            sentence=sentence,
            detail=detail,
            changes={"prints": change(sum(before.values()), sum(after.values()))},
            facts={
                "model_id": str(model.id),
                "copies": {
                    str(plate.plate_id): {
                        "from": before.get(plate.plate_id, 0),
                        "to": after[plate.plate_id],
                    }
                    for plate in plates
                },
            },
            # A plate that was removed and is added anew can't come back a second time by Undo.
            ends_undo={plate_value(project.id, one): CHANGED_SINCE for one in put_back},
        ),
    )


def _record_approvals(
    session: Session,
    actor: Actor,
    project: ProjectRow,
    model: ModelSummary,
    choices: _ItemChoices,
    *,
    has_one_plate: bool,
) -> None:
    item = model_item(model.id, model.name)

    for one in choices.approvals.values():
        approved = one.choice.approved
        assert approved is not None  # noqa: S101 - only approved ones are kept
        spool = choices.stock[one.choice.spool_id]
        old, new = (NamePart(name) for name in _names_apart(one.instead_of, approved))
        plate = NamePart(one.plate.name)
        # A model with one plate says it all, however many are added now.
        what = item if has_one_plate else t"{plate} of {item}"

        activity.record(
            session,
            ActivityEvent(
                actor=actor,
                action="filament.approved",
                target_type=PROJECT,
                target_id=project.id,
                sentence=t"Approved {new} instead of {old} for {what}",
                detail="Counts for this planned print only.",
                facts={
                    "plate_id": str(one.plate.plate_id),
                    "channel": one.choice.channel,
                    "from": asdict(one.instead_of),
                    "to": asdict(approved),
                },
                items=(LinkedItem("spool", spool.spool_id, spool.label, spool.code),),
            ),
        )


def _names_apart(old: FilamentChoice, new: FilamentChoice) -> tuple[str, str]:
    """ "White" and "Black"; with the material when that differs too: "Orange PLA"."""
    if not _is_other_name(old.material, new.material) and old.colour_name and new.colour_name:
        return old.colour_name, new.colour_name

    return _full_name(old), _full_name(new)


def _full_name(filament: FilamentChoice) -> str:
    names = [one for one in (filament.colour_name, filament.material) if one]

    return " ".join(names) or "unknown filament"
