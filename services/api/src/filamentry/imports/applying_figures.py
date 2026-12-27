"""Filing files that hold only grams and time: each of their plates needs a plate of the model."""

from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError
from filamentry.imports import attaching, gcode_names, new_plate, receiving
from filamentry.imports.applied import Applied, Subject
from filamentry.imports.contracts_adding import Belongs, FileRoleHere, QuestionCode, WaitingFor
from filamentry.imports.known_models import KnownModel
from filamentry.imports.linking import LinkRules
from filamentry.imports.models import ImportRecord, Plate, SlicerProject
from filamentry.imports.objects import object_rows
from filamentry.imports.pairing import matching_plates, parsed_of
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.plate_matching import PlateFit, clear_plate, plate_reasons
from filamentry.imports.queries import load_requirements
from filamentry.imports.references import attach_reference
from filamentry.imports.schemas_adding import (
    BelongsTo,
    FileForPlateIn,
    ImportDraft,
    QuestionOut,
    SlicedFileRowOut,
)
from filamentry.imports.values import plate_key
from filamentry.library.contracts import FileRole


def add_figures(
    session: Session,
    actor: Actor,
    record: ImportRecord,
    parsed: ParsedFile,
    model: KnownModel,
    belongs: BelongsTo,
    subject: Subject,
    result: Applied,
) -> None:
    draft = subject.draft
    rules = LinkRules(target_revision_id=belongs.revision_id, for_filaments=subject.for_filaments)

    if belongs.kind is Belongs.NEW_PLATE:
        if new_plate.needs_contents(session, model.model_id) and not belongs.contents:
            result.questions.append(
                QuestionOut(code=QuestionCode.NEW_PLATE_CONTENTS, is_required=True)
            )
            result.waiting_for.add(WaitingFor.PLATE_CONTENTS)
            return

        contents = new_plate.contents_of_answer(session, model.model_id, belongs.contents)
        plate = new_plate.make_plate(session, model.model_id, contents)
        plate_map = {parsed.plates[0].slicer_plate_id: plate}
        parsed = parsed.model_copy(update={"plates": parsed.plates[:1]})
    elif belongs.plate_id is not None:
        plate = new_plate.find_plate(session, model.model_id, belongs.plate_id)
        plate_map = {parsed.plates[0].slicer_plate_id: plate}
        parsed = parsed.model_copy(update={"plates": parsed.plates[:1]})
    else:
        plates = plates_of(session, model.model_id)
        rows = _rows_of_sliced_file(session, record, parsed, plates, draft, is_alone=True)
        parsed, plate_map = _plates_for_rows(session, model.model_id, parsed, rows)

        if any(row.best_guess is None and row.answer is None for row in rows):
            is_required = not plate_map
            result.questions.append(
                QuestionOut(code=QuestionCode.PLATE_PER_FILE, is_required=is_required, files=rows)
            )

        if not plate_map:
            result.waiting_for.add(WaitingFor.PLATE)
            return

    _attach_figures(session, actor, record, parsed, model.model_id, plate_map, rules)
    result.plate_of_number |= {plate_key(number): one for number, one in plate_map.items()}


def plates_of(session: Session, model_id: UUID) -> list[Plate]:
    return [
        session.get_one(Plate, one.plate_id)
        for one in load_requirements(session, Plate.model_id == model_id)
    ]


def _attach_figures(
    session: Session,
    actor: Actor,
    record: ImportRecord,
    parsed: ParsedFile,
    model_id: UUID,
    plate_map: dict[str, Plate],
    rules: LinkRules,
) -> None:
    project_id = next((one.project_id for one in plate_map.values() if one.project_id), None)
    project = session.get_one(SlicerProject, project_id) if project_id else None
    attaching.attach(
        session,
        record,
        parsed,
        model_id,
        project=project,
        plate_map=plate_map,
        # A sliced file only adds figures; its objects say nothing new about the parts.
        rules=replace(rules, links=_known_links(session, project)) if project else rules,
        actor=actor,
    )
    record.question = None


def _known_links(session: Session, project: SlicerProject) -> dict[str, UUID]:
    return {
        key: row.revision_id
        for key, row in object_rows(session, project.id).items()
        if row.revision_id is not None
    }


# --- The files that go with it --------------------------------------------------------------------


def file_partners(
    session: Session,
    actor: Actor,
    subject: Subject,
    parsed: ParsedFile | None,
    result: Applied,
) -> None:
    draft = subject.draft
    model_id = result.model_id

    if model_id is None:
        return

    rows: list[SlicedFileRowOut] = []

    for partner in subject.partners:
        if partner.id in draft.left_out_files or partner.status in receiving.BEING_READ:
            continue

        partner_parsed = parsed_of(partner)

        if partner.role != FileRole.MODEL or partner_parsed is None:
            attach_reference(session, partner, model_id, None, actor)
            result.filed.append(partner)
            continue

        plates = list(result.plate_of_number.values()) or plates_of(session, model_id)
        own_rows = _rows_of_sliced_file(
            session, partner, partner_parsed, plates, draft, project=parsed
        )
        rows += own_rows
        joining, plate_map = _plates_for_rows(session, model_id, partner_parsed, own_rows)

        if plate_map:
            _attach_figures(session, actor, partner, joining, model_id, plate_map, LinkRules())
            result.filed.append(partner)

    if rows:
        _ask_plates(rows, result, has_choice=len(result.plate_of_number) > 1)


