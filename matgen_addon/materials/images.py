"""Moving images between bytes, files, numpy arrays and Blender image datablocks."""

from __future__ import annotations

import tempfile
from pathlib import Path

import bpy
import numpy as np

from ..generation.imaging import detect_format, encode_png


def resolve_output_dir(pref_dir: str = "") -> Path:
    """Where to save textures.

    Preference folder if set, else ``matgen_textures`` next to the saved .blend,
    else a temp folder. The folder is created if needed.
    """
    if pref_dir:
        path = Path(bpy.path.abspath(pref_dir))
    elif bpy.data.filepath:
        path = Path(bpy.data.filepath).resolve().parent / "matgen_textures"
    else:
        path = Path(tempfile.gettempdir()) / "matgen_textures"
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_bytes(data: bytes, out_dir: Path, stem: str) -> Path:
    """Write encoded image bytes to ``out_dir/stem.<ext>``, picking the extension by content."""
    ext = detect_format(data)
    if ext is None:
        raise ValueError("Data is not a PNG, JPEG or WebP image.")
    path = out_dir / f"{stem}.{ext}"
    path.write_bytes(data)
    return path


def save_array(array: np.ndarray, out_dir: Path, stem: str) -> Path:
    """Save an array that follows Blender's convention (row 0 = bottom) as a PNG."""
    return save_bytes(encode_png(array, flip_vertical=True), out_dir, stem)


def load_image(path: Path, pack: bool = False) -> bpy.types.Image:
    """Load an image file into Blender. Colorspace is set later by the node builder."""
    image = bpy.data.images.load(str(path), check_existing=False)
    if pack:
        image.pack()
    return image


def read_array(path: Path) -> np.ndarray:
    """Read an image file into an array (row 0 = bottom) without leaving it in the .blend."""
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        return image_to_array(image)
    finally:
        bpy.data.images.remove(image)


def image_to_array(image: bpy.types.Image) -> np.ndarray:
    """Blender image -> float32 array (H, W, 3), values 0..1, row 0 = bottom."""
    width, height = image.size
    buffer = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(buffer)
    return buffer.reshape(height, width, 4)[:, :, :3].copy()
