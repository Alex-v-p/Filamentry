"""Hostile and damaged files (H26 to H28, F6 to F16, F24)."""

import sys
import time
import zipfile
from pathlib import Path

import pytest

from filamentry.imports.parsing import reader
from filamentry.imports.parsing.document import parse_document
from filamentry.imports.parsing.types import ParsedFile, ParseLimits, ParseRefused
from tests import parsing_samples as samples

MODEL = "3D/3dmodel.model"


def _parse(path: Path, limits: ParseLimits | None = None) -> ParsedFile:
    return parse_document(path, path.name, path.parent, limits or ParseLimits())


def _refusal(path: Path, limits: ParseLimits | None = None) -> str:
    with pytest.raises(ParseRefused) as refused:
        _parse(path, limits)

    assert refused.value.message.endswith(".")

    return refused.value.code


def _model(tmp_path: Path, document: str) -> Path:
    return samples.write_zip(tmp_path / "model.3mf", {MODEL: document})


@pytest.mark.parametrize(
    "declaration",
    [
        '<!DOCTYPE m [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]>',
        '<!DOCTYPE m [<!ENTITY a SYSTEM "file:///etc/hostname">]>',
        '<!DOCTYPE m SYSTEM "http://invalid.example/m.dtd">',
    ],
)
def test_document_type_declarations_are_refused(declaration: str, tmp_path: Path) -> None:
    assert _refusal(_model(tmp_path, f"{declaration}<model/>")) == "unsafe_xml"


def test_deeply_nested_xml_is_refused(tmp_path: Path) -> None:
    assert _refusal(_model(tmp_path, "<a>" * 100 + "</a>" * 100)) == "xml_too_deep"


def test_xml_beyond_the_byte_budget_is_refused(tmp_path: Path) -> None:
    project = samples.one_object_project(tmp_path / "big.3mf")

    assert _refusal(project, ParseLimits(max_xml_bytes=100)) == "xml_too_large"


@pytest.mark.parametrize("name", ["../../escape", "/absolute", "a\\b", "C:/drive", "a//b"])
def test_unsafe_member_names_are_refused_and_nothing_is_written(name: str, tmp_path: Path) -> None:
    archive = samples.one_object_project(tmp_path / "names.3mf", {name: "x"})
    before = sorted(tmp_path.rglob("*"))

    assert _refusal(archive) == "unsafe_part_name"
    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.parametrize("second", ["Metadata/a.txt", "metadata/A.TXT"])
def test_equal_member_names_are_refused(second: str, tmp_path: Path) -> None:
    archive = samples.with_duplicate_member(tmp_path / "twice.3mf", "Metadata/a.txt", second)

    assert _refusal(archive) == "conflicting_parts"


def test_reference_outside_the_archive_is_refused(tmp_path: Path) -> None:
    resources = (
        '<object id="1"><components>'
        '<component p:path="../../outside.model" objectid="1"/></components></object>'
    )

    assert _refusal(_model(tmp_path, samples.model_xml(resources))) == "external_reference"


def test_expanding_archive_is_stopped_by_counted_bytes(tmp_path: Path) -> None:
    bomb = samples.write_zip(tmp_path / "bomb.3mf", {MODEL: b" " * (40 * 1024 * 1024)})

    assert _refusal(bomb) == "suspicious_compression"
    assert _refusal(bomb, ParseLimits(max_total_bytes=1024 * 1024)) == "too_large_unpacked"


def test_false_size_in_the_header_does_not_get_past_the_reader(tmp_path: Path) -> None:
    project = samples.one_object_project(tmp_path / "lie.3mf")
    with zipfile.ZipFile(project) as archive:
        real_size = archive.getinfo(MODEL).file_size

    data = project.read_bytes().replace(real_size.to_bytes(4, "little"), (10).to_bytes(4, "little"))
    project.write_bytes(data)

    assert _refusal(project) in {"damaged_file", "incomplete_archive"}


def test_too_many_parts_are_refused(tmp_path: Path) -> None:
    archive = samples.write_zip(tmp_path / "many.3mf", {f"p{n}": "" for n in range(20)})

    assert _refusal(archive, ParseLimits(max_entries=10)) == "too_many_parts"


