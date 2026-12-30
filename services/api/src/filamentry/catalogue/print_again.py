""" "Print again" and "Plan a print": everything the drawer shows, worked out again after each
change, and adding it to the planning list (D2).

This only joins. Whether figures count is said by ``imports``, what is free by ``spools``, and
whether it is enough, when it could start and what is added by ``planner``. Nothing here starts a
print or reserves filament.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter, Actor
from filamentry.catalogue import model_page
from filamentry.catalogue.schemas_model import ModelPage, PageAction, PageRevision, ReasonCode
from filamentry.catalogue.schemas_print_again import (
    FilamentKind,
    FilamentQuestion,
    GramsFrom,
    LastGoodPrint,
    LineWish,
    Need,
    NeedCode,
    PrintAgain,
    PrintLine,
    PrintPlate,
    PrintWish,
    RevisionChoice,
    SavedFigures,
)
from filamentry.catalogue.since_print import since_the_print
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.idempotency import fingerprint
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    MIN_PRINT_ESTIMATE_S,
    ChannelRequirement,
    EstimateState,
    FigureSetView,
    FilamentChoice,
    NewPlate,
    NotPlannable,
    PlateContent,
)
from filamentry.imports.figure_schemas import FigureSetOut
from filamentry.imports.file_to_print import PrintFiles
from filamentry.imports.revision_plates import RevisionPlate
from filamentry.library import service as library
from filamentry.library.schemas import PrintOut
from filamentry.planner import service as planner
from filamentry.planner.contracts import (
    ChosenSpool,
    GramsSource,
    NewPlanItem,
    PlanItemRef,
    PlanTimes,
    SpoolRef,
)
from filamentry.planner.print_check import (
    CheckedLine,
    LineToCheck,
    LineVerdict,
    PrintToCheck,
    PrintVerdict,
)
from filamentry.printer import service as printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock

# None: the model has no plate yet, and the first figures make one.
type PlateKey = UUID | None

_FROM = {
    "project_3mf": GramsFrom.SLICER,
    "sliced_3mf": GramsFrom.SLICER,
    "gcode": GramsFrom.SLICER,
    "typed": GramsFrom.ENTERED,
    "last_print": GramsFrom.LAST_PRINT,
}
# Figures of which what is known counts. The state says "incomplete" when something is missing.
_COUNTING = (EstimateState.CURRENT, EstimateState.INCOMPLETE)

_NOT_POSSIBLE = {
    ReasonCode.ARCHIVED: "This model is archived. Put it back first.",
    ReasonCode.SEVERAL_PARTS: "Choose which parts to print first.",
    ReasonCode.NO_REVISION: "This model has no revision yet.",
    ReasonCode.NO_FILE: "This revision has no file yet.",
}


@dataclass(frozen=True)
class _Line:
    """One colour of a plate as this print goes by it."""

    channel: int
    filament: FilamentChoice
    colour_hex: str | None = None
    grams: Decimal | None = None
    grams_from: GramsFrom | None = None
    is_typed: bool = False
    not_used: bool = False
    spool_id: UUID | None = None
    # The owner's OK for another filament than the plate has.
    is_approved: bool = False


@dataclass(frozen=True)
class _Plate:
    key: PlateKey
    found: RevisionPlate | None
    lines: tuple[_Line, ...] = ()
    duration_s: int | None = None
    duration_from: GramsFrom | None = None
    is_time_typed: bool = False
    figures: FigureSetView | None = None
    # The filaments that its figures have to be for. None: the plate's own.
    other_filaments: tuple[FilamentChoice, ...] | None = None
    questions: tuple[FilamentQuestion, ...] = ()

    @property
    def is_typed(self) -> bool:
        return self.is_time_typed or any(line.is_typed for line in self.lines)

    @property
    def used(self) -> tuple[_Line, ...]:
        return tuple(line for line in self.lines if not line.not_used)

    @property
    def waits_for_answer(self) -> bool:
        return any(not question.is_approved for question in self.questions)

    @property
    def needs_slice(self) -> bool:
        """Figures for another material can't be typed."""
        return any(
            question.is_approved and question.kind is FilamentKind.MATERIAL
            for question in self.questions
        )

    @property
    def state(self) -> EstimateState | None:
        if self.is_typed or self.figures is None:
            return None

        return self.figures.verdict.state

    @property
    def misses_waste(self) -> bool:
        """Typed amounts don't take the mark away: only other figures do (D2)."""
        if not self.is_typed:
            return _has_waste_mark(self.figures)

        # Typed figures are stored with the mark of the ones they replace.
        return len(self.used) >= 2 and (
            _has_waste_mark(self.figures) or _has_waste_mark(self.replaces)
        )

    @property
    def replaces(self) -> FigureSetView | None:
        """The figures in use for these filaments, also when another file was chosen."""
        if self.found is None:
            return None

        sets = self.found.figures.for_filament(self.other_filaments)

        return next((one for one in sets if one.summary.place == "in_use"), None)

    @property
    def is_beside_the_ones_in_use(self) -> bool:
        """Its figures count, but a plan would go by others."""
        return (
            not self.is_typed
            and self.figures is not None
            and self.state is EstimateState.CURRENT
            and self.figures.summary.place != "in_use"
        )


