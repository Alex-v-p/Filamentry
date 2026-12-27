"""The first look as the owner sees it: its groups, his choices, and what "Add" starts."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.jobs import enqueue
from filamentry.core.pagination import Page
from filamentry.imports.folders import groups as look_groups
from filamentry.imports.folders import look_store, taking_over
from filamentry.imports.folders.facts import FileChoice, GroupChoice, LookChoices
from filamentry.imports.folders.groups import LookGroup
from filamentry.imports.folders.models import FirstLook, Folder
from filamentry.imports.folders.schemas import (
    FileInGroupOut,
    FileInGroupRole,
    FirstLookAddIn,
    FirstLookChoicesIn,
    FirstLookGroupOut,
    FirstLookOut,
    FirstLookState,
    GroupChoiceIn,
    GroupStanding,
)

ADD_JOB = "imports.first_look_add"

# "Needs you" first, then what is ready.
_ORDER = {
    GroupStanding.NEEDS_YOU: 0,
    GroupStanding.READY: 1,
    GroupStanding.UNSURE: 2,
    GroupStanding.ALREADY_HERE: 3,
    GroupStanding.LEFT_OUT: 4,
}


def shown(
    session: Session,
    folder: Folder,
    *,
    standing: GroupStanding | None,
    text: str | None,
    limit: int,
    offset: int,
) -> FirstLookOut:
    look = look_store.load(session, folder.id)

    if look is None:
        raise NotFoundError("This folder has no first look.")

    choices = look_store.choices_in(look)
    # While files are read, or being added, there is nothing to choose.
    is_waiting = look.state == FirstLookState.WAITING
    groups = _groups(look, choices) if is_waiting else []
    wanted = (text or "").strip().casefold()
    found = sorted(
        (
            one
            for one in groups
            if (standing is None or one.standing is standing) and _matches(one, wanted)
        ),
        key=lambda one: (_ORDER[one.standing], one.name.casefold(), one.key),
    )
    plan = choices.plan
    facts = look_store.facts_in(look)

    return FirstLookOut(
        folder_id=folder.id,
        version=look.version,
        state=FirstLookState(look.state),
        files_read=look.files_read,
        files_total=look.files_total,
        other_files=folder.other_files,
        unreadable=facts.unreadable,
        unreadable_count=facts.unreadable_count,
        collection=choices.collection,
        ready_to_add=sum(one.is_counted for one in groups),
        models_to_add=len(plan.to_add) if plan else 0,
        models_added=sum(one.model_id is not None for one in plan.to_add) if plan else 0,
        models_waiting=(
            len(plan.waiting) + sum(one.is_stopped for one in plan.to_add) if plan else 0
        ),
        files_left_out=len(plan.left_out) if plan else 0,
        groups=Page(
            items=[_group_out(one) for one in found[offset : offset + limit]],
            total=len(found),
            limit=limit,
            offset=offset,
        ),
    )


def _groups(look: FirstLook, choices: LookChoices) -> list[LookGroup]:
    return look_groups.groups_of(look_store.facts_in(look), choices)


def _matches(group: LookGroup, wanted: str) -> bool:
    """In the names of the model, its folder and its files."""
    texts = (group.name, *(file.path for file in group.files))

    return not wanted or any(wanted in text.casefold() for text in texts)


def _group_out(group: LookGroup) -> FirstLookGroupOut:
    return FirstLookGroupOut(
        key=group.key,
        name=group.name,
        standing=group.standing,
        reasons=list(group.reasons),
        is_ticked=group.is_ticked,
        files=[
            FileInGroupOut(
                path=file.path,
                file_name=file.path.rpartition("/")[2],
                size_bytes=file.facts.size_bytes,
                role=file.role,
                roles=list(file.roles),
                part_name=file.part_name,
                revision_number=file.revision_number,
                same_as=file.facts.same_as,
            )
            for file in group.files
        ],
    )


# --- The choices ----------------------------------------------------------------------------------


def _waiting_look(session: Session, folder_id: UUID, version: int) -> FirstLook:
    look = look_store.load(session, folder_id, lock=True)

    if look is None:
        raise NotFoundError("This folder has no first look.")

    if look.state != FirstLookState.WAITING:
        raise ConflictError("This first look isn't waiting for you now.", code="look_not_waiting")

    look.take_change(version)

    return look


def choose(session: Session, folder_id: UUID, given: FirstLookChoicesIn) -> None:
    look = _waiting_look(session, folder_id, given.version)
    choices = look_store.choices_in(look)

    if "collection" in given.model_fields_set:
        choices.collection = given.collection

    for one in given.groups:
        groups = {group.key: group for group in _groups(look, choices)}
        group = groups.get(one.key)

        if group is None or (one.join_with is not None and one.join_with not in groups):
            raise ConflictError(
                "These files are in another group now. Look at them again.", code="group_changed"
            )

        _take_choice(choices, group, one)

    look_store.save_choices(look, choices)


def _take_choice(choices: LookChoices, group: LookGroup, given: GroupChoiceIn) -> None:
    choice = choices.groups.setdefault(group.key, GroupChoice())
    sent = given.model_fields_set

    if given.is_ticked is not None:
        choice.is_ticked = given.is_ticked

        # "Bring back" on a group that was left out as a whole.
        if given.is_ticked and group.standing is GroupStanding.LEFT_OUT:
            for file in group.files:
                choices.files.pop(file.path, None)

    if "name" in sent:
        # The page sends the name back as it got it. Only another one was typed.
        choice.name = given.name if given.name != group.name else choice.name

    if "join_with" in sent:
        choice.join_with = given.join_with if given.join_with != group.key else None

    files = {file.path: file for file in group.files}

    for one in given.files or ():
        found = files.get(one.path)

        if found is None or one.role not in found.roles:
            raise InvalidInputError("This file can't be that.")

        # Known files and second copies have one role, which says nothing.
        if found.is_new:
            choices.files[one.path] = FileChoice(
                role=one.role, part_name=one.part_name, revision_number=one.revision_number
            )

    if given.files and all(one.role is not FileInGroupRole.LEAVE_OUT for one in given.files):
        choice.is_ticked = True if choice.is_ticked is None else choice.is_ticked


# --- "Add 9 models" and "Not now" -----------------------------------------------------------------


def start_adding(session: Session, folder: Folder, given: FirstLookAddIn) -> None:
    """The worker makes the imports and adds them. Regular checks start when it is done."""
    look = _waiting_look(session, folder.id, given.version)
    choices = look_store.choices_in(look)
    groups = _groups(look, choices)
    ready = {
        one.key for one in groups if one.standing in (GroupStanding.READY, GroupStanding.UNSURE)
    }
    keys = set(given.groups)

    if not keys <= ready:
        raise ConflictError(
            "Not all of these can be added like this. Look at them again.", code="group_changed"
        )

    choices.plan = look_groups.plan_of(groups, choices, keys)
    taking_over.take_over(session, folder, choices)
    look_store.save_choices(look, choices)
    look.state = FirstLookState.ADDING
    folder.collection = choices.collection
    queue_adding(session, folder.id)


def queue_adding(session: Session, folder_id: UUID) -> None:
    enqueue(
        session,
        ADD_JOB,
        {"folder_id": str(folder_id)},
        dedupe_key=f"{ADD_JOB}:{folder_id}",
    )
