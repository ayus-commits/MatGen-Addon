"""Derive missing PBR maps from a base color image. Pure numpy, no Blender.

Conventions (these match what Blender hands us through ``image.pixels``):
  * colour maps are float32 arrays shaped (H, W, 3) with values in 0..1
  * single-channel maps (height, roughness) are shaped (H, W)
  * row 0 is the BOTTOM row of the image, so "up" is increasing row index
  * normal maps use the OpenGL convention (+Y up), which is what Blender expects

These are heuristics based on brightness, not physically measured data. They
give a plausible starting point; PBR-native providers replace them later.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np

_LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)

_METAL_RE = re.compile(
    r"\b(metal|metallic|steel|iron|gold|golden|silver|copper|brass|bronze|"
    r"aluminium|aluminum|chrome|titanium|tin|zinc|nickel)\b",
    re.IGNORECASE,
)


def luminance(rgb: np.ndarray) -> np.ndarray:
    return (rgb[..., :3] @ _LUMA).astype(np.float32)


def to_gray(arr: np.ndarray) -> np.ndarray:
    """Accept (H, W) or (H, W, C) and return (H, W) float32."""
    arr = np.asarray(arr, dtype=np.float32)
    return arr if arr.ndim == 2 else luminance(arr)


def box_blur_wrap(a: np.ndarray, radius: int) -> np.ndarray:
    """Box blur that wraps around the edges, so tileable textures stay tileable."""
    if radius <= 0:
        return a
    out = a
    for axis in (0, 1):
        acc = np.zeros_like(out)
        for k in range(-radius, radius + 1):
            acc += np.roll(out, k, axis=axis)
        out = acc / (2 * radius + 1)
    return out


def normalize01(a: np.ndarray, low: float = 1.0, high: float = 99.0) -> np.ndarray:
    """Stretch values to 0..1 using percentiles so a few outliers don't flatten the map."""
    lo, hi = np.percentile(a, [low, high])
    if hi - lo < 1e-6:
        return np.full_like(a, 0.5, dtype=np.float32)
    return np.clip((a - lo) / (hi - lo), 0.0, 1.0).astype(np.float32)


def derive_height(basecolor: np.ndarray, blur_radius: int = 1) -> np.ndarray:
    """Height from brightness, lightly blurred to suppress pixel noise."""
    gray = box_blur_wrap(luminance(basecolor), blur_radius)
    return normalize01(gray)


def derive_roughness(
    basecolor: np.ndarray, mean: float = 0.6, contrast: float = 0.5
) -> np.ndarray:
    """Roughness centred on ``mean``; brighter areas come out a little smoother."""
    gray = normalize01(luminance(basecolor))
    rough = mean + (0.5 - gray) * contrast
    return np.clip(rough, 0.05, 1.0).astype(np.float32)


def derive_normal(height: np.ndarray, strength: float = 2.0) -> np.ndarray:
    """Tangent-space (OpenGL) normal map from a height map using central differences."""
    h = to_gray(height)
    dx = (np.roll(h, -1, axis=1) - np.roll(h, 1, axis=1)) * 0.5
    dy = (np.roll(h, -1, axis=0) - np.roll(h, 1, axis=0)) * 0.5
    scale = strength * h.shape[1] / 100.0  # keep the look similar across resolutions
    nx, ny, nz = -dx * scale, -dy * scale, np.ones_like(h)
    length = np.sqrt(nx * nx + ny * ny + nz * nz)
    normal = np.stack([nx / length, ny / length, nz / length], axis=-1)
    return (normal * 0.5 + 0.5).astype(np.float32)


def guess_metallic(prompt: str) -> float:
    """1.0 if the prompt names a metal, otherwise 0.0. A crude but useful default."""
    return 1.0 if _METAL_RE.search(prompt) else 0.0


@dataclass
class Completion:
    """What we had to add on top of the provider's maps."""

    derived: dict[str, np.ndarray] = field(default_factory=dict)
    metallic_value: float = 0.0  # used only when there is no metallic image


def complete_maps(provided: dict[str, np.ndarray], prompt: str) -> Completion:
    """Fill in whatever the provider did not return.

    ``provided`` maps names ("basecolor", "height", ...) to arrays for the maps
    the provider did return. Only ``basecolor`` is required.
    """
    if "basecolor" not in provided:
        raise ValueError("A basecolor map is required to derive the others.")
    base = provided["basecolor"]
    out = Completion()

    if "height" in provided:
        height = to_gray(provided["height"])
    else:
        height = derive_height(base)
        out.derived["height"] = height
    if "roughness" not in provided:
        out.derived["roughness"] = derive_roughness(base)
    if "normal" not in provided:
        out.derived["normal"] = derive_normal(height)
    if "metallic" not in provided:
        out.metallic_value = guess_metallic(prompt)
    return out
