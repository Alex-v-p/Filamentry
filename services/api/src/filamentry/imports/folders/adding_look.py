""" "Add 9 models": making the imports of a first look, and adding the clear ones.

One transaction per group and per model, each written down in the plan together with what it did.
So a worker that stops halfway goes on where it was, and a model that can't be added doesn't hold
up the others: it waits for the owner like any import.
"""

from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import DomainError
from filamentry.core.ids import new_id
from filamentry.core.jobs import JobContext, enqueue
from filamentry.imports import adding, history, receiving, review_page
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.contracts_adding import Belongs, FileRoleHere
from filamentry.imports.folders import first_look, history_words, left_out, look_store
from filamentry.imports.folders.bringing import check_content, library_file, make_import
from filamentry.imports.folders.facts import (
    AddPlan,
    FileThatWaits,
    GroupThatWaits,
    GroupToAdd,
    LookFacts,
    Step,
    StepKind,
)
from filamentry.imports.folders.intervals import next_check
from filamentry.imports.folders.models import FirstLook, Folder
from filamentry.imports.folders.schemas import (
    CheckInterval,
    FileInGroupRole,
    FirstLookState,
    LeftOutReason,
)
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.pairing import goes_with
from filamentry.imports.schemas_adding import BelongsTo, FileForPlateIn, ImportDraft, RevisionWords
from filamentry.imports.watched_known import import_of
from filamentry.imports.watched_scope import FolderGone, lock_chosen
from filamentry.imports.watched_states import FileState
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, StoredFileInfo

# The files are read by another lane meanwhile.
LOOK_AGAIN_AFTER = timedelta(seconds=2)


def add_job(context: JobContext, payload: dict[str, Any]) -> None:
    folder_id = UUID(payload["folder_id"])
    factory = context.session_factory

    try:
        while _prepare_next(factory, folder_id):
            context.checkpoint()

        is_waiting = False

        for number in range(_groups_to_add(factory, folder_id)):
            is_waiting |= _add_group(context, folder_id, number)

        with unit_of_work(factory) as session:
            folder, look = _locked(session, folder_id)

            if is_waiting:
                _again(session, folder_id, utc_now() + LOOK_AGAIN_AFTER)
            else:
                _finish(session, folder, look, utc_now())
    except FolderGone:
        return


def _again(session: Session, folder_id: UUID, run_after: datetime) -> None:
    enqueue(
        session,
        first_look.ADD_JOB,
        {"folder_id": str(folder_id)},
        dedupe_key=f"{first_look.ADD_JOB}:{folder_id}",
        run_after=run_after,
    )


def _locked(session: Session, folder_id: UUID) -> tuple[Folder, FirstLook]:
    folder = lock_chosen(session, folder_id)
    look = look_store.load(session, folder_id, lock=True)

    if look is None or look.state != FirstLookState.ADDING:
        raise FolderGone

    return folder, look


def _plan_in(look: FirstLook) -> AddPlan:
    return look_store.choices_in(look).plan or AddPlan()


def _save_plan(look: FirstLook, plan: AddPlan) -> None:
    choices = look_store.choices_in(look)
    choices.plan = plan
    look_store.save_choices(look, choices)


# --- 1. The imports -------------------------------------------------------------------------------


def _prepare_next(factory: sessionmaker[Session], folder_id: UUID) -> bool:
    """One group. False: every file of the look has its import, or was left out."""
    with unit_of_work(factory) as session:
        folder, look = _locked(session, folder_id)
        plan = _plan_in(look)

        if plan.is_prepared:
            return False

        for group in plan.to_add:
            if group.steps[0].import_id is None:
                _make_imports_to_add(session, folder, group)
                _save_plan(look, plan)

                return True

        for waiting in plan.waiting:
            rows = list(_rows_of_look(session, folder_id, waiting.paths))

            if rows:
                _make_waiting_imports(session, folder, waiting, rows)
                _save_plan(look, plan)

                return True

        for path, reason in plan.left_out.items():
            for row in _rows_of_look(session, folder_id, [path]):
                left_out.remember(session, folder_id, row, row.sha256, LeftOutReason(reason))
                row.state = FileState.LEFT_OUT
                look_store.release_copies(session, [row])
                row.stored_file_id = None

        _settle_copies(session, folder_id, plan.copies)
        plan.is_prepared = True
        _save_plan(look, plan)

        return True


def _rows_of_look(session: Session, folder_id: UUID, paths: list[str]) -> Iterator[WatchedFile]:
    """Files that have a copy and no import yet."""
    for path in paths:
        row = look_store.row_at(session, folder_id, path)

        if row is not None and row.state == FileState.PROPOSED:
            yield row


