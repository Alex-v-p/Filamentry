from pathlib import Path

import pytest
from PIL import Image

from filamentry.imports.parsing import photos, reader
from filamentry.imports.parsing.types import ParseLimits
from tests.parsing_samples import picture

BROKEN_HEIC = b"\x00\x00\x00\x14ftypheic\x00\x00\x00\x00mif1"


def test_no_decoder_means_no_preview(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> None:
        raise ImportError(name)

    monkeypatch.setattr(photos, "import_module", missing)
    original = tmp_path / "photo.heic"
    original.write_bytes(BROKEN_HEIC)
    target = tmp_path / "preview.jpg"

    assert not photos.save_small_copy(original, target)
    assert original.read_bytes() == BROKEN_HEIC
    assert not target.exists()


def test_broken_heic_leaves_the_reader_available_for_the_next_photo(tmp_path: Path) -> None:
    original = tmp_path / "photo.heic"
    original.write_bytes(BROKEN_HEIC)
    output = tmp_path / "out"

    assert reader.draw_photo(original, output) is None
    assert original.read_bytes() == BROKEN_HEIC
    assert list(output.iterdir()) == []

    good = tmp_path / "good.png"
    good.write_bytes(picture())

    assert reader.draw_photo(good, output) == reader.THUMBNAIL_NAME


def test_heic_is_bounded_and_drawn_as_jpeg_without_metadata(tmp_path: Path) -> None:
    encoder = pytest.importorskip("pillow_heif")
    original = tmp_path / "photo.heic"
    source = Image.new("RGB", (640, 320), "red")
    exif = source.getexif()
    exif[0x8825] = {1: "N"}
    exif[0x010E] = "Synthetic location"
    encoder.from_pillow(source).save(original, exif=exif.tobytes())
    before = original.read_bytes()
    output = tmp_path / "out"

    assert reader.draw_photo(original, output, ParseLimits(max_file_bytes=len(before) - 1)) is None
    assert reader.draw_photo(original, output, max_pixels=100) is None
    assert reader.draw_photo(original, output, longest_side=160) == reader.JPEG_THUMBNAIL_NAME

    with Image.open(output / reader.JPEG_THUMBNAIL_NAME) as preview:
        assert preview.format == "JPEG"
        assert preview.size == (160, 80)
        assert not preview.getexif()
        assert "xmp" not in preview.info

    assert original.read_bytes() == before