@pytest.mark.parametrize(
    "resources",
    [
        '<object id="1"><components><component objectid="1"/></components></object>',
        '<object id="1"><components><component objectid="2"/></components></object>'
        '<object id="2"><components><component objectid="1"/></components></object>',
    ],
)
def test_component_loops_are_refused(resources: str, tmp_path: Path) -> None:
    document = samples.model_xml(resources, '<item objectid="1"/>')

    assert _refusal(_model(tmp_path, document)) == "component_loop"


def _multiplying_model(leaf: str, fan_out: int, levels: int) -> str:
    resources = f'<object id="1">{leaf}</object>'

    for level in range(2, levels + 1):
        component = f'<component objectid="{level - 1}"/>' * fan_out
        resources += f'<object id="{level}"><components>{component}</components></object>'

    return samples.model_xml(resources, f'<item objectid="{levels}"/>')


@pytest.mark.parametrize("leaf", [samples.tetrahedron(1), ""])
def test_multiplied_components_are_kept_without_a_preview(leaf: str, tmp_path: Path) -> None:
    parsed = _parse(_model(tmp_path, _multiplying_model(leaf, 100, 8)))

    assert parsed.geometry is None and parsed.preview_file is None
    assert [problem.code for problem in parsed.problems] == ["too_complex_to_preview"]


def test_too_many_triangles_keep_the_file_readable(tmp_path: Path) -> None:
    parsed = _parse(
        samples.one_object_project(tmp_path / "dense.3mf"), ParseLimits(max_unique_triangles=2)
    )

    assert parsed.geometry is None
    assert [problem.code for problem in parsed.problems] == ["too_complex_to_preview"]


@pytest.mark.parametrize(
    ("corner", "last_index"), [("NaN", 2), ("inf", 2), ("1e400", 2), ("0", 9), ("0", -1)]
)
def test_damaged_meshes_are_refused(corner: str, last_index: int, tmp_path: Path) -> None:
    mesh = samples.mesh([(corner, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, last_index)])
    document = samples.model_xml(f'<object id="1">{mesh}</object>')

    assert _refusal(_model(tmp_path, document)) == "damaged_mesh"


@pytest.mark.parametrize("corner", ["nan 0 0", "inf 0 0"])
def test_stl_with_impossible_coordinates_is_refused(corner: str, tmp_path: Path) -> None:
    assert _refusal(samples.ascii_stl(tmp_path / "bad.stl", corner)) == "damaged_mesh"


def test_cut_off_protected_and_empty_files_have_their_own_messages(tmp_path: Path) -> None:
    cut = samples.one_object_project(tmp_path / "cut.3mf")
    cut.write_bytes(cut.read_bytes()[:-60])
    protected = samples.with_encrypted_flag(tmp_path / "locked.3mf")
    empty = tmp_path / "empty.3mf"
    empty.touch()

    codes = [_refusal(path) for path in (cut, protected, empty)]

    assert codes == ["incomplete_archive", "password_protected", "empty_file"]


def test_stl_that_claims_billions_of_triangles_is_incomplete(tmp_path: Path) -> None:
    source = tmp_path / "claim.stl"
    source.write_bytes(b"\0" * 80 + (4_000_000_000).to_bytes(4, "little") + b"\0" * 940)

    assert _refusal(source) == "incomplete_stl"


def test_binary_stl_starting_with_solid_and_ascii_stl_both_import(tmp_path: Path) -> None:
    binary = samples.binary_stl(tmp_path / "binary.stl", header=b"solid made by a CAD tool")
    text = samples.ascii_stl(tmp_path / "ascii.stl")

    counts = [_parse(path).geometry for path in (binary, text)]

    assert [geometry.triangle_count for geometry in counts if geometry] == [4, 1]


def test_other_files_are_unsupported(tmp_path: Path) -> None:
    source = tmp_path / "notes.txt"
    source.write_text("synthetic notes")

    assert _refusal(source) == "unsupported_file"