def _make_one(
    session: Session,
    folder: Folder,
    row: WatchedFile,
    *,
    drop_id: UUID,
    goes_with_id: UUID | None = None,
    name: str | None = None,
) -> ImportRecord:
    """From the copy that was read, also when the file in the folder changed since."""
    if row.stored_file_id is None or row.sha256 is None:
        raise ValueError("A file of the first look has no copy.")

    stored = StoredFileInfo(row.stored_file_id, row.sha256, row.size_bytes)

    with library_file(session, stored) as stream:
        role = check_content(stream, row.path)

    record = make_import(
        session,
        folder,
        row,
        stored,
        role,
        drop_id=drop_id,
        goes_with_id=goes_with_id,
        name=name,
    )
    row.state = FileState.IMPORTED
    # The import holds the copy from here on.
    library.release_file(session, look_store.HOLDER, row.id)

    return record


def _make_imports_to_add(session: Session, folder: Folder, group: GroupToAdd) -> None:
    for step in group.steps:
        # A drop of its own, so that nothing is joined that the owner didn't see.
        drop_id = new_id()

        for row in _rows_of_look(session, folder.id, [step.path]):
            name = group.name if step.kind is StepKind.NEW_MODEL else None
            step.import_id = _make_one(session, folder, row, drop_id=drop_id, name=name).id

        for row in _rows_of_look(session, folder.id, step.goes_with):
            _make_one(session, folder, row, drop_id=drop_id, goes_with_id=step.import_id)

        if step.import_id is None:
            raise ValueError("A file of the first look is gone.")


def _make_waiting_imports(
    session: Session, folder: Folder, group: GroupThatWaits, rows: list[WatchedFile]
) -> None:
    """One drop, so what surely belongs together becomes one import when it is read."""
    drop_id = new_id()
    files = {file.path: file for file in group.files}
    imports: dict[str, ImportRecord] = {}

    for row in rows:
        file = files[row.path]

        # The app got these bytes in another way meanwhile.
        if known := import_of(session, row.stored_file_id, None) if row.stored_file_id else None:
            row.state = FileState.DUPLICATE
            row.model_id = known.model_id
            library.release_file(session, look_store.HOLDER, row.id)
            continue

        main = imports.get(file.goes_with) if file.goes_with else None
        record = _make_one(
            session,
            folder,
            row,
            drop_id=drop_id,
            goes_with_id=main.id if main else None,
            name=group.name,
        )
        imports[file.path] = record
        file.import_id = record.id
        _keep_answer(record, main, file)


def _keep_answer(record: ImportRecord, main: ImportRecord | None, file: FileThatWaits) -> None:
    """What the page of the import has a place for. The rest is in the plan, see ``shown.py``."""
    if not file.is_chosen:
        return

    if file.role in (FileInGroupRole.REVISION, FileInGroupRole.REVISION_IN_USE):
        words = RevisionWords(use_now=file.role is FileInGroupRole.REVISION_IN_USE)
        said = ImportDraft(revision=words)
        record.draft = {**(record.draft or {}), **said.model_dump(mode="json", exclude_unset=True)}

    # Kept with the model, and none of its plates takes the figures.
    if (
        file.role is FileInGroupRole.GOES_ALONG
        and main is not None
        and record.role == FileRole.MODEL
    ):
        aside = FileForPlateIn(import_id=record.id, role=FileRoleHere.LEAVE_OUT)
        before = (main.draft or {}).get("files", [])
        main.draft = {**(main.draft or {}), "files": [*before, aside.model_dump(mode="json")]}


def _settle_copies(session: Session, folder_id: UUID, paths: list[str]) -> None:
    """The same bytes as another file of the look: listed, and never an import."""
    for row in _rows_of_look(session, folder_id, paths):
        library.release_file(session, look_store.HOLDER, row.id)
        is_left_out = row.sha256 is not None and left_out.is_left_out(
            session, folder_id, row.sha256
        )
        row.state = FileState.LEFT_OUT if is_left_out else FileState.DUPLICATE


# --- 2. Adding the clear ones ---------------------------------------------------------------------


def _groups_to_add(factory: sessionmaker[Session], folder_id: UUID) -> int:
    with unit_of_work(factory) as session:
        _, look = _locked(session, folder_id)

        return len(_plan_in(look).to_add)


