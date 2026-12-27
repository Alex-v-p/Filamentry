"""What each shape of a file is, for a model that is there already (B86, B32.21, B33).

A shape that the model has joins the revision it is. Any other one becomes a revision or a part
only when the owner said so, or when he was shown that beforehand.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.text import visible_text
from filamentry.imports import gcode_names, parts
from filamentry.imports.contracts_adding import Belongs, QuestionCode, ShapeMatch, ShapeRole
from filamentry.imports.grouping import ObjectGroup
from filamentry.imports.known_models import KnownModel, ShapeIndex
from filamentry.imports.schemas import ReasonOut
from filamentry.imports.schemas_adding import (
    BelongsTo,
    ImportDraft,
    QuestionOut,
    RevisionWords,
    ShapeRoleIn,
    ShapeRowOut,
)
from filamentry.library import service as library
from filamentry.library.contracts import NewPart, NewRevision, PartInfo, PartKind, RevisionRef


@dataclass(frozen=True)
class RowPlan:
    group: ObjectGroup
    role: ShapeRoleIn | None  # None: the owner still has to say
    known: RevisionRef | None = None  # the revision that has this very shape
    is_answered: bool = False


@dataclass
class ShapeLinks:
    """Which revision each object is. Objects that aren't here were left out."""

    links: dict[str, UUID] = field(default_factory=dict)
    new_revisions: dict[UUID, UUID] = field(default_factory=dict)  # per part
    new_parts: set[UUID] = field(default_factory=set)


def plan_rows(
    groups: Sequence[ObjectGroup], model: KnownModel, index: ShapeIndex, draft: ImportDraft
) -> list[RowPlan]:
    belongs = draft.belongs_to or BelongsTo(kind=Belongs.NEW_REVISION)
    answers = {frozenset(row.object_keys): row for row in draft.shapes}
    plans = []

    for group in groups:
        best = index.best(group.fingerprint, model.shapes) if group.fingerprint else None
        known = best[1] if best and best[0] is ShapeMatch.SAME else None
        answer = answers.get(frozenset(group.object_keys))
        role = answer or _role_beforehand(group, known, model, belongs, is_only=len(groups) == 1)
        plans.append(RowPlan(group, role, known, is_answered=answer is not None))

    return plans


def _role_beforehand(
    group: ObjectGroup,
    known: RevisionRef | None,
    model: KnownModel,
    belongs: BelongsTo,
    *,
    is_only: bool,
) -> ShapeRoleIn | None:
    """What the question, or the answer about the whole file, settles already."""

    def part(part_id: UUID) -> ShapeRoleIn:
        return _row(group, ShapeRole.PART, part_id)

    if is_only and belongs.part_id is not None:
        return part(belongs.part_id)

    if known is not None:
        return part(known.part_id)

    if is_only and len(model.parts) == 1 and belongs.kind is not Belongs.PROJECT:
        return part(model.parts[0].part_id)

    if belongs.kind is not Belongs.PROJECT:
        return None

    # B33 shows every row with what becomes of it. A new part is left out until the owner takes it.
    if group.existing_part_id is not None and not group.may_be_several_parts:
        return part(group.existing_part_id)

    return _row(group, ShapeRole.LEAVE_OUT, None)


def _row(group: ObjectGroup, role: ShapeRole, part_id: UUID | None) -> ShapeRoleIn:
    return ShapeRoleIn(object_keys=list(group.object_keys), role=role, part_id=part_id)


def question_of(plans: Sequence[RowPlan], model: KnownModel) -> QuestionOut | None:
    """One row per shape. No question for one shape in a model with one part."""
    if not plans or (len(plans) == 1 and len(model.parts) == 1):
        return None

    return QuestionOut(
        code=QuestionCode.WHICH_PART,
        is_required=any(plan.role is None for plan in plans),
        shapes=[_row_out(plan, model) for plan in plans],
    )


def _row_out(plan: RowPlan, model: KnownModel) -> ShapeRowOut:
    group = plan.group
    suggested = plan.known.part_id if plan.known else _suggested_part(group, model)
    part = next((one for one in model.parts if one.part_id == suggested), None)
    shown = plan.known or (part.best_revision if part else None)

    return ShapeRowOut(
        name=group.name,
        quantity=part.quantity if part else group.copies,
        kind=part.kind if part else PartKind.NEEDED,
        object_keys=list(group.object_keys),
        object_names=list(group.object_names),
        existing_part_id=suggested,
        change=group.change,
        confidence=group.confidence,
        reasons=[ReasonOut(code=one.code, count=one.count) for one in group.reasons],
        revision_label=shown.revision_label if shown else None,
        is_same_shape=plan.known is not None,
        answer=plan.role,
    )


def _suggested_part(group: ObjectGroup, model: KnownModel) -> UUID | None:
    if group.existing_part_id is not None:
        return group.existing_part_id

    wanted = gcode_names.comparable(group.name)
    named = [
        part.part_id
        for part in model.parts
        if part.name and gcode_names.comparable(part.name) == wanted
    ]

    return named[0] if len(named) == 1 else None


