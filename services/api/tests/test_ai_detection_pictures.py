"""Keeping pictures: first the database, then the file, and nothing outside the own folders."""

import io
import os
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from PIL import Image
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import frames, pictures
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work


def _png(colour: str, **options: int) -> bytes:
    target = io.BytesIO()
    Image.new("RGB", (8, 6), colour).save(target, "PNG", **options)

    return target.getvalue()


def _save(folder: str = pictures.SAVED_FOLDER, owner_id: UUID | None = None) -> str:
    return pictures.save(folder, owner_id or uuid4(), uuid4(), "image/png", _png("red"))


def _make_old(relative: str) -> None:
    then = (utc_now() - timedelta(hours=1)).timestamp()
    os.utime(pictures.path_of(relative), (then, then))


def test_the_same_picture_in_another_file_has_the_same_pixels() -> None:
    small = _png("red", compress_level=9)
    large = _png("red", compress_level=0)

    assert pictures.file_hash(small) != pictures.file_hash(large)
    assert pictures.pixel_hash(small) == pictures.pixel_hash(large)
    assert pictures.pixel_hash(small) != pictures.pixel_hash(_png("blue"))


def test_a_damaged_or_far_too_large_picture_has_no_pixels(monkeypatch: pytest.MonkeyPatch) -> None:
    assert pictures.pixel_hash(b"\x89PNG\r\n\x1a\nsynthetic") is None

    monkeypatch.setattr(pictures, "MOST_PIXELS", 47)

    assert pictures.pixel_hash(_png("red")) is None


@pytest.mark.parametrize(
    "path", ["../secret/a.png", "saved/../a.png", "prints/one/a.png", "/etc/x/y", "saved/a.png"]
)
def test_only_paths_of_kept_pictures_are_followed(path: str) -> None:
    with pytest.raises(ValueError, match="kept picture"):
        pictures.path_of(path)


def test_the_pictures_of_alerts_are_not_written_here() -> None:
    with pytest.raises(ValueError, match="another module"):
        pictures.save("alerts", uuid4(), uuid4(), "image/png", b"")


@pytest.mark.postgres
def test_a_file_goes_only_when_the_deletion_was_saved(
    session_factory: sessionmaker[Session],
) -> None:
    path = _save()

    with session_factory() as session:
        session.execute(text("SELECT 1"))
        pictures.delete_after_commit(session, [path])
        session.rollback()
        session.execute(text("SELECT 1"))
        session.commit()

    assert pictures.path_of(path).exists()

    with unit_of_work(session_factory) as session:
        session.execute(text("SELECT 1"))
        pictures.delete_after_commit(session, [path])

    assert not pictures.path_of(path).exists()


@pytest.mark.postgres
def test_the_clean_up_takes_only_old_files_without_a_row(
    session_factory: sessionmaker[Session],
) -> None:
    lost, young, in_use = _save(), _save(), _save()
    of_a_trial = _save(pictures.TRIALS_FOLDER)

    for path in (lost, in_use, of_a_trial):
        _make_old(path)

    def clean_up() -> None:
        pictures.remove_unreferenced(
            session_factory, pictures.SAVED_FOLDER, lambda _: {in_use}, utc_now()
        )

    # After a restore everything that was there stays until the next good backup.
    frames.keep_older_pictures()
    clean_up()
    assert pictures.path_of(lost).exists()

    frames.let_go_of_older_pictures()
    clean_up()

    assert not pictures.path_of(lost).exists()
    assert all(pictures.path_of(path).exists() for path in (young, in_use, of_a_trial))
