"""Draws the 640 sample pictures of the trial, prepares the example, and lists what the app knows.

Run once and commit the result: another version of Pillow gives other bytes. The list of known
pictures only grows, so pictures of an earlier version stay recognised.

    python scripts/make_sample_trial.py

The scores of the example are made up. They were chosen to show how a trial works
(docs/design/D7.md, criterion 9) and say nothing about any model.
"""

import importlib.util
import io
import json
import math
from collections import Counter
from hashlib import sha256
from pathlib import Path
from typing import Any
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from PIL import Image, ImageDraw

from filamentry.ai.contracts import DetectionKind
from filamentry.ai.pictures import file_hash, pixel_hash

AI = Path(__file__).resolve().parents[1] / "src/filamentry/ai"
RECORDING = Path(__file__).resolve().parents[3] / "docs/handover/mock/adapter.py"

STRANDS, CORNER, MOVED = DetectionKind
FINE = "nothing_wrong"

PRINTS = 16
PICTURES_PER_PRINT = 40

# What each letter scores. "?" was answered too late.
SCORES = {"L": (0.86, 0.97), "M": (0.71, 0.83), "H": (0.52, 0.68), "-": (0.03, 0.30)}
OTHER = (0.01, 0.25)

# The failure at the end of a print: its kind, a letter per picture, why it is missed.
FAILURES: dict[int, tuple[DetectionKind, str, str | None]] = {
    0: (STRANDS, "?LLLLLL", None),
    1: (MOVED, "?HLLLLL", None),
    3: (CORNER, "--------", "corner_rose_slowly"),
    4: (STRANDS, "??MMLLLL", None),
    5: (CORNER, "??HMMMMM", None),
    7: (STRANDS, "?H?LLLLL", None),
    8: (CORNER, "HHHHH", "corner_out_of_view"),
    9: (MOVED, "??MLLLLL", None),
    11: (STRANDS, "?MMLLLL", None),
    12: (MOVED, "HMHH", "behind_print_head"),
    13: (MOVED, "?MMMMMMM", None),
    15: (STRANDS, "??MMMMMM", None),
}

# Two pictures of a good print in which light looks like a problem: where, which, how much.
WINDOW_LIGHT = {
    2: (14, CORNER, "M"),
    4: (12, CORNER, "H"),
    6: (20, STRANDS, "H"),
    7: (12, CORNER, "H"),
    10: (16, CORNER, "M"),
    11: (10, STRANDS, "H"),
    12: (18, CORNER, "H"),
    14: (15, MOVED, "H"),
    15: (9, CORNER, "H"),
}

# Good pictures that were answered too late.
TOO_LATE = {2: range(30, 36), 10: range(25, 29), 14: range(30, 34)}

SCALE = 2
SIZE = (320, 180)
COLOURS = ((74, 122, 196), (208, 96, 72), (92, 158, 104), (222, 178, 74), (150, 110, 180))


def chance(*keys: object) -> float:
    """From 0 up to 1, always the same for the same keys."""
    digest = sha256(repr(keys).encode()).digest()

    return int.from_bytes(digest[:6]) / 2**48


def between(limits: tuple[float, float], *keys: object) -> float:
    low, high = limits

    return low + (high - low) * chance(*keys)


# ── What each picture shows ─────────────────────────────────────────────────────────────────────
def scene(print_number: int, place: int) -> dict[str, Any]:
    kind, letters, why = FAILURES.get(print_number, (None, "", None))
    since = place - (PICTURES_PER_PRINT - len(letters))
    shown: dict[str, Any] = {"label": FINE, "explanation": None, "since": None, "light": False}

    if kind is not None and since >= 0:
        shown |= {"label": kind, "explanation": why, "since": since}
        shown["scores"] = scores_for(kind, letters[since], print_number, place)

        return shown

    first, looks_like, letter = WINDOW_LIGHT.get(print_number, (-9, None, "-"))

    if place in (first, first + 1):
        shown |= {"explanation": "window_light", "light": True}
        shown["scores"] = scores_for(looks_like, letter, print_number, place)
    elif place in TOO_LATE.get(print_number, ()):
        shown["scores"] = None
    else:
        shown["scores"] = scores_for(None, "-", print_number, place)

    return shown