def _has_waste_mark(figures: FigureSetView | None) -> bool:
    return figures is not None and figures.colour_change_waste is not None


@dataclass
class _Drawer:
    """What one wish comes to."""

    session: Session
    model_id: UUID
    wish: PrintWish
    page: ModelPage
    revision: PageRevision
    last_print: PrintOut | None
    plates: list[_Plate] = field(default_factory=list)
    files: PrintFiles | None = None
    verdict: PrintVerdict | None = None
    is_filled_in: bool = False

    @property
    def ticked(self) -> list[_Plate]:
        wanted = self.wish.plate_ids

        return [one for one in self.plates if wanted is None or one.key in wanted]


# --- Looking at it --------------------------------------------------------------------------------


def print_again(session: Session, model_id: UUID, wish: PrintWish) -> PrintAgain:
    """Writes nothing."""
    return _answer(_open(session, model_id, wish))


def _open(session: Session, model_id: UUID, wish: PrintWish) -> _Drawer:
    named = None if wish.revision_id is None else str(wish.revision_id)
    page = model_page.model_page(session, model_id, named)
    refusal = page.can[PageAction.PRINT_AGAIN]

    if refusal is not None:
        raise ConflictError(
            _NOT_POSSIBLE.get(refusal, "This can't be printed now."), code=refusal.value
        )

    if page.rev_missing:
        raise NotFoundError("This revision does not exist.")

    revision = next(one for one in page.revisions if one.id == page.shown)
    last_print = library.last_good_prints(session, [revision.id]).get(revision.id)
    drawer = _Drawer(session, model_id, wish, page, revision, last_print)
    _read_plates(drawer)
    drawer.verdict = planner.check_print(session, _to_check(drawer))

    return drawer


def _read_plates(drawer: _Drawer) -> None:
    session, wish = drawer.session, drawer.wish
    found = imports.plates_of_revision(session, drawer.revision.id).plates
    known = {one.plate.plate_id for one in found}

    if wish.plate_ids is not None and not known.issuperset(wish.plate_ids):
        raise ConflictError("One of these plates isn't there any more.", code="plate_gone")

    chosen = {line.spool_id for line in wish.lines if line.spool_id is not None}
    stock = (
        {one.spool_id: one for one in spools.list_stock(session, sorted(chosen))} if chosen else {}
    )
    own_files = imports.files_to_print(session, drawer.model_id, found, chosen_file_id=wish.file_id)
    first = [_own_plate(one, own_files.figures[one.plate.plate_id], wish, stock) for one in found]

    if len(found) <= 1 and all(one.figures.shown is None for one in found):
        first = [_from_last_print(drawer, found[0] if found else None, stock)]

    others = {
        one.key: one.other_filaments
        for one in first
        if one.key is not None and one.other_filaments is not None
    }

    # Asked again with the filament that the owner approved: other figures and another file.
    drawer.files = (
        imports.files_to_print(
            session, drawer.model_id, found, filaments=others, chosen_file_id=wish.file_id
        )
        if others
        else own_files
    )
    drawer.plates = [
        _typed_over(
            _for_other_filament(one, drawer.files.figures.get(one.key) if one.key else None), wish
        )
        for one in first
    ]


# --- One plate ------------------------------------------------------------------------------------


def _own_plate(
    one: RevisionPlate,
    figures: FigureSetView | None,
    wish: PrintWish,
    stock: Mapping[UUID, SpoolStock],
) -> _Plate:
    """The plate with its own figures, and the questions about the spools that were chosen."""
    plate = _Plate(key=one.plate.plate_id, found=one, figures=figures)

    if figures is None:
        return plate

    return _with_spools(_by_figures(plate, figures), wish, stock)


