"""HTTP routes of the watched folders. Thin: validation and calls to the service."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.imports.folders import service
from filamentry.imports.folders.schemas import (
    ChangeFolderIn,
    FirstLookAddIn,
    FirstLookChoicesIn,
    FirstLookOut,
    FolderAnswerIn,
    FolderFileOut,
    FolderFilePlaceOut,
    FolderOut,
    FolderPath,
    FolderTreeOut,
    GroupStanding,
    LeftOutOut,
    MissingFolderFileOut,
    NewFolderIn,
    NewPlaceIn,
)
from filamentry.imports.schemas import CreatedId

router = APIRouter(prefix="/folders")


@router.get("")
def list_folders(session: SessionDep) -> list[FolderOut]:
    return service.list_folders(session)


@router.get("/tree")
def get_folder_tree(session: SessionDep, under: FolderPath | None = None) -> FolderTreeOut:
    """The subfolders of one place in the location; without ``under`` those at its top."""
    return service.folder_tree(session, under)


@router.post("", status_code=201)
def watch_folder(session: SessionDep, key: IdempotencyKey, new: NewFolderIn) -> FolderOut:
    request = new.model_dump(exclude={"automatic", "include_root"})
    request.update(new.model_dump(include={"automatic", "include_root"}, exclude_unset=True))

    if not new.automatic and "inner_folders" not in new.model_fields_set:
        request["inner_folders"] = "replace"

    folder = run_once(
        session,
        scope="imports.watch_folder",
        key=key,
        request=request,
        result_type=CreatedId,
        operation=lambda: CreatedId(id=service.watch(session, OWNER, new)),
    )

    return service.get_folder(session, folder.id)


@router.post("/check", status_code=204)
def check_all_folders(session: SessionDep, key: IdempotencyKey) -> None:
    change_once(
        session,
        scope="imports.check_folders",
        key=key,
        request={},
        operation=lambda: service.request_check(session, None),
    )


@router.get("/{folder_id}")
def get_folder(session: SessionDep, folder_id: UUID) -> FolderOut:
    return service.get_folder(session, folder_id)


@router.patch("/{folder_id}")
def change_folder(
    session: SessionDep, key: IdempotencyKey, folder_id: UUID, changes: ChangeFolderIn
) -> FolderOut:
    change_once(
        session,
        scope=f"imports.change_folder:{folder_id}",
        key=key,
        request=changes.model_dump(mode="json", exclude_unset=True),
        operation=lambda: service.change(session, OWNER, folder_id, changes),
    )

    return service.get_folder(session, folder_id)


@router.delete("/{folder_id}", status_code=204)
def unwatch_folder(session: SessionDep, key: IdempotencyKey, folder_id: UUID) -> None:
    change_once(
        session,
        scope=f"imports.unwatch_folder:{folder_id}",
        key=key,
        request={},
        operation=lambda: service.unwatch(session, OWNER, folder_id),
    )


@router.post("/{folder_id}/check", status_code=204)
def check_folder(session: SessionDep, key: IdempotencyKey, folder_id: UUID) -> None:
    change_once(
        session,
        scope=f"imports.check_folder:{folder_id}",
        key=key,
        request={},
        operation=lambda: service.request_check(session, folder_id),
    )


@router.post("/{folder_id}/end-check", status_code=204)
def end_folder_check(session: SessionDep, key: IdempotencyKey, folder_id: UUID) -> None:
    change_once(
        session,
        scope=f"imports.end_folder_check:{folder_id}",
        key=key,
        request={},
        operation=lambda: service.end_check(session, folder_id),
    )


@router.post("/{folder_id}/answer")
def answer_folder_question(
    session: SessionDep, key: IdempotencyKey, folder_id: UUID, given: FolderAnswerIn
) -> FolderOut:
    change_once(
        session,
        scope=f"imports.answer_folder:{folder_id}",
        key=key,
        request=given,
        operation=lambda: service.answer(session, OWNER, folder_id, given),
    )

    return service.get_folder(session, folder_id)


@router.get("/{folder_id}/new-files")
def list_new_folder_files(
    session: SessionDep, folder_id: UUID, limit: Limit = 50, offset: Offset = 0
) -> Page[FolderFileOut]:
    return service.new_files(session, folder_id, limit=limit, offset=offset)


@router.get("/{folder_id}/known-files")
def list_known_folder_files(
    session: SessionDep, folder_id: UUID, limit: Limit = 50, offset: Offset = 0
) -> Page[FolderFileOut]:
    """ "Already in your library"."""
    return service.known_files(session, folder_id, limit=limit, offset=offset)


@router.get("/{folder_id}/left-out")
def list_left_out_files(
    session: SessionDep, folder_id: UUID, limit: Limit = 50, offset: Offset = 0
) -> Page[LeftOutOut]:
    return service.left_out_files(session, folder_id, limit=limit, offset=offset)


@router.post("/{folder_id}/left-out/{left_out_id}/bring-back", status_code=204)
def bring_back_folder_file(
    session: SessionDep, key: IdempotencyKey, folder_id: UUID, left_out_id: UUID
) -> None:
    change_once(
        session,
        scope=f"imports.bring_back:{left_out_id}",
        key=key,
        request={},
        operation=lambda: service.bring_back(session, OWNER, folder_id, left_out_id),
    )


@router.get("/{folder_id}/missing")
def list_missing_folder_files(
    session: SessionDep, folder_id: UUID, limit: Limit = 50, offset: Offset = 0
) -> Page[MissingFolderFileOut]:
    return service.missing_files(session, folder_id, limit=limit, offset=offset)


@router.get("/{folder_id}/files/{file_id}/places")
def list_places_for_folder_file(
    session: SessionDep, folder_id: UUID, file_id: UUID
) -> list[FolderFilePlaceOut]:
    """ "Find it": files of the same kind, those with the same content first."""
    return service.places_for(session, folder_id, file_id)


@router.post("/{folder_id}/files/{file_id}/forget", status_code=204)
def forget_folder_file(
    session: SessionDep, key: IdempotencyKey, folder_id: UUID, file_id: UUID
) -> None:
    change_once(
        session,
        scope=f"imports.forget_folder_file:{file_id}",
        key=key,
        request={},
        operation=lambda: service.forget_file(session, OWNER, folder_id, file_id),
    )


@router.post("/{folder_id}/files/{file_id}/place", status_code=204)
def set_folder_file_place(
    session: SessionDep, key: IdempotencyKey, folder_id: UUID, file_id: UUID, place: NewPlaceIn
) -> None:
    change_once(
        session,
        scope=f"imports.set_file_place:{file_id}",
        key=key,
        request=place,
        operation=lambda: service.set_place(session, OWNER, folder_id, file_id, place.path),
    )


@router.get("/{folder_id}/first-look")
def get_first_look(
    session: SessionDep,
    folder_id: UUID,
    standing: GroupStanding | None = None,
    text: Annotated[str | None, Query(max_length=200)] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> FirstLookOut:
    return service.first_look(
        session, folder_id, standing=standing, text=text, limit=limit, offset=offset
    )


@router.patch("/{folder_id}/first-look", status_code=204)
def choose_in_first_look(
    session: SessionDep, key: IdempotencyKey, folder_id: UUID, choices: FirstLookChoicesIn
) -> None:
    change_once(
        session,
        scope=f"imports.first_look_choices:{folder_id}",
        key=key,
        request=choices.model_dump(mode="json", exclude_unset=True),
        operation=lambda: service.choose_in_first_look(session, folder_id, choices),
    )


@router.post("/{folder_id}/first-look/add", status_code=204)
def add_from_first_look(
    session: SessionDep, key: IdempotencyKey, folder_id: UUID, choice: FirstLookAddIn
) -> None:
    change_once(
        session,
        scope=f"imports.first_look_add:{folder_id}",
        key=key,
        request=choice,
        operation=lambda: service.add_from_first_look(session, OWNER, folder_id, choice),
    )


@router.delete("/{folder_id}/first-look", status_code=204)
def drop_first_look(session: SessionDep, key: IdempotencyKey, folder_id: UUID) -> None:
    change_once(
        session,
        scope=f"imports.drop_first_look:{folder_id}",
        key=key,
        request={},
        operation=lambda: service.drop_first_look(session, OWNER, folder_id),
    )
