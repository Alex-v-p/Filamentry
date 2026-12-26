"""The files of a model with what the watched folder and the plates say about them (D2)."""

from collections import defaultdict
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.catalogue.schemas_model import FileRow, ModelFiles, ProjectOfPlate
from filamentry.imports import service as imports
from filamentry.library import service as library


def model_files(session: Session, model_id: UUID) -> ModelFiles:
    rows = library.files_of_page(session, model_id)
    facts = imports.model_facts(session, [model_id])[model_id]
    project_of: dict[UUID, list[ProjectOfPlate]] = defaultdict(list)

    for plate in imports.plates_for_model(session, model_id):
        if plate.project is not None and plate.project.gone is None:
            project_of[plate.project.model_file_id].append(
                ProjectOfPlate(plate_id=plate.plate_id, plate_name=plate.name)
            )

    return ModelFiles(
        files=[
            FileRow(
                **row.model_dump(),
                folder_offline_since=(
                    facts.folder_offline_since if row.watched_path is not None else None
                ),
                project_of=project_of[row.id],
            )
            for row in rows
        ],
        is_being_added=facts.is_being_added,
    )