def _by_figures(plate: _Plate, figures: FigureSetView) -> _Plate:
    """The lines and the time. What doesn't count is unknown here; its text is in ``figures``."""
    counts = figures.verdict.state in _COUNTING
    origin = _FROM[figures.summary.origin]
    used = _used_channels(figures.channels, figures.not_used, figures.total_grams)
    numbers = {one.channel for one in used}
    # Kept, because typed figures that don't name a colour leave it unknown.
    left_out = [one for one in figures.channels if one.channel not in numbers]

    lines = [
        replace(
            _line_of(one),
            grams=one.grams if counts else None,
            grams_from=origin if counts and one.grams is not None else None,
        )
        for one in used
    ]
    lines += [replace(_line_of(one), not_used=True) for one in left_out]

    return replace(
        plate,
        figures=figures,
        lines=tuple(lines),
        duration_s=figures.duration_s if counts else None,
        duration_from=origin if counts and figures.duration_s is not None else None,
    )


def _line_of(one: ChannelRequirement) -> _Line:
    """Without its grams."""
    return _Line(
        channel=one.channel,
        filament=FilamentChoice(one.material, imports.colour_name(one.colour_name, one.colour_hex)),
        colour_hex=one.colour_hex,
    )


def _used_channels(
    channels: Sequence[ChannelRequirement], not_used: Collection[int], total_grams: Decimal | None
) -> list[ChannelRequirement]:
    # A filament that is listed with a known 0 g isn't used.
    used = [one for one in channels if one.grams != 0 and one.channel not in not_used]

    if not used and total_grams is not None:
        return [ChannelRequirement(1, None, None, None, total_grams)]

    if len(used) == 1 and used[0].grams is None:
        return [replace(used[0], grams=total_grams)]

    return used


def _from_last_print(
    drawer: _Drawer, one: RevisionPlate | None, stock: Mapping[UUID, SpoolStock]
) -> _Plate:
    """Without any figures: what the last good print took, by the planner's own rule."""
    plate = _Plate(key=one.plate.plate_id if one else None, found=one)

    if drawer.last_print is None or not drawer.revision.is_in_use:
        return plate

    needs = planner.model_needs(drawer.session, [drawer.model_id])[drawer.model_id]
    needed = next((need for need in needs.plates if need.source is GramsSource.LAST_PRINT), None)

    if needed is None or (one is not None and not _is_as_printed(drawer, one)):
        return plate

    drawer.is_filled_in = True
    # The time of a print of several copies says nothing about one.
    duration_s = drawer.last_print.duration_s if drawer.last_print.copies == 1 else None
    plate = replace(
        plate,
        lines=tuple(
            _Line(
                channel=filament.channel,
                filament=FilamentChoice(filament.material, filament.colour_name),
                colour_hex=filament.colour_hex,
                grams=filament.grams,
                grams_from=GramsFrom.LAST_PRINT,
            )
            for filament in needed.filaments
        ),
        duration_s=duration_s,
        duration_from=GramsFrom.LAST_PRINT if duration_s is not None else None,
    )

    return _with_spools(plate, drawer.wish, stock)


def _is_as_printed(drawer: _Drawer, one: RevisionPlate) -> bool:
    """Its grams only count for a plate that is the same as at the start of that print."""
    found = drawer.last_print

    if found is None or found.copies is None:
        return False

    return imports.is_as_printed(
        drawer.session,
        one.plate.plate_id,
        channels=[ChannelRequirement(1, found.material, found.colour_name, None, found.grams)],
        contents=[PlateContent(drawer.revision.id, found.copies)],
        started_at=_started_at(drawer.session, found),
    )


def _started_at(session: Session, found: PrintOut) -> datetime | None:
    if found.attempt_id is not None:
        answers = printer.print_answers(session, [found.attempt_id]).get(found.attempt_id)

        if answers is not None and answers.started_at is not None:
            return answers.started_at

    if found.finished_at is None or found.duration_s is None:
        # ASSUMPTION(print-without-start): the plate didn't change while it was being printed, so
        # the moment it ended says the same.
        return found.finished_at

    return found.finished_at - timedelta(seconds=found.duration_s)


