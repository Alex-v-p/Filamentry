"""What the files of many models say, read at once: the library list asks for hundreds of them.

The number of queries never grows with the number of models.
"""

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from importlib import import_module
from typing import cast
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.imports.contracts import (
    ChannelRequirement,
    ImportProgress,
    ImportStatus,
    ModelFileFacts,
    PlateContent,
    PlateFacts,
)
from filamentry.imports.estimate_state import (
    JudgedEstimate,
    counting_estimates,
    judge_estimates,
)
from filamentry.imports.models import (
    Estimate,
    ImportRecord,
    Plate,
    PlateContentRow,
    WatchedFile,
    WatchedFolder,
)
from filamentry.imports.plates import content_of
from filamentry.imports.values import channel_from_json, total_of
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
    contents = _contents(session, plate_ids)
    estimates = counting_estimates(session, plate_ids)
    judged = judge_estimates(session, list(estimates.values()))
    by_model: defaultdict[UUID, list[PlateFacts]] = defaultdict(list)

    for plate in plates:
        estimate = estimates.get(plate.id)
        by_model[plate.model_id].append(
            _plate_facts(
                plate,
                tuple(contents.get(plate.id, ())),
                estimate,
                None if estimate is None else judged[estimate.id],
            )
        )

    return by_model


def _contents(session: Session, plate_ids: Sequence[UUID]) -> Mapping[UUID, list[PlateContent]]:
    by_plate: defaultdict[UUID, list[PlateContent]] = defaultdict(list)

    for row in session.scalars(
        select(PlateContentRow)
        .where(PlateContentRow.plate_id.in_(plate_ids))
        .order_by(PlateContentRow.plate_id, PlateContentRow.revision_id)
    ):
        by_plate[row.plate_id].append(content_of(row))

    return by_plate


def _plate_facts(
    plate: Plate,
    contents: tuple[PlateContent, ...],
    estimate: Estimate | None,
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

    if estimate is None or judged is None:
        return facts

    channels = tuple(_named(channel_from_json(data)) for data in estimate.channels)

    return replace(
        facts,
        channels=channels,
        total_grams=total_of(estimate.total_grams, channels),
        estimate_provenance=Provenance(estimate.source),
        estimate_state=judged.state,
        waste_missing=judged.waste_missing(channels, estimate.grams_include_waste),
    )


# --- Names of colours -----------------------------------------------------------------------------


def _named(channel: ChannelRequirement) -> ChannelRequirement:
    return replace(channel, colour_name=colour_name(channel.colour_name, channel.colour_hex))


def colour_name(name: str | None, hex_code: str | None) -> str | None:
    """The name as given, else that of the nearest swatch.

    STOPGAP: ``core/colours.py`` comes with the library's own work. Import its function directly
    once it is there. Until then a colour without a name is unknown, which never counts as a match.
    """
    try:
        named = import_module("filamentry.core.colours").colour_name
    except ModuleNotFoundError:
        return " ".join((name or "").split()) or None

    return cast(Callable[[str | None, str | None], str | None], named)(name, hex_code)


# --- The watched folder and files that are read now -----------------------------------------------


def _offline_since(session: Session, model_ids: Sequence[UUID]) -> Mapping[UUID, datetime]:
    """The models with a file in the watched folder, while that folder is out of reach."""
    since = session.scalar(
        select(WatchedFolder.state_since).where(WatchedFolder.state.in_(_OUT_OF_REACH))
    )

    if since is None:
        return {}

    from_folder = session.scalars(
        select(WatchedFile.model_id)
        .where(
            WatchedFile.model_id.in_(model_ids),
            WatchedFile.model_file_id.is_not(None),
            WatchedFile.state != FileState.FORGOTTEN,
        )
        .distinct()
    )

    return {model_id: since for model_id in from_folder if model_id is not None}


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
