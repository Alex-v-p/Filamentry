"""A crashing reader gets a second try; the files of an earlier read survive a failed one."""

import json
import os
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.jobs import Job, JobStatus
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import ParseLimits, ParseRefused
from tests.test_imports_support import (
    Importer,
    fake_reader,
    importer,
    library_notes,
)

__all__ = ["fake_reader", "importer", "library_notes"]


@pytest.mark.postgres
@pytest.mark.parametrize("code", ["reader_crashed", "took_too_long"])
def test_a_crashed_or_hung_reader_is_tried_once_more(
    code: str, importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    crash = ParseRefused(code, "The file could not be read.")
    record_id = importer.add({"bad.3mf": (b"bad", crash)})[0]

    with session_factory() as session, session.begin():
        job = session.scalars(select(Job)).one()
        assert job.status == JobStatus.QUEUED
        job.run_after = job.created_at

    importer.run()
    record = importer.record(record_id)

    assert (record.status, record.reason_code) == (ImportStatus.FAILED, code)


def test_a_failed_read_leaves_the_earlier_derived_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    served = tmp_path / "out" / reader.PREVIEW_NAME
    served.parent.mkdir()
    served.write_bytes(b"earlier preview")
    script = (
        "import json, os, pathlib, sys;"
        "job = json.load(sys.stdin);"
        "pathlib.Path(job['output_dir'], 'preview.glb').write_bytes(b'half');"
        "os.abort()"
    )
    monkeypatch.setattr(reader, "_child_command", lambda: [sys.executable, "-c", script])
    source = tmp_path / "part.stl"
    source.write_bytes(b"synthetic")

    with pytest.raises(ParseRefused):
        reader.read_file(source, source.name, served.parent)

    assert served.read_bytes() == b"earlier preview"
    assert list(served.parent.iterdir()) == [served]


@pytest.mark.parametrize(
    "claimed", ["../other/preview.glb", reader.PREVIEW_NAME], ids=["elsewhere", "never-written"]
)
def test_only_a_published_derived_file_is_named(
    claimed: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = {"result": {"kind": "plain_mesh", "preview_file": claimed, "thumbnail_file": claimed}}
    script = f"import sys; sys.stdin.read(); print({json.dumps(json.dumps(answer))})"
    monkeypatch.setattr(reader, "_child_command", lambda: [sys.executable, "-c", script])
    source = tmp_path / "part.stl"
    source.write_bytes(b"synthetic")

    parsed = reader.read_file(source, source.name, tmp_path / "out")

    assert (parsed.preview_file, parsed.thumbnail_file) == (None, None)


def test_an_abandoned_working_folder_is_removed_and_a_running_one_stays(tmp_path: Path) -> None:
    abandoned = tmp_path / "imports" / "one" / ".reading-old"
    running = tmp_path / "imports" / "two" / ".reading-new"

    for folder in (abandoned, running):
        folder.mkdir(parents=True)
        (folder / reader.PREVIEW_NAME).write_bytes(b"half")

    long_ago = time.time() - 3600
    os.utime(abandoned, (long_ago, long_ago))
    # The longest a read may take, which is more than one lease of its job.
    a_long_read = time.time() - ParseLimits().timeout_s
    os.utime(running, (a_long_read, a_long_read))

    reader.remove_abandoned_folders(tmp_path / "imports")

    assert not abandoned.exists()
    assert running.exists()