def _with_spools(plate: _Plate, wish: PrintWish, stock: Mapping[UUID, SpoolStock]) -> _Plate:
    """Another colour or material than the plate has is a question, line by line."""
    wishes = {line.channel: line for line in wish.lines if line.plate_id == plate.key}
    lines: list[_Line] = []
    questions: list[FilamentQuestion] = []
    filaments: list[FilamentChoice] = []

    for line in plate.lines:
        asked = wishes.get(line.channel)

        # Unless the owner types grams for it now, it has no spool and asks nothing.
        if line.not_used and (asked is None or not asked.is_typed or asked.not_used):
            lines.append(line)
            continue

        spool = stock.get(asked.spool_id) if asked and asked.spool_id else None
        other = planner.other_filament(line.filament, spool) if spool else None

        if asked is None or asked.spool_id is None:
            lines.append(line)
            filaments.append(line.filament)
            continue

        if spool is None or other is None:
            lines.append(replace(line, spool_id=asked.spool_id))
            filaments.append(line.filament)
            continue

        questions.append(_question(plate, line, spool, is_approved=asked.is_approved))
        filaments.append(other if asked.is_approved else line.filament)
        lines.append(
            replace(
                line,
                filament=other,
                colour_hex=spool.colour_hex,
                spool_id=spool.spool_id,
                is_approved=True,
            )
            if asked.is_approved
            else line
        )

    is_other = any(question.is_approved for question in questions)

    return replace(
        plate,
        lines=tuple(lines),
        questions=tuple(questions),
        other_filaments=tuple(filaments) if is_other else None,
    )


def _question(
    plate: _Plate, line: _Line, spool: SpoolStock, *, is_approved: bool
) -> FilamentQuestion:
    own = line.filament
    is_material = spool.material is None or (
        own.material is not None and own.material.casefold() != spool.material.casefold()
    )

    return FilamentQuestion(
        plate_id=plate.key,
        channel=line.channel,
        kind=FilamentKind.MATERIAL if is_material else FilamentKind.COLOUR,
        spool=SpoolRef(spool.spool_id, spool.label, spool.code),
        from_material=own.material,
        from_colour=own.colour_name,
        to_material=spool.material,
        to_colour=imports.colour_name(spool.colour_name, spool.colour_hex),
        is_approved=is_approved,
        old_grams=line.grams,
    )


def _for_other_filament(plate: _Plate, figures: FigureSetView | None) -> _Plate:
    """One OK makes the figures of the whole plate unknown: flushing and time change too. Figures
    that were made for the new filaments take their place."""
    if plate.other_filaments is None:
        return plate

    if figures is None:
        empty = tuple(replace(line, grams=None, grams_from=None) for line in plate.lines)

        return replace(plate, lines=empty, figures=None, duration_s=None, duration_from=None)

    values = _by_figures(plate, figures)
    made_for = {line.channel: line for line in values.lines}

    return replace(
        plate,
        lines=tuple(
            replace(
                line,
                grams=made_for[line.channel].grams if line.channel in made_for else None,
                grams_from=(
                    made_for[line.channel].grams_from if line.channel in made_for else None
                ),
            )
            for line in plate.lines
        ),
        figures=figures,
        duration_s=values.duration_s,
        duration_from=values.duration_from,
    )


def _typed_over(plate: _Plate, wish: PrintWish) -> _Plate:
    """What was typed replaces only that value; the others keep where they came from."""
    if plate.needs_slice or plate.waits_for_answer:
        return plate

    wishes = [line for line in wish.lines if line.plate_id == plate.key]
    lines = {line.channel: line for line in plate.lines}

    for asked in wishes:
        before = lines.get(asked.channel)

        # Without a slice there is nothing to protect: the line follows the typed names.
        if before is None:
            before = _Line(
                asked.channel,
                FilamentChoice(asked.material, asked.colour_name),
                asked.colour_hex,
                spool_id=asked.spool_id,
            )

        if asked.is_typed:
            before = replace(
                before,
                grams=asked.grams,
                grams_from=GramsFrom.ENTERED if asked.grams is not None else None,
                is_typed=True,
                not_used=asked.not_used,
            )

        lines[asked.channel] = before

    time = next((one for one in wish.times if one.plate_id == plate.key), None)
    plate = replace(plate, lines=tuple(lines[number] for number in sorted(lines)))

    if time is None:
        return plate

    return replace(
        plate,
        duration_s=time.duration_s,
        duration_from=GramsFrom.ENTERED if time.duration_s is not None else None,
        is_time_typed=True,
    )


# --- The spools -----------------------------------------------------------------------------------


