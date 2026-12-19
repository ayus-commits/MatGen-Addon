"""Tiny image helpers that need nothing but numpy and the standard library.

Blender does not ship Pillow, so we sniff formats by their magic bytes and
write PNG files ourselves. Decoding is left to Blender (see
``materials/images.py``).
"""

from __future__ import annotations

import struct
import zlib

import numpy as np

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def detect_format(data: bytes) -> str | None:
    """Return 'png', 'jpg' or 'webp' for encoded image bytes, else None."""
    if data[:8] == _PNG_SIGNATURE:
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def _chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def encode_png(pixels: np.ndarray, flip_vertical: bool = False) -> bytes:
    """Encode an array as an 8-bit RGB PNG.

    ``pixels`` is HxW (grayscale) or HxWx3/4. Floats are treated as 0..1.
    Blender stores images bottom-row-first, PNG stores them top-row-first, so
    pass ``flip_vertical=True`` for arrays that follow Blender's convention.
    """
    arr = np.asarray(pixels)
    if arr.dtype != np.uint8:
        arr = (np.clip(arr, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
    if arr.ndim == 2:
        arr = np.repeat(arr[:, :, None], 3, axis=2)
    elif arr.shape[2] == 4:
        arr = arr[:, :, :3]
    if flip_vertical:
        arr = arr[::-1]

    height, width, _ = arr.shape
    rows = arr.reshape(height, width * 3)
    raw = np.concatenate([np.zeros((height, 1), np.uint8), rows], axis=1).tobytes()

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        _PNG_SIGNATURE
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(raw, 6))
        + _chunk(b"IEND", b"")
    )
