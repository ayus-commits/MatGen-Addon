import struct
import zlib

import numpy as np
import pytest

from matgen_addon.generation import imaging, prompt


def _decode_png(data: bytes) -> np.ndarray:
    """Minimal decoder for the 8-bit RGB, filter-0 PNGs that encode_png writes."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, width, height = 8, b"", 0, 0
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        tag = data[pos + 4 : pos + 8]
        payload = data[pos + 8 : pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length : pos + 12 + length])
        assert crc == zlib.crc32(tag + payload) & 0xFFFFFFFF
        if tag == b"IHDR":
            width, height = struct.unpack(">II", payload[:8])
        elif tag == b"IDAT":
            idat += payload
        pos += 12 + length
    raw = np.frombuffer(zlib.decompress(idat), dtype=np.uint8).reshape(height, 1 + width * 3)
    assert (raw[:, 0] == 0).all()
    return raw[:, 1:].reshape(height, width, 3)


def test_png_roundtrip():
    rng = np.random.default_rng(0)
    img = rng.integers(0, 256, size=(7, 5, 3), dtype=np.uint8)
    assert np.array_equal(_decode_png(imaging.encode_png(img)), img)


def test_png_flip_vertical_and_float_input():
    img = np.zeros((4, 3, 3), dtype=np.float32)
    img[0] = 1.0  # first row is white
    top_first = _decode_png(imaging.encode_png(img))
    flipped = _decode_png(imaging.encode_png(img, flip_vertical=True))
    assert top_first[0].min() == 255 and top_first[-1].max() == 0
    assert flipped[-1].min() == 255 and flipped[0].max() == 0


def test_png_grayscale_input_becomes_rgb():
    out = _decode_png(imaging.encode_png(np.full((2, 2), 0.5, dtype=np.float32)))
    assert out.shape == (2, 2, 3) and (out == 128).all()


def test_detect_format():
    assert imaging.detect_format(imaging.encode_png(np.zeros((1, 1, 3)))) == "png"
    assert imaging.detect_format(b"\xff\xd8\xff\xe0rest") == "jpg"
    assert imaging.detect_format(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "webp"
    assert imaging.detect_format(b"not an image") is None


def test_build_prompt_wraps_and_cleans():
    out = prompt.build_prompt("  weathered   oak\nplanks ")
    assert out.startswith("weathered oak planks, ")
    assert "seamless" in out and "no shadows" in out


def test_build_prompt_rejects_empty():
    with pytest.raises(ValueError):
        prompt.build_prompt("   \n ")


def test_slugify():
    assert prompt.slugify("Weathered Oak Planks!!") == "Weathered_Oak_Planks"
    assert prompt.slugify("???") == "material"
    assert len(prompt.slugify("a" * 100)) <= 32
