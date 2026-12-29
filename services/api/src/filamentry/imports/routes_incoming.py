"""HTTP routes of files on their way in: reading, reviewing, adding and discarding them.

Legacy clients can review before adding. Quick drops file the original on receipt.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, Query, UploadFile

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.errors import InvalidInputError
from filamentry.core.idempotency import IdempotencyKey, change_once, hold_key, run_once
from filamentry.core.pagination import Limit, Offset
from filamentry.imports import (
    adding,
    discarding,
    drafts,
    incoming_list,
    pairing,
    receiving,
    review_page,
)
from filamentry.imports.contracts_adding import Device, StatusFilter
from filamentry.imports.drops import service as drops
from filamentry.imports.drops.schemas import UploadOut
from filamentry.imports.incoming_list import ImportSort, ListFilters, SourceFilter, Within
from filamentry.imports.receiving import HandedIn
from filamentry.imports.schemas_adding import (
    AddedOut,
    AddIn,
    DiscardedOut,
    DraftChangeIn,
    ImportDetailOut,
    ImportIdsIn,
    ImportListOut,
)

router = APIRouter()


@router.post("/uploads/files", status_code=201)
def upload_import(
    session: SessionDep,
    key: IdempotencyKey,
    file: Annotated[UploadFile, File()],
    drop_id: Annotated[UUID, Form()],
    device: Annotated[Device | None, Form()] = None,
    item_id: Annotated[UUID | None, Form()] = None,
    relative_path: Annotated[str | None, Form(max_length=1024)] = None,
    expected_count: Annotated[int | None, Form(ge=1, le=2**31 - 1)] = None,
    proxy_refused_bytes: Annotated[int | None, Form(gt=0, le=2**53 - 1)] = None,
) -> UploadOut:
    """One file of a drop. A refused one is an answer too, with ``turned_down`` and its reason."""
    # Storing a large file takes a while; a look-up in that time must not close the key.
    hold_key(session, key)

    if proxy_refused_bytes is not None and (item_id is None or file.size != 0):
        raise InvalidInputError("Report a size refusal with an item ID and no file bytes.")

    found = receiving.look_at(file.file, file.filename)
    if item_id is not None:
        path = drops.checked_path(relative_path)

        return run_once(
            session,
            scope=f"imports.upload_item:{drop_id}:{item_id}",
            key=key,
            request={
                "name": found.name,
                "sha": found.sha256,
                "relative_path": path,
                "device": device,
                "expected_count": expected_count,
                **({"proxy_refused_bytes": proxy_refused_bytes} if proxy_refused_bytes else {}),
            },
            result_type=UploadOut,
            operation=lambda: drops.receive_item(
                session,
                file.file,
                found,
                drop_id,
                item_id,
                device,
                path,
                expected_count,
                proxy_refused_bytes=proxy_refused_bytes,
            ),
        )

    result = run_once(
        session,
        scope="imports.upload_file",
        key=key,
        request={"drop": drop_id, "file": [found.name, found.sha256]},
        result_type=HandedIn,
        operation=lambda: receiving.receive(session, file.file, found, drop_id, device),
    )
    session.flush()

    row = incoming_list.row_of(session, result.id)

    return UploadOut(**row.model_dump(), stored=row.status != "turned_down")


@router.get("/files")
def list_import_files(
    session: SessionDep,
    status: StatusFilter | None = None,
    source: Annotated[SourceFilter | None, Query(alias="from")] = None,
    folder_id: UUID | None = None,
    within: Within | None = None,
    text: Annotated[str | None, Query(max_length=200)] = None,
    ids: Annotated[list[UUID] | None, Query(max_length=200)] = None,
    sort: ImportSort = ImportSort.NEWEST,
    limit: Limit = 50,
    offset: Offset = 0,
) -> ImportListOut:
    """All imports. The counts per status follow the other filters."""
    filters = ListFilters(source, folder_id, within, text, tuple(ids or ()))

    return incoming_list.list_imports(
        session, filters, status=status, sort=sort, limit=limit, offset=offset
    )


@router.post("/files/discard")
def discard_imports(session: SessionDep, key: IdempotencyKey, choice: ImportIdsIn) -> DiscardedOut:
    """Also for a file that waits or is being read, and to take a row out of the list."""
    return run_once(
        session,
        scope="imports.discard",
        key=key,
        request=choice,
        result_type=DiscardedOut,
        operation=lambda: discarding.discard(session, OWNER, choice.ids),
    )


@router.post("/files/put-back", status_code=204)
def put_back_imports(session: SessionDep, key: IdempotencyKey, choice: ImportIdsIn) -> None:
    """ "Undo" of discarding, as long as the bytes are there."""
    change_once(
        session,
        scope="imports.put_back",
        key=key,
        request=choice,
        operation=lambda: discarding.put_back(session, choice.ids),
    )


@router.get("/files/{import_id}")
def get_import_file(session: SessionDep, import_id: UUID) -> ImportDetailOut:
    return review_page.detail(session, import_id)


@router.patch("/files/{import_id}/draft")
def change_import_draft(
    session: SessionDep, key: IdempotencyKey, import_id: UUID, change: DraftChangeIn
) -> ImportDetailOut:
    """Saves what the owner typed or chose, and works everything out again."""
    change_once(
        session,
        scope=f"imports.draft:{import_id}",
        key=key,
        request=change.model_dump(mode="json", exclude_unset=True),
        operation=lambda: drafts.change_draft(session, import_id, change),
    )
    session.flush()

    return review_page.detail(session, import_id)


@router.post("/files/{import_id}/add")
def add_import(
    session: SessionDep, key: IdempotencyKey, import_id: UUID, choice: AddIn
) -> AddedOut:
    """Files everything in one step, or nothing. 409 `outcome_changed` when it would do something
    else than the page showed."""
    return run_once(
        session,
        scope=f"imports.add:{import_id}",
        key=key,
        request=choice,
        result_type=AddedOut,
        operation=lambda: adding.add(
            session, OWNER, import_id, version=choice.version, outcome_key=choice.outcome_key
        ),
    )


@router.post("/files/{import_id}/read-again")
def read_import_again(session: SessionDep, key: IdempotencyKey, import_id: UUID) -> ImportDetailOut:
    change_once(
        session,
        scope=f"imports.read_again:{import_id}",
        key=key,
        request={},
        operation=lambda: receiving.read_again(session, import_id),
    )
    session.flush()

    return review_page.detail(session, import_id)


@router.post("/files/{import_id}/keep-apart")
def keep_imports_apart(
    session: SessionDep, key: IdempotencyKey, import_id: UUID
) -> ImportDetailOut:
    """ "Keep them apart": the files that go with this one become imports of their own."""
    change_once(
        session,
        scope=f"imports.keep_apart:{import_id}",
        key=key,
        request={},
        operation=lambda: pairing.keep_apart(session, import_id),
    )
    session.flush()

    return review_page.detail(session, import_id)


@router.post("/uploads/files/{import_id}/replacement")
def replace_import_file(
    session: SessionDep,
    key: IdempotencyKey,
    import_id: UUID,
    file: Annotated[UploadFile, File()],
) -> ImportDetailOut:
    """ "Replace the file": the same import and address, and what was typed stays."""
    hold_key(session, key)
    found = receiving.look_at(file.file, file.filename)
    change_once(
        session,
        scope=f"imports.replace_file:{import_id}",
        key=key,
        request={"file": [found.name, found.sha256]},
        operation=lambda: receiving.replace_file(session, import_id, file.file, found),
    )
    session.flush()

    return review_page.detail(session, import_id)


@router.post("/files/{import_id}/undo-replacement")
def undo_import_replacement(
    session: SessionDep, key: IdempotencyKey, import_id: UUID
) -> ImportDetailOut:
    change_once(
        session,
        scope=f"imports.undo_replacement:{import_id}",
        key=key,
        request={},
        operation=lambda: receiving.undo_replacing(session, import_id),
    )
    session.flush()

    return review_page.detail(session, import_id)


@router.post("/uploads/files/{import_id}/sliced", status_code=201)
def upload_sliced_file(
    session: SessionDep,
    key: IdempotencyKey,
    import_id: UUID,
    file: Annotated[UploadFile, File()],
) -> ImportDetailOut:
    """ "Add the .gcode" on a review: only a .gcode can be added here."""
    hold_key(session, key)
    found = receiving.look_at(file.file, file.filename)
    change_once(
        session,
        scope=f"imports.add_sliced:{import_id}",
        key=key,
        request={"file": [found.name, found.sha256]},
        operation=lambda: receiving.add_sliced_file(session, import_id, file.file, found),
    )
    session.flush()

    return review_page.detail(session, import_id)
