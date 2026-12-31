"""Recognise an HEVC photo container without loading a decoder."""

HEIC_MEDIA_TYPE = "image/heic"
HEIC_HEADER_BYTES = 64
_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm", b"hevs"}


def is_heic(header: bytes) -> bool:
    if len(header) < 16 or header[4:8] != b"ftyp":
        return False

    end = min(len(header), int.from_bytes(header[:4], "big"))

    if end < 16:
        return False

    return header[8:12] in _BRANDS or any(
        header[start : start + 4] in _BRANDS for start in range(16, end - 3, 4)
    )
