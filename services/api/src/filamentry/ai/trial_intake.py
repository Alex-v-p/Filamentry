"""The one gate through which pictures come into a trial (docs/design/D7.md, "Trial").

A trial of the owner only holds pictures of an own printer. Where a picture came from is looked at
here for every way in, and nothing else may add a row.
"""

import io
import logging
import re
import struct
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePath
from uuid import UUID

from PIL import ExifTags, Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.ai import frames, pictures, trial_sample, trial_state
from filamentry.ai.contracts import TrialKind
from filamentry.ai.models import Trial, TrialPicture
from filamentry.ai.pictures import TRIALS_FOLDER, PictureOrigin
from filamentry.ai.schemas_trials import AddOutcome, SkipReason, UploadedPicture
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.ids import new_id

logger = logging.getLogger(__name__)

MAX_PICTURE_BYTES = 10 * 1024 * 1024
MAX_PICTURES = 5000
MAX_NAME_LENGTH = 200

_OWN_ORIGINS = (PictureOrigin.OWN_PRINTER, PictureOrigin.OWNER_FILE)
_FILES_OF_THE_OWNER = ("image/jpeg", "image/png")


@dataclass(frozen=True)
class Candidate:
    """A picture that was read, but isn't in a trial yet. ``refused``: it never can be."""

    origin: PictureOrigin
    sha256: str
    refused: SkipReason | None = None
    pixel_sha256: str = ""
    media_type: str = ""
    size_bytes: int = 0
    taken_at: datetime | None = None
    file_name: str | None = None
    # One of the two holds the picture: its bytes, or a kept picture of the app to take a copy of.
    data: bytes = b""
    kept_path: str | None = None


# ── Reading a picture, before the trials are held ───────────────────────────────────────────────
def read_upload(data: bytes, file_name: str | None) -> Candidate:
    """A file that the owner chose. ``data`` may be one byte longer than the limit, no more."""
    if len(data) > MAX_PICTURE_BYTES:
        return Candidate(
            PictureOrigin.OWNER_FILE, pictures.file_hash(data), refused=SkipReason.TOO_LARGE
        )

    return _read(
        data,
        PictureOrigin.OWNER_FILE,
        allowed=_FILES_OF_THE_OWNER,
        file_name=_plain_name(file_name),
    )


def read_copy(
    data: bytes, origin: PictureOrigin, taken_at: datetime, *, kept_path: str | None = None
) -> Candidate:
    """A picture that the app kept of a print, with the origin and the time it was stored with."""
    return _read(data, origin, allowed=frames.RASTER_TYPES, taken_at=taken_at, kept_path=kept_path)


def _read(
    data: bytes,
    origin: PictureOrigin,
    *,
    allowed: Sequence[str],
    taken_at: datetime | None = None,
    file_name: str | None = None,
    kept_path: str | None = None,
) -> Candidate:
    sha256 = pictures.file_hash(data)

    # Before its format: the recording has drawings that no trial could hold anyway.
    if origin not in _OWN_ORIGINS or trial_sample.is_known_file(sha256):
        return Candidate(origin, sha256, refused=SkipReason.DEMO_PICTURE)

    media_type = frames.readable_type(data)
    pixel_sha256 = pictures.pixel_hash(data) if media_type in allowed else None

    if media_type is None or pixel_sha256 is None:
        return Candidate(origin, sha256, refused=SkipReason.NOT_A_PICTURE)

    if trial_sample.is_known_picture(pixel_sha256):
        return Candidate(origin, sha256, refused=SkipReason.DEMO_PICTURE)

    return Candidate(
        origin=origin,
        sha256=sha256,
        pixel_sha256=pixel_sha256,
        media_type=media_type,
        size_bytes=len(data),
        taken_at=taken_at or taken_time(data),
        file_name=file_name,
        # A kept picture is read again when it is copied, so thousands don't stay in memory.
        data=b"" if kept_path else data,
        kept_path=kept_path,
    )


def _plain_name(name: str | None) -> str | None:
    """Only for showing and sorting. It is never used as a path."""
    last = PurePath((name or "").replace("\\", "/")).name
    printable = "".join(letter for letter in last if letter.isprintable()).strip()

    return None if printable in ("", "..") else printable[:MAX_NAME_LENGTH]


