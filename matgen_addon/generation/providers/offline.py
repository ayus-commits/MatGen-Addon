"""Offline test provider: a procedural tileable pattern, no network or key needed.

Useful for checking the whole pipeline (images, derived maps, node tree)
without spending credits, and as a fallback demo for new users.
"""

from __future__ import annotations

import colorsys
import zlib

import numpy as np

from ..imaging import encode_png
from ..progress import Progress, report
from .base import Provider, ProviderConfig


def _tileable_noise(size: int, rng: np.random.Generator, octaves: int = 5) -> np.ndarray:
    """Sum of sine waves with integer frequencies, so the result tiles perfectly."""
    coords = np.arange(size, dtype=np.float32) / size
    y, x = np.meshgrid(coords, coords, indexing="ij")
    field = np.zeros((size, size), dtype=np.float32)
    for octave in range(octaves):
        amplitude = 0.55**octave
        max_freq = 2 ** (octave + 1)
        for _ in range(6):
            fx, fy = rng.integers(-max_freq, max_freq + 1, size=2)
            phase = rng.uniform(0, 2 * np.pi)
            field += amplitude * np.sin(2 * np.pi * (fx * x + fy * y) + phase)
    field -= field.min()
    return field / max(float(field.max()), 1e-6)


class OfflineTestProvider(Provider):
    id = "offline"
    label = "Offline test pattern"
    description = "Procedural tileable pattern. No network, no key. For testing the pipeline."
    requires_key = False
    tileable = True  # built from whole sine waves, so it repeats perfectly

    def generate(
        self, prompt: str, size: int, config: ProviderConfig, progress: Progress | None = None
    ) -> dict[str, bytes]:
        report(progress, "Drawing test pattern")
        seed = zlib.crc32(prompt.encode("utf-8"))
        rng = np.random.default_rng(seed)
        noise = _tileable_noise(size, rng)

        hue = (seed % 360) / 360.0
        dark = np.array(colorsys.hsv_to_rgb(hue, 0.55, 0.25), dtype=np.float32)
        light = np.array(colorsys.hsv_to_rgb((hue + 0.04) % 1.0, 0.35, 0.85), dtype=np.float32)
        rgb = dark + (light - dark) * noise[:, :, None]
        return {"basecolor": encode_png(rgb)}