def apply_rows(
    session: Session,
    actor: Actor,
    model: KnownModel,
    plans: Sequence[RowPlan],
    words: RevisionWords | None,
    *,
    is_older_file: bool,
) -> ShapeLinks:
    """Adds the revisions and parts that the rows name. Rows without an answer are left out."""
    _check_rows(plans, model)
    result = ShapeLinks()
    by_id = {part.part_id: part for part in model.parts}
    with_shape = {ref.revision_id for ref in model.shapes.values()}

    for plan in plans:
        role = plan.role

        if role is None or role.role is ShapeRole.LEAVE_OUT:
            continue

        if role.role is ShapeRole.NEW_PART or role.part_id is None:
            revision_id = _add_part(session, actor, model, role, result)
        elif plan.known is not None and plan.known.part_id == role.part_id:
            revision_id = plan.known.revision_id
        else:
            part = by_id[role.part_id]
            in_use = part.best_revision

            # The first shape of a part, such as one that had only a .gcode, is no new revision.
            if in_use is not None and in_use.revision_id not in with_shape:
                result.links |= dict.fromkeys(plan.group.object_keys, in_use.revision_id)
                continue

            revision_id = _add_revision(
                session, actor, model.model_id, part, words, is_older_file=is_older_file
            )
            result.new_revisions[part.part_id] = revision_id

        result.links |= dict.fromkeys(plan.group.object_keys, revision_id)

    return result


def _check_rows(plans: Sequence[RowPlan], model: KnownModel) -> None:
    known_parts = {part.part_id for part in model.parts}
    chosen = [plan.role.part_id for plan in plans if plan.role and plan.role.role is ShapeRole.PART]

    if any(part_id not in known_parts for part_id in chosen):
        raise ConflictError("One of these parts is gone. Choose again.", code="part_gone")

    # Two shapes can't both be the next revision of one part.
    changed = Counter(
        plan.role.part_id
        for plan in plans
        if plan.role and plan.role.role is ShapeRole.PART and plan.known is None
    )

    if any(number > 1 for number in changed.values()):
        raise ConflictError("Two shapes are the same part.", code="part_chosen_twice")


def _add_part(
    session: Session, actor: Actor, model: KnownModel, role: ShapeRoleIn, result: ShapeLinks
) -> UUID:
    name = visible_text(role.name)

    if name is None:
        raise InvalidInputError("Give the new part a name.")

    # The part of a simple model has no name; it needs one before there is a second part.
    if len(model.parts) == 1 and model.parts[0].name is None and not result.new_parts:
        first = model.parts[0].part_id
        library.rename_part(
            session, actor, first, parts.suggested_first_part_name(session, model.model_id, first)
        )

    new = NewPart(model.model_id, name, role.quantity or 1, role.kind)
    part_id = library.add_part(session, actor, new)
    result.new_parts.add(part_id)

    return parts.add_first_revision(session, actor, part_id)


def _add_revision(
    session: Session,
    actor: Actor,
    model_id: UUID,
    part: PartInfo,
    words: RevisionWords | None,
    *,
    is_older_file: bool,
) -> UUID:
    # The first shape of a part belongs to the revision it has.
    if part.best_revision is None:
        return parts.revision_for_part(session, actor, part)

    label = visible_text(words.label) if words else None
    label = label or next_label(_labels(session, model_id, part.part_id), part.best_revision)
    # The answer of the owner counts as his choice, that of an older file doesn't.
    add = library.add_older_revision if is_older_file else library.add_revision
    new = NewRevision(
        part.part_id,
        label,
        words.note if words else None,
        use_now=words.use_now if words else None,
    )

    return add(session, actor, new)


def _labels(session: Session, model_id: UUID, part_id: UUID) -> list[str]:
    context = library.model_context(session, model_id)

    return [
        ref.revision_label
        for part in context.parts
        if part.part_id == part_id
        for revision in part.revisions
        # Last the one that stays, because the next name follows it.
        for ref in reversed(revision.refs)
    ]


def next_label(taken: Sequence[str], in_use: RevisionRef | None) -> str:
    """After the last one: b to c, r2 to r3, 2 to 3. After z comes aa."""
    last = taken[-1] if taken else (in_use.revision_label if in_use else "0")
    label = _after(last)
    # Capitals don't make another name.
    lowered = {one.lower() for one in taken}

    while label.lower() in lowered:
        label = _after(label)

    return label


def _after(label: str) -> str:
    digits = len(label) - len(label.rstrip("0123456789"))

    if digits:
        return f"{label[:-digits]}{int(label[-digits:]) + 1}"

    if label.isascii() and label.isalpha() and label.islower() and len(label) <= 2:
        letters = [ord(one) - ord("a") for one in label]

        for place in reversed(range(len(letters))):
            if letters[place] < 25:
                letters[place] += 1

                return "".join(chr(ord("a") + one) for one in letters)

            letters[place] = 0

        return "a" * (len(letters) + 1)

    return f"{label} 2"