def taken_time(data: bytes) -> datetime | None:
    """When the camera says it took the picture. None: it doesn't say, or not in a usable way.

    Never the date of the file: copying changes that. Call it only for a picture whose size in
    pixels was checked.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")

            with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as image:
                details = image.getexif().get_ifd(ExifTags.IFD.Exif)
    except OSError, ValueError, SyntaxError, TypeError, LookupError, struct.error:
        # What Pillow raises for damaged details differs per format.
        return None

    return _moment(
        details.get(ExifTags.Base.DateTimeOriginal), details.get(ExifTags.Base.OffsetTimeOriginal)
    )


def _moment(written: object, offset: object) -> datetime | None:
    if not isinstance(written, str):
        return None

    zone = offset.strip("\0 ") if isinstance(offset, str) else ""
    has_zone = re.fullmatch(r"[+-][0-9]{2}:[0-9]{2}", zone) is not None

    try:
        local = datetime.strptime(  # noqa: DTZ007 - it gets its zone below
            written.strip("\0 "), "%Y:%m:%d %H:%M:%S"
        )
        aware = (
            datetime.fromisoformat(f"{local.isoformat()}{zone}")
            if has_zone
            else local.replace(tzinfo=local_timezone())
        )

        return aware.astimezone(UTC)
    except ValueError, OverflowError:
        return None


# ── The gate ────────────────────────────────────────────────────────────────────────────────────
class Gate:
    """For one trial, while the caller holds the trials (``trial_state.hold``)."""

    def __init__(self, session: Session, trial: Trial) -> None:
        self._session = session
        self._trial = trial
        rows = session.scalars(select(TrialPicture).where(TrialPicture.trial_id == trial.id)).all()
        self._by_hash = {row.sha256: row for row in rows}
        present = [row for row in rows if row.removed_at is None]
        self._count = len(present)
        self._seconds = {_second(row.taken_at) for row in present if row.taken_at is not None}
        result = trial_state.result_run(session, trial.id)
        self._after_run_id = None if result is None else result.id

    def admit(self, picture: Candidate, *, upload_id: UUID | None = None) -> UploadedPicture:
        """Puts it in the trial, not labelled, or says why not."""
        if self._trial.kind != TrialKind.OWN or picture.origin not in _OWN_ORIGINS:
            return _skipped(SkipReason.DEMO_PICTURE)

        if picture.refused is not None:
            return _skipped(picture.refused)

        known = self._by_hash.get(picture.sha256)

        if known is not None and known.removed_at is None:
            return UploadedPicture(
                outcome=AddOutcome.ALREADY_THERE, reason=None, picture_id=known.id
            )

        if picture.taken_at is not None and _second(picture.taken_at) in self._seconds:
            return _skipped(SkipReason.SAME_SECOND)

        if self._count >= MAX_PICTURES:
            return _skipped(SkipReason.TOO_MANY)

        row = self._insert(picture, upload_id) if known is None else self._again(known, upload_id)
        self._by_hash[row.sha256] = row
        self._count += 1

        if row.taken_at is not None:
            self._seconds.add(_second(row.taken_at))

        return UploadedPicture(outcome=AddOutcome.ADDED, reason=None, picture_id=row.id)

    def admit_sample_set(self) -> None:
        """The sample pictures with their labels. They have no file: they come with the app."""
        if self._trial.kind != TrialKind.SAMPLE:
            raise ValueError("Sample pictures never go into a trial of the owner.")

        self._session.add_all(
            TrialPicture(
                trial_id=self._trial.id,
                position=position,
                origin=PictureOrigin.SAMPLE_SET,
                label=one.label,
                skipped=False,
                left_out=False,
                file_name=one.name,
                media_type=trial_sample.MEDIA_TYPE,
                size_bytes=one.size_bytes,
                sha256=one.sha256,
                pixel_sha256=one.pixel_sha256,
            )
            for position, one in enumerate(trial_sample.sample_pictures())
        )
        self._session.flush()

    def _insert(self, picture: Candidate, upload_id: UUID | None) -> TrialPicture:
        picture_id = new_id()
        row = TrialPicture(
            id=picture_id,
            trial_id=self._trial.id,
            # Own pictures are sorted by time and name (``trial_state.in_order``).
            position=0,
            origin=picture.origin,
            skipped=False,
            left_out=False,
            taken_at=picture.taken_at,
            file_name=picture.file_name,
            media_type=picture.media_type,
            size_bytes=picture.size_bytes,
            sha256=picture.sha256,
            pixel_sha256=picture.pixel_sha256,
            path=_store(self._trial.id, picture_id, picture),
            added_after_run_id=self._after_run_id,
            upload_id=upload_id,
        )
        self._session.add(row)
        self._session.flush()

        return row

    def _again(self, row: TrialPicture, upload_id: UUID | None) -> TrialPicture:
        """It was taken away a moment ago and its file is still there. It starts as a new one."""
        row.removed_at = None
        row.created_at = utc_now()
        row.label = None
        row.skipped = False
        row.left_out = False
        row.added_after_run_id = self._after_run_id
        row.upload_id = upload_id
        self._session.flush()

        return row


def _skipped(reason: SkipReason) -> UploadedPicture:
    return UploadedPicture(outcome=AddOutcome.SKIPPED, reason=reason, picture_id=None)


def _second(moment: datetime) -> int:
    return int(moment.timestamp())


def _store(trial_id: UUID, picture_id: UUID, picture: Candidate) -> str:
    if picture.kept_path is None:
        return pictures.save(TRIALS_FOLDER, trial_id, picture_id, picture.media_type, picture.data)

    source = pictures.path_of(picture.kept_path)
    relative = f"{TRIALS_FOLDER}/{trial_id}/{picture_id}{source.suffix}"
    target = pictures.path_of(relative)
    target.parent.mkdir(parents=True, exist_ok=True)

    try:
        # A second name for the same bytes takes no room, so this works with a full disk too (D7,
        # criterion 39). Deleting one of the two leaves the other.
        target.hardlink_to(source)
    except OSError:
        return pictures.save(
            TRIALS_FOLDER, trial_id, picture_id, picture.media_type, source.read_bytes()
        )

    # The clean-up leaves young files alone, and this one has no row until the caller commits.
    target.touch()

    return relative


# ── Before a run ────────────────────────────────────────────────────────────────────────────────
def expel_demo_pictures(session: Session, trial: Trial) -> None:
    """Looks again at what is in a trial of the owner. After a backup was put back, or with a newer
    list of known pictures, one can be there that would be refused today."""
    if trial.kind != TrialKind.OWN:
        return

    rows = session.scalars(select(TrialPicture).where(TrialPicture.trial_id == trial.id)).all()
    going = [row for row in rows if _is_of_the_app(row)]

    if not going:
        return

    for row in going:
        session.delete(row)

    session.flush()
    pictures.delete_after_commit(session, [row.path for row in going if row.path])
    logger.warning("%d demo pictures were taken out of a trial", len(going))


def _is_of_the_app(row: TrialPicture) -> bool:
    return (
        row.origin in (PictureOrigin.RECORDING, PictureOrigin.SAMPLE_SET)
        or trial_sample.is_known_file(row.sha256)
        or trial_sample.is_known_picture(row.pixel_sha256)
    )