def _to_check(drawer: _Drawer) -> PrintToCheck:
    _name_after_spools(drawer)
    last = drawer.last_print
    used = (
        spools.spools_of_print(drawer.session, last.attempt_id)
        if last is not None and last.attempt_id is not None
        else ()
    )
    has_slice = any(
        found.summary.origin in ("project_3mf", "sliced_3mf", "gcode")
        for one in drawer.plates
        if one.found is not None
        for found in one.found.figures.sets
    )

    return PrintToCheck(
        lines=tuple(
            LineToCheck(
                plate_id=plate.key,
                channel=line.channel,
                filament=line.filament,
                grams=line.grams,
                waste_missing=plate.misses_waste,
                spool_id=line.spool_id,
            )
            for plate in drawer.ticked
            for line in plate.used
        ),
        copies=drawer.wish.copies,
        for_sample=drawer.page.model.is_demo,
        last_spool_ids=tuple(one.spool_id for one in used if one.spool_id is not None),
        chooses_spools=has_slice or last is not None,
    )


def _name_after_spools(drawer: _Drawer) -> None:
    """A colour that nobody knew, or that was only typed, is that of the chosen spool."""
    chosen = [
        line.spool_id
        for plate in drawer.plates
        for line in plate.lines
        if line.spool_id is not None and not line.is_approved
    ]

    if not chosen:
        return

    stock = {one.spool_id: one for one in spools.list_stock(drawer.session, sorted(set(chosen)))}

    def named(plate: _Plate, line: _Line) -> _Line:
        spool = stock.get(line.spool_id) if line.spool_id is not None else None

        if spool is None or line.is_approved:
            return line

        colour = imports.colour_name(spool.colour_name, spool.colour_hex)

        # Without figures there is nothing to protect, so the line follows the spool.
        if plate.figures is None and not drawer.is_filled_in:
            filament = FilamentChoice(spool.material, colour or line.filament.colour_name)
        else:
            filament = FilamentChoice(
                line.filament.material or spool.material, line.filament.colour_name or colour
            )

        return replace(line, filament=filament, colour_hex=line.colour_hex or spool.colour_hex)

    drawer.plates = [
        replace(plate, lines=tuple(named(plate, line) for line in plate.lines))
        for plate in drawer.plates
    ]


# --- What is still missing ------------------------------------------------------------------------

_BY_VERDICT = {
    LineVerdict.TOO_LITTLE: NeedCode.SPOOL_TOO_LIGHT,
    LineVerdict.NEVER_WEIGHED: NeedCode.SPOOL_NEVER_WEIGHED,
    LineVerdict.IN_USE: NeedCode.SPOOL_IN_USE,
    LineVerdict.NO_SPOOL_CHOSEN: NeedCode.CHOOSE_SPOOL,
    LineVerdict.NO_SUCH_SPOOL: NeedCode.NO_SUCH_SPOOL,
    LineVerdict.SPOOL_GONE: NeedCode.SPOOL_GONE,
    LineVerdict.CHECK_RAN_OUT: NeedCode.CHECK_RAN_OUT,
}
_BY_STATE = {
    EstimateState.OLD: NeedCode.NEW_ESTIMATE,
    EstimateState.COULDNT_COMPARE: NeedCode.NEW_ESTIMATE,
    EstimateState.NOT_CONFIRMED: NeedCode.CONFIRM_ESTIMATE,
}


def _still_needed(drawer: _Drawer, verdict: PrintVerdict) -> list[Need]:
    needs = [] if drawer.revision.is_in_use else [Need(code=NeedCode.USE_REVISION)]
    ticked = drawer.ticked

    for plate in ticked:
        for question in plate.questions:
            if not question.is_approved:
                needs.append(
                    Need(
                        code=NeedCode.APPROVE_FILAMENT,
                        plate_id=plate.key,
                        channel=question.channel,
                        spool=question.spool,
                    )
                )

        if plate.needs_slice and (plate.figures is None or plate.state not in _COUNTING):
            needs.append(Need(code=NeedCode.SLICE_FOR_MATERIAL, plate_id=plate.key))
        elif plate.state in _BY_STATE:
            needs.append(Need(code=_BY_STATE[plate.state], plate_id=plate.key))
        elif drawer.revision.is_in_use and plate.is_beside_the_ones_in_use:
            needs.append(Need(code=NeedCode.FIGURES_NOT_IN_USE, plate_id=plate.key))

    needs += [need for line in verdict.lines if (need := _spool_need(line)) is not None]
    needs += [
        Need(code=NeedCode.CHOOSE_SPOOL, plate_id=plate.key)
        for plate in ticked
        if plate.figures is None and not plate.lines
    ]
    explained = {
        need.plate_id
        for need in needs
        if need.code in (*_BY_STATE.values(), NeedCode.SLICE_FOR_MATERIAL)
    }

    # Old figures leave the grams and the time empty too; a new estimate gives both.
    for plate in ticked:
        if plate.key not in explained:
            needs += [
                Need(code=NeedCode.GRAMS, plate_id=plate.key, channel=line.channel)
                for line in plate.used
                if line.grams is None
            ] or ([Need(code=NeedCode.GRAMS, plate_id=plate.key)] if not plate.used else [])

    needs += [
        Need(code=NeedCode.PRINT_TIME, plate_id=plate.key)
        for plate in ticked
        if plate.duration_s is None and plate.key not in explained
    ]

    return needs