def _ask_plates(rows: list[SlicedFileRowOut], result: Applied, *, has_choice: bool) -> None:
    # A plate of a .gcode.3mf that fits none is left out; a .gcode has to go somewhere.
    is_open = any(
        row.answer is None and row.best_guess is None and row.sliced_plate is None for row in rows
    )
    chosen = [
        row.answer.plate if row.answer else row.best_guess
        for row in rows
        if row.answer is None or row.answer.role is FileRoleHere.PLATE
    ]
    is_twice = len([one for one in chosen if one]) != len({one for one in chosen if one})

    if not has_choice and not is_open:
        return

    result.questions.append(
        QuestionOut(code=QuestionCode.PLATE_PER_FILE, is_required=is_open or is_twice, files=rows)
    )

    if is_open or is_twice:
        result.waiting_for.add(WaitingFor.PLATE)


def _rows_of_sliced_file(
    session: Session,
    record: ImportRecord,
    parsed: ParsedFile,
    plates: Sequence[Plate],
    draft: ImportDraft,
    *,
    project: ParsedFile | None = None,
    is_alone: bool = False,
) -> list[SlicedFileRowOut]:
    """One row per plate in the file. A .gcode has one, and doesn't say which it is."""
    answers = {
        (one.import_id, one.sliced_plate): one for one in draft.files if one.import_id == record.id
    }
    is_gcode = gcode_names.is_gcode(parsed)
    matched = matching_plates(project, parsed) if project is not None and not is_gcode else {}
    rows = []

    for one in parsed.plates:
        if not is_gcode and not (one.has_slice or one.channels):
            continue

        number = None if is_gcode else one.slicer_plate_id
        reasons: list[str] = []

        if is_gcode or project is None:
            fits = [
                PlateFit(plate, plate_reasons(parsed, one, record.file_name, plate))
                for plate in load_requirements(session, Plate.id.in_([one.id for one in plates]))
            ]
            only = clear_plate(fits)
            fit = next((fit for fit in fits if fit.plate.plate_id == only), None)

            # The one plate of a new STL needs no reason; one that is there may be another plate.
            if fit is None and len(fits) == 1 and not is_alone:
                fit = fits[0]

            guess = fit.plate.slicer_plate_id if fit else None
            reasons = list(fit.reasons) if fit else []
        else:
            guess = matched.get(one.slicer_plate_id)
            reasons = ["plate_number"] if guess else []

        rows.append(
            SlicedFileRowOut(
                import_id=record.id,
                file_name=record.file_name,
                sliced_plate=number,
                best_guess=guess,
                reasons=reasons,
                answer=answers.get((record.id, number)),
            )
        )

    return rows


def _plates_for_rows(
    session: Session, model_id: UUID, parsed: ParsedFile, rows: Sequence[SlicedFileRowOut]
) -> tuple[ParsedFile, dict[str, Plate]]:
    """The plates of the file that join, and the plate of the model for each."""
    plates = {plate_key(one.slicer_plate_id): one for one in plates_of(session, model_id)}
    by_number = {one.slicer_plate_id: one for one in parsed.plates}
    plate_map: dict[str, Plate] = {}

    for row in rows:
        number = row.sliced_plate or parsed.plates[0].slicer_plate_id
        answer = row.answer or FileForPlateIn(
            import_id=row.import_id,
            sliced_plate=row.sliced_plate,
            role=FileRoleHere.PLATE if row.best_guess else FileRoleHere.LEAVE_OUT,
            plate=row.best_guess,
        )

        if answer.role is FileRoleHere.LEAVE_OUT:
            continue

        if answer.role is FileRoleHere.NEW_PLATE:
            if new_plate.needs_contents(session, model_id) and not answer.contents:
                raise ConflictError("Say what is on the new plate.", code="plate_contents_needed")

            contents = new_plate.contents_of_answer(session, model_id, answer.contents)
            plate_map[number] = new_plate.make_plate(
                session,
                model_id,
                contents,
                number=row.sliced_plate,
                name=by_number[number].name,
            )
            continue

        plate = plates.get(plate_key(answer.plate or ""))

        if plate is None:
            raise ConflictError("This plate is gone. Choose another one.", code="plate_gone")

        plate_map[number] = plate

    joining = tuple(one for one in parsed.plates if one.slicer_plate_id in plate_map)

    return parsed.model_copy(update={"plates": joining}), plate_map
