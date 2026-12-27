"""What the files of many models say, read at once: the library list asks for hundreds of them.

The number of queries never grows with the number of models.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from filamentry.core.colours import colour_name
from filamentry.core.signals import Provenance
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    ImportProgress,
    ImportStatus,
    ModelFileFacts,
    PlateContent,
    PlateFacts,
)
from filamentry.imports.estimate_state import JudgedEstimate, judge_plates
from filamentry.imports.figure_catch_up import present_states
from filamentry.imports.figures.plate_state import PlateState
from filamentry.imports.folders import service as folders
from filamentry.imports.models import (
    ImportRecord,
    Plate,
    WatchedFile,
    WatchedFolder,
)
from filamentry.imports.values import shown_figures
from filamentry.imports.watched_disk import FolderState
from filamentry.imports.watched_states import FileState

_BEING_READ = (ImportStatus.QUEUED, ImportStatus.PARSING)
_OUT_OF_REACH = (FolderState.UNAVAILABLE, FolderState.OTHER_DISK)


def model_facts(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, ModelFileFacts]:
    """An answer for every ID, also for a model without files."""
    plates = _plates(session, model_ids)
    offline = _offline_since(session, model_ids)
    being_added = _being_added(session, model_ids)

    return {
        model_id: ModelFileFacts(
            plates=tuple(plates.get(model_id, ())),
            folder_offline_since=offline.get(model_id),
            is_being_added=model_id in being_added,
        )
        for model_id in model_ids
    }


def models_of_plates(session: Session, plate_ids: Sequence[UUID]) -> dict[UUID, UUID]:
    """The model of each plate, also of an archived one. Plates that are gone are left out."""
    rows = session.execute(select(Plate.id, Plate.model_id).where(Plate.id.in_(plate_ids)))

    return {row.id: row.model_id for row in rows}


# --- Plates ---------------------------------------------------------------------------------------


def _plates(session: Session, model_ids: Sequence[UUID]) -> Mapping[UUID, list[PlateFacts]]:
    plates = session.scalars(
        select(Plate)
        .where(Plate.model_id.in_(model_ids), Plate.archived_at.is_(None))
        .order_by(Plate.model_id, Plate.position, Plate.id)
    ).all()
    plate_ids = [plate.id for plate in plates]
    states = present_states(session, plate_ids)
    judged = judge_plates(session, plate_ids, states)
    by_model: defaultdict[UUID, list[PlateFacts]] = defaultdict(list)

    for plate in plates:
        by_model[plate.model_id].append(
            _plate_facts(plate, _contents(states[plate.id]), judged.get(plate.id))
        )

    return by_model


def _contents(state: PlateState) -> tuple[PlateContent, ...]:
    contents = [
        PlateContent(UUID(one.revision), one.copies) for one in state.contents if one.revision
    ]

    return tuple(sorted(contents, key=lambda one: one.revision_id))


def _plate_facts(
    plate: Plate,
    contents: tuple[PlateContent, ...],
    judged: JudgedEstimate | None,
) -> PlateFacts:
    facts = PlateFacts(
        plate_id=plate.id,
        name=plate.name,
        slicer_plate_id=plate.slicer_plate_id,
        contents=contents,
        contents_known=bool(contents) and not plate.unassigned_objects,
        channels=(),
        total_grams=None,
        estimate_provenance=None,
        estimate_state=None,
        waste_missing=False,
    )

    if judged is None:
        return facts

    channels, total_grams, _ = shown_figures(judged.estimate)

    return replace(
        facts,
        channels=tuple(_named(channel) for channel in channels),
        total_grams=total_grams,
        estimate_provenance=Provenance(judged.estimate.source),
        estimate_state=_counts_as(judged.state_of_grams),
        waste_missing=judged.entry.figures.misses_waste,
    )


def _counts_as(state: EstimateState) -> EstimateState:
    """Figures that couldn't be compared count as old, and the planner only knows that reason.

    It is the state of the grams: that only the time is missing says nothing about filament (D1).
    """
    return EstimateState.OLD if state is EstimateState.COULDNT_COMPARE else state


# --- Names of colours -----------------------------------------------------------------------------


def _named(channel: ChannelRequirement) -> ChannelRequirement:
    return replace(channel, colour_name=colour_name(channel.colour_name, channel.colour_hex))


# --- Watched folders and files that are read now --------------------------------------------------


def _offline_since(session: Session, model_ids: Sequence[UUID]) -> Mapping[UUID, datetime]:
    """The models with a file in a watched folder, while that folder is out of reach."""
    chosen = folders.offline_since(session, model_ids)
    # The whole location as one folder: it rests once a folder in it is chosen.
    since = session.scalar(
        select(WatchedFolder.state_since).where(WatchedFolder.state.in_(_OUT_OF_REACH))
    )

    if since is None:
        return chosen

    from_folder = session.scalars(
        select(WatchedFile.model_id)
        .where(
            WatchedFile.folder_id.is_(None),
            WatchedFile.model_id.in_(model_ids),
            WatchedFile.model_file_id.is_not(None),
            WatchedFile.state != FileState.FORGOTTEN,
        )
        .distinct()
    )

    return {**{model_id: since for model_id in from_folder if model_id is not None}, **chosen}


def _being_added(session: Session, model_ids: Sequence[UUID]) -> set[UUID]:
    model_id = func.coalesce(ImportRecord.model_id, ImportRecord.target_model_id)

    return set(
        session.scalars(
            select(model_id).where(
                ImportRecord.status.in_(_BEING_READ),
                or_(
                    ImportRecord.model_id.in_(model_ids),
                    ImportRecord.target_model_id.in_(model_ids),
                ),
            )
        )
    )


def watched_progress(session: Session) -> ImportProgress | None:
    """How far the files of the watched folder are. None when none is being read.

    Every file is a record of its own, so what belongs together is found by time: the files whose
    reading overlaps, up to a moment at which nothing was being read.
    """
    from_folder = ImportRecord.source == "watched"
    unfinished = session.execute(
        select(func.count(), func.min(ImportRecord.created_at)).where(
            from_folder, ImportRecord.status.in_(_BEING_READ)
        )
    ).one()
    waiting, began_at = unfinished

    if not waiting:
        return None

    done = 0
    finished = session.execute(
        select(ImportRecord.created_at, ImportRecord.finished_at)
        .where(
            from_folder,
            ImportRecord.status.not_in(_BEING_READ),
            ImportRecord.finished_at.is_not(None),
        )
        .order_by(ImportRecord.finished_at.desc())
    )

    for created_at, finished_at in finished:
        if finished_at is None or finished_at < began_at:
            break

        done += 1
        began_at = min(began_at, created_at)

    # Chosen in the preview, but not copied yet.
    to_copy = session.scalar(
        select(func.count()).select_from(WatchedFile).where(WatchedFile.state == FileState.ACCEPTED)
    )

    return ImportProgress(done=done, total=done + waiting + (to_copy or 0))