def scores_for(
    seen: DetectionKind | None, letter: str, print_number: int, place: int
) -> list[float] | None:
    if letter == "?":
        return None

    return [
        round(between(SCORES[letter] if kind is seen else OTHER, kind, print_number, place), 2)
        for kind in DetectionKind
    ]


# ── Drawing ─────────────────────────────────────────────────────────────────────────────────────
type Point = tuple[float, float]


def draw(print_number: int, place: int, shown: dict[str, Any]) -> bytes:
    image = Image.new("RGB", (SIZE[0] * SCALE, SIZE[1] * SCALE), (34, 37, 42))
    pen = ImageDraw.Draw(image, "RGBA")
    draw_bed(pen)

    colour = COLOURS[print_number % len(COLOURS)]
    width = 110 + 90 * chance("width", print_number)
    left = 200 + 90 * chance("left", print_number)
    height = 14 + place * (1.6 + 1.8 * chance("height", print_number))

    if shown["explanation"] == "corner_out_of_view":
        left = -34

    label, since = shown["label"], shown["since"]
    lift = 0.0
    shift = (0.0, 0.0)
    turn = 0.0

    if label == CORNER:
        lift = 5 + since * (2 if shown["explanation"] == "corner_rose_slowly" else 5)

    if label == MOVED:
        shift = (70 + 5 * since, 14)
        turn = 0.16 + 0.02 * since

    nozzle_x = left + width * chance("nozzle", print_number, place)
    top = 285 - height
    draw_part(pen, left + shift[0], 285 + shift[1], width, height, colour, lift=lift, turn=turn)

    if label == STRANDS:
        draw_strands(pen, print_number, place, since, (nozzle_x, top), colour)

    if shown["explanation"] == "behind_print_head":
        draw_head(pen, left + shift[0] + width / 2, top + 62, size=2.1)
    else:
        draw_head(pen, nozzle_x, top)

    if shown["light"]:
        draw_light(pen, left, place)

    small = image.resize(SIZE, Image.Resampling.LANCZOS)
    stored = io.BytesIO()
    small.quantize(64, dither=Image.Dither.NONE).save(stored, "PNG", optimize=True)

    return stored.getvalue()


def draw_bed(pen: ImageDraw.ImageDraw) -> None:
    pen.rectangle((0, 0, 640, 70), fill=(48, 52, 58))
    pen.polygon([(40, 330), (600, 330), (500, 215), (140, 215)], fill=(70, 74, 80))

    for step in range(1, 8):
        share = step / 8
        pen.line([(40 + 560 * share, 330), (140 + 360 * share, 215)], fill=(84, 88, 95), width=2)

    for y, left, right in ((300, 66, 574), (268, 94, 546), (240, 118, 522)):
        pen.line([(left, y), (right, y)], fill=(84, 88, 95), width=2)


