"""The pictures of the owner's trial: adding, labelling, leaving out and deleting them.

Every change names its pictures, so a wrong result never touches the pictures around it.
"""

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER, Actor
from filamentry.ai import pictures, saved_prints, trial_history, trial_state
from filamentry.ai.contracts import TrialKind, TrialLabel
from filamentry.ai.models import Trial, TrialPicture
from filamentry.ai.pictures import TRIALS_FOLDER, PictureOrigin
from filamentry.ai.schemas_trials import (
    AddedPictures,
    AddOutcome,
    ChangedPictures,
    LabelsRequest,
    PictureView,
    SkippedPictures,
    SkipReason,
    TrialPictureOut,
    UploadedPicture,
)
from filamentry.ai.trial_intake import MAX_PICTURES, Candidate, Gate, read_copy, read_upload
from filamentry.alerts import service as alerts
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError

# "Remove all" offers Undo for a moment; long after that the pictures really go.
REMOVED_KEPT_FOR = timedelta(hours=1)
# The page sends one request per file. Quiet for this long means that the owner's choice is in.
UPLOAD_QUIET_AFTER = timedelta(seconds=60)
_READERS = 4


# ── Adding ──────────────────────────────────────────────────────────────────────────────────────
def upload(
    session: Session, trial_id: UUID, data: bytes, file_name: str | None, upload_id: UUID | None
) -> UploadedPicture:
    """One file. ``upload_id`` belongs to all files that were chosen together; the history gets one
    line for them (``record_uploads``). Without one it is told from the quiet after them."""
    picture = read_upload(data, file_name)
    trial = _hold_to_change(session, trial_id)

    return Gate(session, trial).admit(picture, upload_id=upload_id or trial.id)


def add_from_alert(session: Session, actor: Actor, trial_id: UUID, alert_id: UUID) -> AddedPictures:
    trial = _hold_to_change(session, trial_id)
    found = alerts.pictures_for_trial(session, alert_id)

    if not found:
        raise NotFoundError("The pictures of this alert are no longer kept.", code="no_pictures")

    # By where they came from, not by the present printer: a demo alert stays one.
    if any(PictureOrigin(one.origin) is not PictureOrigin.OWN_PRINTER for one in found):
        raise ConflictError(
            "These are demo pictures. A trial of your own needs pictures from your own printer.",
            code=SkipReason.DEMO_PICTURE,
        )

    candidates = [read_copy(one.data, PictureOrigin(one.origin), one.taken_at) for one in found]

    return _add(session, actor, trial, candidates)


def add_from_saved_print(
    session: Session, actor: Actor, trial_id: UUID, saved_print_id: UUID
) -> AddedPictures:
    trial = _hold_to_change(session, trial_id)
    files = saved_prints.pictures_for_trial(session, saved_print_id)

    if any(one.origin is not PictureOrigin.OWN_PRINTER for one in files):
        raise ConflictError(
            "These are demo pictures. A trial of your own needs pictures from your own printer.",
            code=SkipReason.DEMO_PICTURE,
        )

    # Thousands of them can be there, and reading a picture leaves the other threads their turn.
    with ThreadPoolExecutor(_READERS) as readers:
        return _add(session, actor, trial, readers.map(_read_saved, files))


def _read_saved(one: saved_prints.SavedFile) -> Candidate:
    try:
        data = pictures.path_of(one.path).read_bytes()
    except FileNotFoundError:
        return Candidate(one.origin, one.sha256, refused=SkipReason.NO_LONGER_KEPT)

    return read_copy(data, one.origin, one.taken_at, kept_path=one.path)


def _add(
    session: Session, actor: Actor, trial: Trial, candidates: Iterable[Candidate]
) -> AddedPictures:
    gate = Gate(session, trial)
    answers = [gate.admit(one) for one in candidates]
    outcomes = Counter(one.outcome for one in answers)
    reasons = Counter(one.reason for one in answers if one.reason is not None)
    added = [
        one.picture_id
        for one in answers
        if one.outcome is AddOutcome.ADDED and one.picture_id is not None
    ]

    if added:
        trial_history.pictures_added(session, actor, trial, len(added))

    return AddedPictures(
        added=len(added),
        already_there=outcomes[AddOutcome.ALREADY_THERE],
        skipped=[
            SkippedPictures(reason=reason, count=count) for reason, count in reasons.most_common()
        ],
        picture_ids=added,
    )


