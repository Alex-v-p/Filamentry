"""A name in the watched folder that isn't valid UTF-8, as old shares and unzipped files have."""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from filamentry.imports.folder_reading import read_root
from tests.test_imports_support import fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes"]

FOLDER = "/api/v1/imports/watched"


def latin_1(root: Path, name: bytes) -> Path:
    """A path whose name has these bytes, as Python gives it when it lists a folder."""
    return root / os.fsdecode(name)


def odd_names(root: Path) -> None:
    latin_1(root, b"m\xfcller.stl").write_bytes(b"solid")
    latin_1(root, b"notes\xfc.txt").write_bytes(b"not a model")
    latin_1(root, b"K\xfcche").mkdir()
    latin_1(root, b"K\xfcche/lid.stl").write_bytes(b"solid")
    latin_1(root, b"l\xfcnk.stl").symlink_to("elsewhere")


def test_a_name_that_is_not_text_is_listed_in_safe_words(tmp_path: Path) -> None:
    odd_names(tmp_path)
    (tmp_path / "good.stl").write_bytes(b"solid")

    listing = read_root(tmp_path)

    assert listing is not None
    assert list(listing.files) == ["good.stl"]
    assert listing.is_complete
    assert [line.split(" (")[0] for line in listing.skipped] == [
        "K\N{REPLACEMENT CHARACTER}che/",
        "l\N{REPLACEMENT CHARACTER}nk.stl",
        "m\N{REPLACEMENT CHARACTER}ller.stl",
    ]
    assert all(line.encode() for line in listing.skipped)


@pytest.mark.postgres
def test_the_check_goes_on_beside_such_a_name(folder: Folder, client: TestClient) -> None:
    good = folder.write("good.3mf", b"good", shape="good")
    folder.write("other.3mf", b"other", shape="other")
    folder.settle()
    folder.accept_all()
    odd_names(folder.root)

    assert folder.scan().available

    good.unlink()
    folder.settle()
    status = client.get(FOLDER).json()

    assert status["state"] == "available"
    assert status["missing_files"] == ["good.3mf"]
    assert len(status["skipped"]) == 3