def test_oversized_file_is_refused(tmp_path: Path) -> None:
    source = samples.binary_stl(tmp_path / "large.stl")

    assert _refusal(source, ParseLimits(max_file_bytes=10)) == "file_too_large"


def _child(monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    monkeypatch.setattr(reader, "_child_command", lambda: [sys.executable, "-c", script])


def test_refusal_reaches_the_caller_through_the_child(tmp_path: Path) -> None:
    source = tmp_path / "empty.stl"
    source.touch()

    with pytest.raises(ParseRefused) as refused:
        reader.read_file(source, source.name, tmp_path / "out")

    assert refused.value.code == "empty_file"


_GRANDCHILD = (
    "import pathlib, subprocess, sys, os, time;"
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']);"
    "pathlib.Path({pid_file!r}).write_text(str(child.pid));"
)


def _has_ended(pid: int) -> bool:
    try:
        status = Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError:
        return True

    # A zombie has ended and only waits to be collected.
    return status.rsplit(")", 1)[1].split()[0] == "Z"


@pytest.mark.parametrize(
    ("script", "code"),
    [
        ("import time; time.sleep(30)", "took_too_long"),
        ("import os; os.abort()", "reader_crashed"),
        ("print('not json')", "reader_crashed"),
    ],
)
def test_hanging_or_crashing_reader_is_contained(
    script: str, code: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _child(monkeypatch, script)
    source = samples.binary_stl(tmp_path / "part.stl")

    with pytest.raises(ParseRefused) as refused:
        reader.read_file(source, source.name, tmp_path / "out", ParseLimits(timeout_s=1))

    assert refused.value.code == code


@pytest.mark.parametrize(
    ("ending", "code"),
    [
        ("time.sleep(30)", "took_too_long"),
        ("os.abort()", "reader_crashed"),
        ("sys.exit(0)", "reader_crashed"),
    ],
)
def test_nothing_the_reader_started_survives_it(
    ending: str, code: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid_file = tmp_path / "grandchild.pid"
    _child(monkeypatch, _GRANDCHILD.format(pid_file=str(pid_file)) + ending)
    source = samples.binary_stl(tmp_path / "part.stl")

    with pytest.raises(ParseRefused) as refused:
        reader.read_file(source, source.name, tmp_path / "out", ParseLimits(timeout_s=2))

    assert refused.value.code == code

    grandchild = int(pid_file.read_text())
    deadline = time.monotonic() + 5

    while not _has_ended(grandchild) and time.monotonic() < deadline:
        time.sleep(0.01)

    assert _has_ended(grandchild)


def test_memory_limit_applies_to_the_child(tmp_path: Path) -> None:
    source = samples.binary_stl(tmp_path / "part.stl")

    with pytest.raises(ParseRefused) as refused:
        reader.read_file(
            source, source.name, tmp_path / "out", ParseLimits(memory_bytes=64 * 1024 * 1024)
        )

    assert refused.value.code in {"out_of_memory", "reader_crashed"}


@pytest.mark.parametrize("extra_bytes", [0, 1, 4096])
def test_child_answer_is_bounded_even_when_its_prefix_is_valid_json(
    monkeypatch: pytest.MonkeyPatch, extra_bytes: int
) -> None:
    limit = 128
    monkeypatch.setattr(reader, "_MAX_ANSWER_BYTES", limit)
    response = b'{"result": true}'.ljust(limit + extra_bytes)
    _child(monkeypatch, f"import sys; sys.stdout.buffer.write({response!r})")

    if extra_bytes:
        with pytest.raises(ParseRefused) as refused:
            reader._run_child({}, 5, lambda: None)

        assert refused.value.code == "reader_answer_too_large"
    else:
        assert reader._run_child({}, 5, lambda: None) is True


def test_oversized_answer_stops_a_child_that_has_not_finished(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reader, "_MAX_ANSWER_BYTES", 128)
    _child(
        monkeypatch,
        "import sys, time; sys.stdout.buffer.write(b' ' * 4096); "
        "sys.stdout.buffer.flush(); time.sleep(20)",
    )

    with pytest.raises(ParseRefused) as refused:
        reader._run_child({}, 2, lambda: None)

    assert refused.value.code == "reader_answer_too_large"