def _hold_to_change(session: Session, trial_id: UUID) -> Trial:
    """For everything that a run may not meet half-way."""
    trial_state.hold(session)
    trial = trial_state.get_own(session, trial_id)
    trial_state.require_no_run(session)

    return trial


# ── Labels and leaving out ──────────────────────────────────────────────────────────────────────
def label(session: Session, trial_id: UUID, wanted: LabelsRequest) -> ChangedPictures:
    """Also while a run goes: the scores don't depend on it. A label, or skipping, puts a picture
    that was left out back."""
    if wanted.skipped and wanted.label is not None:
        raise InvalidInputError("A skipped picture has no label.", code="label_and_skipped")

    trial_state.hold(session)
    trial = trial_state.get_own(session, trial_id)

    def change(row: TrialPicture) -> None:
        row.label = wanted.label
        row.skipped = wanted.skipped
        row.left_out = False

    return _change(_chosen(session, trial, wanted.picture_ids), change)


def leave_out(session: Session, trial_id: UUID, picture_ids: Sequence[UUID]) -> ChangedPictures:
    trial = _hold_to_change(session, trial_id)

    def change(row: TrialPicture) -> None:
        row.left_out = True

    return _change(_chosen(session, trial, picture_ids), change)


def remove_new(session: Session, trial_id: UUID) -> ChangedPictures:
    """For "Remove all": the pictures that came after the result, or all while there is none."""
    trial = _hold_to_change(session, trial_id)
    result = trial_state.result_run(session, trial.id)
    rows = [
        row
        for row in trial_state.in_order(session, trial.id)
        if result is None or row.added_after_run_id == result.id
    ]
    now = utc_now()

    def change(row: TrialPicture) -> None:
        row.removed_at = now

    return _change(rows, change)


def put_back(session: Session, trial_id: UUID, picture_ids: Sequence[UUID]) -> ChangedPictures:
    """Undoes leaving out and "Remove all", with the labels they had."""
    trial = _hold_to_change(session, trial_id)
    rows = _chosen(session, trial, picture_ids, also_removed=True)
    coming_back = sum(row.removed_at is not None for row in rows)

    if coming_back and len(trial_state.in_order(session, trial.id)) + coming_back > MAX_PICTURES:
        raise ConflictError("A trial holds 5,000 pictures.", code=SkipReason.TOO_MANY)

    def change(row: TrialPicture) -> None:
        row.left_out = False
        row.removed_at = None

    return _change(rows, change)


def delete(session: Session, trial_id: UUID, picture_ids: Sequence[UUID]) -> ChangedPictures:
    """Exactly these, for good, with what a run found in them."""
    trial = _hold_to_change(session, trial_id)
    rows = _chosen(session, trial, picture_ids, also_removed=True)
    _delete_rows(session, rows)

    return ChangedPictures(changed=len(rows), picture_ids=[row.id for row in rows])


def _delete_rows(session: Session, rows: Sequence[TrialPicture]) -> None:
    for row in rows:
        session.delete(row)

    session.flush()
    pictures.delete_after_commit(session, [row.path for row in rows if row.path])


def _chosen(
    session: Session, trial: Trial, picture_ids: Sequence[UUID], *, also_removed: bool = False
) -> list[TrialPicture]:
    """All of them or none: one that isn't in this trial refuses the request."""
    wanted = set(picture_ids)
    rows = session.scalars(
        select(TrialPicture)
        .where(TrialPicture.trial_id == trial.id, TrialPicture.id.in_(wanted))
        .execution_options(populate_existing=True)
    ).all()
    found = [row for row in rows if also_removed or row.removed_at is None]

    if len(found) != len(wanted):
        raise NotFoundError("Some of these pictures aren't in this trial.", code="not_in_trial")

    return found


def _change(
    rows: Sequence[TrialPicture], change: Callable[[TrialPicture], None]
) -> ChangedPictures:
    """Counts only the ones that are different afterwards."""
    changed = []

    for row in rows:
        before = _state_of(row)
        change(row)

        if _state_of(row) != before:
            changed.append(row.id)

    return ChangedPictures(changed=len(changed), picture_ids=changed)


def _state_of(row: TrialPicture) -> tuple[object, ...]:
    return row.label, row.skipped, row.left_out, row.removed_at