def draw_part(
    pen: ImageDraw.ImageDraw,
    left: float,
    bottom: float,
    width: float,
    height: float,
    colour: tuple[int, int, int],
    *,
    lift: float,
    turn: float,
) -> None:
    def placed(x: float, y: float) -> Point:
        # The left corner rises, and the lift fades out towards the right.
        up = lift * max(0.0, 1 - x / width) ** 2
        cos, sin = math.cos(turn), math.sin(turn)

        return left + x * cos + y * sin, bottom - up + x * sin - y * cos

    steps = [width * step / 12 for step in range(13)]
    front = [placed(x, 0) for x in steps] + [placed(x, height) for x in reversed(steps)]
    back = [placed(0, height), placed(26, height + 16), placed(width + 26, height + 16)]
    side = [placed(width, 0), placed(width + 26, 16), placed(width + 26, height + 16)]
    pen.polygon(
        [(left - 6, bottom + 4), (left + width + 30, bottom + 4), side[1]], fill=(20, 22, 26)
    )
    pen.polygon(front, fill=colour)
    pen.polygon([*back, placed(width, height)], fill=shade(colour, 1.2))
    pen.polygon([*side, placed(width, height)], fill=shade(colour, 0.7))

    for layer in range(1, int(height // 8)):
        pen.line([placed(x, layer * 8) for x in steps], fill=shade(colour, 0.86), width=1)


def shade(colour: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    red, green, blue = (min(255, round(part * factor)) for part in colour)

    return red, green, blue


def draw_strands(
    pen: ImageDraw.ImageDraw,
    print_number: int,
    place: int,
    since: int,
    nozzle: Point,
    colour: tuple[int, int, int],
) -> None:
    for strand in range(5 + 3 * since):
        x, y = nozzle
        points = [nozzle]

        for bend in range(9):
            keys = (print_number, strand, bend)
            x += 34 * (chance("x", *keys) - 0.5) + 3 * (chance("sway", place, *keys) - 0.5)
            y += 20 * (chance("y", *keys) - 0.32)
            points.append((x, min(y, 318)))

        pen.line(points, fill=shade(colour, 1.35), width=3, joint="curve")


def draw_head(pen: ImageDraw.ImageDraw, x: float, top: float, *, size: float = 1.0) -> None:
    pen.rectangle((0, top - 62 * size, 640, top - 54 * size), fill=(110, 114, 120))
    pen.rectangle(
        (x - 30 * size, top - 78 * size, x + 30 * size, top - 16 * size), fill=(150, 154, 160)
    )
    pen.rectangle(
        (x - 20 * size, top - 68 * size, x + 20 * size, top - 40 * size), fill=(60, 64, 70)
    )
    pen.polygon(
        [(x - 10 * size, top - 16 * size), (x + 10 * size, top - 16 * size), (x, top)],
        fill=(204, 172, 92),
    )


def draw_light(pen: ImageDraw.ImageDraw, left: float, place: int) -> None:
    x = left - 26 + 3 * (place % 2)
    pen.polygon([(x, 326), (x + 34, 326), (x + 118, 150), (x + 84, 150)], fill=(255, 250, 226, 150))


# ── Storing ─────────────────────────────────────────────────────────────────────────────────────
def recorded_pictures() -> list[bytes]:
    """Every camera picture of the recorded demo."""
    spec = importlib.util.spec_from_file_location("handover_adapter", RECORDING)
    assert spec is not None and spec.loader is not None  # noqa: S101 - the file is in this repo
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    answers = [adapter.frame(step) for step in range(len(adapter.ROWS))]

    return [data for status, data, _ in answers if status == 200]


def write_known(files: list[str], pixels: list[str]) -> None:
    path = AI / "known_pictures.json"
    known = json.loads(path.read_text()) if path.exists() else {"files": [], "pixels": []}
    known["files"] = sorted({*known["files"], *files})
    known["pixels"] = sorted({*known["pixels"], *pixels})
    path.write_text(json.dumps(known, indent=1) + "\n")


def as_lines(rows: list[str]) -> str:
    return ",\n".join(rows)


def main() -> None:
    folder = AI / "sample_trial"
    folder.mkdir(exist_ok=True)
    rows: list[dict[str, Any]] = []
    scores: dict[str, list[float] | None] = {}

    with ZipFile(folder / "pictures.zip", "w", ZIP_STORED) as archive:
        for number in range(PRINTS * PICTURES_PER_PRINT):
            print_number, place = divmod(number, PICTURES_PER_PRINT)
            shown = scene(print_number, place)
            data = draw(print_number, place, shown)
            name = f"sample-{number + 1:03}.png"
            archive.writestr(ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data)
            scores[name] = shown["scores"]
            rows.append(
                {
                    "name": name,
                    "label": shown["label"],
                    "explanation": shown["explanation"],
                    "size_bytes": len(data),
                    "sha256": file_hash(data),
                    "pixel_sha256": pixel_hash(data),
                }
            )

    files = [row["sha256"] for row in rows]
    pixels = [row["pixel_sha256"] for row in rows]

    # A trial holds the same picture only once.
    if len(set(files)) != len(rows) or len(set(pixels)) != len(rows):
        raise SystemExit("Two sample pictures are the same.")

    pictures = as_lines([json.dumps(row) for row in rows])
    prepared = as_lines([f"{json.dumps(name)}: {json.dumps(one)}" for name, one in scores.items()])
    (folder / "pictures.json").write_text(f"[\n{pictures}\n]\n")
    (folder / "example_scores.json").write_text(f"{{\n{prepared}\n}}\n")
    write_known([*files, *(file_hash(data) for data in recorded_pictures())], pixels)

    size = (folder / "pictures.zip").stat().st_size
    labels = Counter(str(row["label"]) for row in rows)
    print(f"{len(rows)} pictures, {size / 1_000_000:.1f} MB: {dict(labels)}")


if __name__ == "__main__":
    main()