def _spool_need(line: CheckedLine) -> Need | None:
    code = _BY_VERDICT.get(line.verdict)

    if code is None:
        return None

    return Need(
        code=code,
        plate_id=line.plate_id,
        channel=line.channel,
        spool=line.spools[-1].spool if line.spools else None,
        short_g=line.short_g,
        better_spool=line.better_spool,
    )


# --- The answer -----------------------------------------------------------------------------------


def _answer(drawer: _Drawer) -> PrintAgain:
    assert drawer.verdict is not None  # noqa: S101 - _open works it out
    assert drawer.files is not None  # noqa: S101 - _read_plates asks for them
    verdict = drawer.verdict
    ticked = {plate.key for plate in drawer.ticked}
    questions = [question for plate in drawer.ticked for question in plate.questions]
    plates = [_plate_out(one, is_ticked=one.key in ticked) for one in drawer.plates]
    still_needed = _still_needed(drawer, verdict)
    # "Another colour" leaves this part out.
    since = (
        None
        if questions
        else since_the_print(
            drawer.session,
            drawer.revision,
            drawer.last_print,
            drawer.files.shown.files,
            verdict.lines,
        )
    )
    answer = PrintAgain(
        basis="",
        figures_basis=fingerprint(
            {
                "revision": drawer.revision.id,
                "in_use": drawer.page.in_use,
                "figures": [_figures_shown(one) for one in drawer.plates],
            }
        ),
        button=drawer.page.button,
        revision=_choice(drawer.revision),
        revisions=[_choice(one) for one in drawer.page.revisions if one.has_file],
        copies=drawer.wish.copies,
        files=drawer.files.shown,
        plates=plates,
        last_print=_last_print_out(drawer),
        lines=list(verdict.lines),
        spool_choices=list(verdict.options),
        questions=questions,
        changes=list(verdict.changes),
        copies_fitting=verdict.copies_fitting,
        plates_fitting=list(verdict.plates_fitting),
        add_spool_g=verdict.add_spool_g,
        has_only_sample_spools=verdict.has_only_sample_spools,
        since=since,
        still_needed=still_needed,
        can_add=not still_needed,
        times=_times(drawer),
        is_in_plan=_is_in_plan(drawer),
    )

    # The first moment moves along with the clock, and being in the plan stops nothing: neither is
    # part of what was looked at.
    looked_at = answer.model_dump(mode="json", exclude={"basis", "times", "since", "is_in_plan"})

    return answer.model_copy(update={"basis": fingerprint(looked_at)})


def _figures_shown(plate: _Plate) -> list[str]:
    """Everything about the figures of a plate that another device can change, typed text apart."""
    if plate.found is None:
        return ["no plate"]

    return [str(plate.key), *sorted(one.outcome_key for one in plate.found.figures.sets)]


def _choice(revision: PageRevision) -> RevisionChoice:
    return RevisionChoice(
        revision_id=revision.id, label=revision.label, is_in_use=revision.is_in_use
    )


def _plate_out(one: _Plate, *, is_ticked: bool) -> PrintPlate:
    sets = one.found.figures.sets if one.found else ()

    return PrintPlate(
        plate_id=one.key,
        name=one.found.plate.name if one.found else None,
        number=one.found.plate.slicer_plate_id if one.found else None,
        is_ticked=is_ticked,
        lines=[
            PrintLine(
                channel=line.channel,
                material=line.filament.material,
                colour_name=line.filament.colour_name,
                colour_hex=line.colour_hex,
                grams=line.grams,
                grams_from=line.grams_from,
            )
            for line in one.used
        ],
        duration_s=one.duration_s,
        duration_from=one.duration_from,
        figures=None if one.figures is None else FigureSetOut.model_validate(one.figures),
        beside=[FigureSetOut.model_validate(other) for other in sets if other is not one.figures],
        state=one.state,
        waste_missing=one.misses_waste,
    )