# ── Showing ─────────────────────────────────────────────────────────────────────────────────────
def listed(session: Session, trial_id: UUID, show: PictureView) -> list[TrialPictureOut]:
    trial = trial_state.get(session, trial_id)
    rows = trial_state.in_order(session, trial.id)

    return [shown(row, position) for position, row in enumerate(rows) if _is_in_view(row, show)]


def _is_in_view(row: TrialPicture, show: PictureView) -> bool:
    """The same groups as in the counts: a left-out picture is in no other one."""
    match show:
        case PictureView.ALL:
            return True
        case PictureView.LEFT_OUT:
            return row.left_out
        case PictureView.SKIPPED:
            return row.skipped and not row.left_out
        case PictureView.NOT_LABELLED:
            return row.label is None and not row.skipped and not row.left_out


def shown(row: TrialPicture, position: int) -> TrialPictureOut:
    return TrialPictureOut(
        id=row.id,
        position=position,
        taken_at=row.taken_at,
        file_name=row.file_name,
        origin=_origin_of(row),
        label=None if row.label is None else TrialLabel(row.label),
        skipped=row.skipped,
        left_out=row.left_out,
    )


def _origin_of(row: TrialPicture) -> PictureOrigin:
    """A backup from before it was stored doesn't say it: then the owner chose the file."""
    try:
        return PictureOrigin(row.origin)
    except ValueError:
        return PictureOrigin.OWNER_FILE


def picture(session: Session, trial_id: UUID, picture_id: UUID) -> TrialPicture:
    trial = trial_state.get(session, trial_id)
    row = session.get(TrialPicture, picture_id)

    if row is None or row.trial_id != trial.id or row.removed_at is not None:
        raise NotFoundError("This picture is no longer kept.")

    return row


def count_copies(session: Session, hashes: Sequence[str]) -> int:
    """How many of these pictures the owner's trial has a copy of (``alerts``)."""
    copies = (
        select(func.count(TrialPicture.sha256.distinct()))
        .join(Trial, Trial.id == TrialPicture.trial_id)
        .where(
            Trial.kind == TrialKind.OWN,
            TrialPicture.origin == PictureOrigin.OWN_PRINTER,
            TrialPicture.removed_at.is_(None),
            TrialPicture.sha256.in_(hashes),
        )
    )

    return session.scalar(copies) or 0


# ── In the background ───────────────────────────────────────────────────────────────────────────
def record_uploads(factory: sessionmaker[Session]) -> None:
    """One line in the history for all files that were chosen together."""
    with unit_of_work(factory) as session:
        quiet_since = utc_now() - UPLOAD_QUIET_AFTER

        if not _quiet_uploads(session, quiet_since):
            return

        # Now without uploads in between, and looked up again.
        trial_state.hold(session)

        for trial_id, upload_id in _quiet_uploads(session, quiet_since):
            _record_upload(session, trial_id, upload_id)


def _quiet_uploads(session: Session, quiet_since: datetime) -> list[tuple[UUID, UUID]]:
    found = session.execute(
        select(TrialPicture.trial_id, TrialPicture.upload_id)
        .where(TrialPicture.upload_id.is_not(None))
        .group_by(TrialPicture.trial_id, TrialPicture.upload_id)
        .having(func.max(TrialPicture.created_at) < quiet_since)
    ).all()

    return [(trial_id, upload_id) for trial_id, upload_id in found if upload_id is not None]


def _record_upload(session: Session, trial_id: UUID, upload_id: UUID) -> None:
    rows = session.scalars(
        select(TrialPicture).where(
            TrialPicture.trial_id == trial_id, TrialPicture.upload_id == upload_id
        )
    ).all()
    trial_history.pictures_added(session, OWNER, session.get_one(Trial, trial_id), len(rows))

    for row in rows:
        row.upload_id = None


def clean_up(factory: sessionmaker[Session]) -> None:
    now = utc_now()

    with unit_of_work(factory) as session:
        trial_state.hold(session)
        going = session.scalars(
            select(TrialPicture).where(TrialPicture.removed_at < now - REMOVED_KEPT_FOR)
        ).all()
        _delete_rows(session, going)

    pictures.remove_unreferenced(factory, TRIALS_FOLDER, _paths_in_use, now)


def _paths_in_use(session: Session) -> set[str]:
    paths = session.scalars(select(TrialPicture.path).where(TrialPicture.path.is_not(None)))

    return {path for path in paths if path is not None}
