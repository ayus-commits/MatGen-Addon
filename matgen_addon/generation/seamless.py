"""Make an image tile without visible seams. Pure numpy, no Blender.

AI image models rarely produce textures that repeat cleanly: the left edge
doesn't match the right one, so a repeated texture shows hard lines. We fix
that one axis at a time:

  1. Take a copy rolled by half the width. Its left and right edges come from
     the middle of the original, so they join up perfectly when repeated.
     Its only seam sits in the middle.
  2. Near the left and right edges use the rolled copy; in the middle keep the
     original (which has no seam there). A smooth ramp joins the two.
  3. Repeat for the vertical axis on that result.

The middle of the image stays untouched. Only a band along the edges is a
blend of two parts of the image, which can look slightly doubled on very
distinctive features. That is why the panel lets you switch it off.
"""

from __future__ import annotations

import numpy as np

DEFAULT_BAND = 0.25  # fraction of the image, on each side, that gets blended


def _edge_weight(length: int, band: float) -> np.ndarray:
    """0 at both edges, rising smoothly to 1 once ``band`` of the length is reached."""
    pos = (np.arange(length, dtype=np.float32) + 0.5) / length
    dist = np.minimum(pos, 1.0 - pos)  # distance to the nearest edge, 0..0.5
    t = np.clip(dist / max(band, 1e-6), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)  # smoothstep


def _seamless_axis(img: np.ndarray, axis: int, band: float) -> np.ndarray:
    n = img.shape[axis]
    rolled = np.roll(img, n // 2, axis=axis)
    shape = [1] * img.ndim
    shape[axis] = n
    w = _edge_weight(n, band).reshape(shape)
    return img * w + rolled * (1.0 - w)


def make_seamless(img: np.ndarray, band: float = DEFAULT_BAND) -> np.ndarray:
    """Return a tileable copy of ``img`` (H, W) or (H, W, C), float32."""
    out = np.asarray(img, dtype=np.float32)
    band = float(np.clip(band, 0.01, 0.5))
    out = _seamless_axis(out, 1, band)  # left/right
    out = _seamless_axis(out, 0, band)  # top/bottom
    return out.astype(np.float32)