def _last_print_out(drawer: _Drawer) -> LastGoodPrint | None:
    found = drawer.last_print

    if found is None or (found.duration_s is not None and found.duration_s < MIN_PRINT_ESTIMATE_S):
        return None

    is_in_figures = any(
        line.grams_from is GramsFrom.LAST_PRINT for one in drawer.plates for line in one.lines
    )

    return LastGoodPrint(
        attempt_id=found.attempt_id,
        finished_at=found.finished_at,
        grams=found.grams,
        copies=found.copies,
        material=found.material,
        colour_name=found.colour_name,
        is_filled_in=drawer.is_filled_in or is_in_figures,
    )


def _is_in_plan(drawer: _Drawer) -> bool:
    use = planner.uses_of(drawer.session, [drawer.model_id])[drawer.model_id]

    return use.is_planned or use.prints_waiting > 0


def _times(drawer: _Drawer) -> PlanTimes | None:
    durations = [plate.duration_s for plate in drawer.ticked]
    known = [one for one in durations if one is not None]

    if not known or len(known) != len(durations):
        return None

    return planner.first_moment(drawer.session, known, copies=drawer.wish.copies)


# --- Saving ---------------------------------------------------------------------------------------

_REFUSALS = {
    NeedCode.USE_REVISION: "Another revision is in use now.",
    NeedCode.APPROVE_FILAMENT: "This spool has another filament than the plate was sliced in.",
    NeedCode.SLICE_FOR_MATERIAL: "Another material needs a new sliced file.",
    NeedCode.NEW_ESTIMATE: "The estimate is old. Slice it again.",
    NeedCode.CONFIRM_ESTIMATE: "You haven't confirmed the estimate yet.",
    NeedCode.FIGURES_NOT_IN_USE: "Other figures of this plate are in use. Use these ones first.",
    NeedCode.CHOOSE_SPOOL: "Choose a spool for every colour.",
    NeedCode.SPOOL_GONE: "This spool isn't there any more.",
    NeedCode.NO_SUCH_SPOOL: "There is no spool of this filament.",
    NeedCode.CHECK_RAN_OUT: "Couldn't work out whether the filament is enough.",
    NeedCode.GRAMS: "The grams of every colour are needed.",
    NeedCode.PRINT_TIME: "The print time is needed.",
}


def _refuse(need: Need) -> None:
    name = need.spool.label if need.spool else "This spool"
    details = _REFUSALS | {
        NeedCode.SPOOL_NEVER_WEIGHED: f"{name} was never weighed.",
        NeedCode.SPOOL_IN_USE: f"A print is using {name}, so nobody knows what is left.",
        NeedCode.SPOOL_TOO_LIGHT: f"{name} has too little filament.",
    }

    raise ConflictError(
        details[need.code],
        code=need.code.value,
        context=need.model_dump(mode="json", exclude={"code"}, exclude_none=True),
    )


def add_to_plan(
    session: Session, actor: Actor, model_id: UUID, wish: PrintWish, basis: str
) -> PlanItemRef:
    """Adds one item to the planning list, and stores typed figures with the revision. Nothing is
    reserved. Refused when anything the page showed is different by now."""
    library.lock_models_of_prints(session, model_ids=[model_id])
    drawer = _open(session, model_id, wish)
    answer = _answer(drawer)

    # First, because the page then shows the new answer with its own reason (M42.20).
    if answer.basis != basis:
        raise ConflictError(
            "This changed while you were looking. Look at it again.", code="changed_meanwhile"
        )

    if answer.still_needed:
        _refuse(answer.still_needed[0])

    assert drawer.verdict is not None  # noqa: S101 - _open works it out
    plate_ids = {plate.key: _store(drawer, actor, plate) for plate in drawer.ticked}
    session.flush()
    _check_planned_figures(drawer, plate_ids)

    return planner.add_item(
        session,
        actor,
        NewPlanItem(
            model_id=model_id,
            plate_ids=tuple(plate_ids.values()),
            sets=wish.copies,
            spools=tuple(
                ChosenSpool(
                    plate_id=plate_ids[plate_id],
                    channel=channel,
                    spool_id=spool_id,
                    set_number=copy,
                    is_approved=_is_approved(drawer, plate_id, channel),
                )
                for (plate_id, channel, copy), spool_id in sorted(
                    drawer.verdict.spool_of.items(), key=lambda one: (str(one[0][0]), one[0][1:])
                )
            ),
            revision_id=drawer.revision.id,
        ),
    )