def _add_group(context: JobContext, folder_id: UUID, number: int) -> bool:
    """Whether some file of the group is still being read."""
    factory = context.session_factory

    while True:
        context.checkpoint()

        with unit_of_work(factory) as session:
            look = look_store.load(session, folder_id)
            group = _plan_in(look).to_add[number] if look else None

        if group is None or group.is_stopped or all(step.is_done for step in group.steps):
            return False

        position = next(at for at, step in enumerate(group.steps) if not step.is_done)

        try:
            with unit_of_work(factory) as session:
                model_id = _add_step(session, group, group.steps[position])

                if model_id is None:
                    return True

                _note(session, folder_id, number, position, model_id)
        except _NeedsOwner, DomainError:
            with unit_of_work(factory) as session:
                _note(session, folder_id, number, position, None)

            return False


class _NeedsOwner(Exception):
    """It can't be added without an answer. What this step did so far is taken back."""


def _note(
    session: Session, folder_id: UUID, number: int, position: int, model_id: UUID | None
) -> None:
    """Locks the look only now: adding has an order of its own, see ``locks.py``."""
    look = look_store.load(session, folder_id, lock=True)

    if look is None:
        return

    plan = _plan_in(look)
    group = plan.to_add[number]

    if model_id is None:
        group.is_stopped = True
    else:
        group.steps[position].is_done = True
        group.model_id = group.model_id or model_id

    _save_plan(look, plan)


def _add_step(session: Session, group: GroupToAdd, step: Step) -> UUID | None:
    """The model it is in now. None: a file of it is still being read."""
    adding.one_at_a_time(session)
    record = session.get(ImportRecord, step.import_id) if step.import_id else None

    if record is None or record.gone_at is not None:
        raise _NeedsOwner

    # The owner was faster, or an earlier run was stopped right after it.
    if record.status == ImportStatus.DONE and record.model_id is not None:
        return record.model_id

    files = [record, *goes_with(session, record)]

    if any(one.status in receiving.BEING_READ for one in files):
        return None

    # A file whose shape couldn't be read was no part of the promise "Add".
    if any(one.status == ImportStatus.FAILED for one in files):
        raise _NeedsOwner

    if group.model_id is not None:
        _say_where(session, record, step, group.model_id)

    page = review_page.detail(session, record.id)

    if page.review is None or page.next_question is not None or not page.review.can_save:
        raise _NeedsOwner

    added = adding.add(
        session,
        OWNER,
        record.id,
        version=page.version,
        outcome_key=page.review.outcome_key,
    )

    return added.model_id


def _say_where(session: Session, record: ImportRecord, step: Step, model_id: UUID) -> None:
    """The later files of a group go to the model that the first one became."""
    parts = library.parts_of(session, model_id)
    in_use = parts[0].best_revision if len(parts) == 1 else None

    if step.kind is StepKind.ALONG:
        belongs = BelongsTo(kind=Belongs.OLDER_FILE, model_id=model_id)
    elif in_use is None:
        raise _NeedsOwner
    elif step.kind is StepKind.REVISION:
        belongs = BelongsTo(
            kind=Belongs.NEW_REVISION,
            model_id=model_id,
            part_id=in_use.part_id,
            revision_id=in_use.revision_id,
        )
    else:
        belongs = BelongsTo(
            kind=Belongs.REVISION,
            model_id=model_id,
            part_id=in_use.part_id,
            revision_id=in_use.revision_id,
        )

    said = ImportDraft(belongs_to=belongs, revision=RevisionWords(use_now=step.use_now))
    fields = {"belongs_to", "revision"} if step.kind is StepKind.REVISION else {"belongs_to"}
    record.draft = {**(record.draft or {}), **said.model_dump(mode="json", include=fields)}
    session.flush()


# --- 3. Done --------------------------------------------------------------------------------------


def _finish(session: Session, folder: Folder, look: FirstLook, now: datetime) -> None:
    choices = look_store.choices_in(look)
    plan = choices.plan or AddPlan()
    facts = look_store.facts_in(look)
    look.state = FirstLookState.DONE
    # What couldn't be read still needs the owner.
    look_store.save_facts(
        look,
        LookFacts(unreadable=facts.unreadable, unreadable_count=facts.unreadable_count),
    )
    # The first look skipped the folders that this one replaced.
    first_check = now if choices.replaces else next_check(CheckInterval(folder.interval), now)
    folder.next_check_at = None if folder.is_paused else first_check

    if plan.left_out:
        words = history_words.left_out(len(plan.left_out), folder.name)
        history.log(
            session,
            OWNER,
            "import.cancelled",
            words.sentence,
            words.detail,
            target_type="watched_folder",
        )


def model_of_copy(session: Session, row: WatchedFile) -> UUID | None:
    """The model that has the bytes of this file."""
    if row.model_id is not None or row.stored_file_id is None:
        return row.model_id

    known = import_of(session, row.stored_file_id, None)

    return known.model_id if known else None