def _check_planned_figures(drawer: _Drawer, plate_ids: Mapping[PlateKey, UUID]) -> None:
    """The planner reads the figures itself: they have to be the ones that were checked here."""
    filaments = {
        plate_ids[plate.key]: plate.other_filaments
        for plate in drawer.ticked
        if plate.other_filaments is not None
    }
    planned = imports.figures_for_new_plan(
        drawer.session, list(plate_ids.values()), filaments=filaments
    )

    for plate in drawer.ticked:
        figures = planned[plate_ids[plate.key]]

        # The planner refuses these with its own reason.
        if isinstance(figures, NotPlannable):
            continue

        used = _used_channels(figures.channels, (), figures.total_grams)
        grams = {one.channel: one.grams for one in used}
        shown = {line.channel: line.grams for line in plate.used}

        if (grams, figures.duration_s) != (shown, plate.duration_s):
            _refuse(Need(code=NeedCode.FIGURES_NOT_IN_USE, plate_id=plate.key))


def _is_approved(drawer: _Drawer, plate_id: PlateKey, channel: int) -> bool:
    return any(
        line.is_approved
        for plate in drawer.ticked
        if plate.key == plate_id
        for line in plate.lines
        if line.channel == channel
    )


def save_figures(
    session: Session, actor: Actor, model_id: UUID, wish: PrintWish, figures_basis: str
) -> SavedFigures:
    """ "Save figures": what was typed, per copy, with the plate it was typed under."""
    library.lock_models_of_prints(session, model_ids=[model_id])
    drawer = _open(session, model_id, wish)

    if _answer(drawer).figures_basis != figures_basis:
        raise ConflictError(
            "The plate or its figures changed while you were typing. Look at it again.",
            code="changed_meanwhile",
        )

    if not drawer.revision.is_in_use:
        _refuse(Need(code=NeedCode.USE_REVISION))

    for plate in drawer.ticked:
        if not _has_typed(wish, plate.key):
            continue

        if plate.needs_slice:
            _refuse(Need(code=NeedCode.SLICE_FOR_MATERIAL, plate_id=plate.key))

        # What was typed is for one of the two filaments, and only the answer says for which.
        if plate.waits_for_answer:
            _refuse(Need(code=NeedCode.APPROVE_FILAMENT, plate_id=plate.key))

    typed = [plate for plate in drawer.ticked if plate.is_typed]

    if not typed:
        raise ConflictError("Nothing was filled in.", code="nothing_typed")

    plate_ids = [_store(drawer, actor, plate) for plate in typed]
    session.flush()
    events = [_estimate_entry(session, plate.key) for plate in typed if plate.key is not None]

    return SavedFigures(plate_ids=plate_ids, event_ids=[one for one in events if one is not None])


def _has_typed(wish: PrintWish, plate_id: PlateKey) -> bool:
    lines: Sequence[LineWish] = wish.lines

    return any(line.is_typed and line.plate_id == plate_id for line in lines) or any(
        one.plate_id == plate_id for one in wish.times
    )


def _store(drawer: _Drawer, actor: Actor, plate: _Plate) -> UUID:
    """Typed figures go with the plate. A model without a plate gets its first one."""
    channels = [
        ChannelRequirement(
            line.channel,
            line.filament.material,
            line.filament.colour_name,
            line.colour_hex,
            line.grams,
        )
        for line in plate.lines
        if plate.key is not None or not line.not_used
    ]

    if plate.key is None:
        return imports.create_plate(
            drawer.session,
            actor,
            NewPlate(
                model_id=drawer.model_id,
                name="Plate 1",
                contents=(PlateContent(drawer.revision.id, 1),),
                channels=tuple(channels),
                duration_s=plate.duration_s,
                provenance=Provenance.MANUAL if plate.is_typed else Provenance.HISTORICAL,
            ),
        )

    # The figures of the last print, on a plate that has none of its own, are stored with it too.
    if plate.is_typed or plate.figures is None:
        imports.set_manual_estimate(
            drawer.session,
            actor,
            plate.key,
            channels=channels,
            total_grams=None,
            duration_s=plate.duration_s,
            not_used=[line.channel for line in plate.lines if line.not_used],
            for_filaments=plate.other_filaments,
        )

    return plate.key


def _estimate_entry(session: Session, plate_id: UUID) -> UUID | None:
    """The entry that this save wrote: the model is locked, so nobody else wrote a newer one."""
    entries, _ = activity.list_events(
        session, ActivityFilter(actions=("estimate.set",), item_ids=(plate_id,)), limit=1
    )

    return entries[0].id if entries else None
