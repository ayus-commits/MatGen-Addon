import numpy as np

from matgen_addon.generation.seamless import make_seamless


def _not_tileable(size=128, seed=3):
    """A gradient plus noise: left edge dark, right edge bright, so repeating it shows a hard seam."""
    rng = np.random.default_rng(seed)
    ramp = np.linspace(0, 1, size, dtype=np.float32)
    img = ramp[None, :, None] * 0.6 + ramp[:, None, None] * 0.3 + rng.random((size, size, 3), dtype=np.float32) * 0.1
    return img


def _seam_jumps(img):
    """Step across each wrap-around seam vs. a typical step between neighbouring pixels."""
    x_seam = np.abs(img[:, 0] - img[:, -1]).mean()
    y_seam = np.abs(img[0] - img[-1]).mean()
    typical = (np.abs(np.diff(img, axis=1)).mean() + np.abs(np.diff(img, axis=0)).mean()) / 2
    return x_seam, y_seam, typical


def test_seams_disappear():
    img = _not_tileable()
    x0, y0, typical0 = _seam_jumps(img)
    assert x0 > typical0 * 5 and y0 > typical0 * 3  # the input really has seams

    out = make_seamless(img)
    x1, y1, typical1 = _seam_jumps(out)
    assert x1 < typical1 * 2 and y1 < typical1 * 2


def test_middle_is_left_untouched_and_shape_kept():
    img = _not_tileable()
    out = make_seamless(img, band=0.25)
    assert out.shape == img.shape and out.dtype == np.float32
    assert np.allclose(out[40:88, 40:88], img[40:88, 40:88])  # outside the 25% edge bands
    assert 0.0 <= out.min() and out.max() <= img.max() + 1e-6  # blends, never overshoots


def test_grayscale_and_non_square():
    img = _not_tileable(96)[:64, :, 0]  # (64, 96)
    out = make_seamless(img)
    assert out.shape == (64, 96)
    assert np.abs(out[:, 0] - out[:, -1]).mean() < np.abs(img[:, 0] - img[:, -1]).mean() / 4


def test_already_tileable_image_stays_close():
    coords = np.arange(64, dtype=np.float32) / 64
    tile = (np.sin(2 * np.pi * coords)[None, :] * np.cos(4 * np.pi * coords)[:, None]) * 0.5 + 0.5
    out = make_seamless(tile)
    assert np.abs(out - tile).mean() < 0.25  # blending two parts of a periodic pattern keeps its range
    assert np.abs(out[:, 0] - out[:, -1]).mean() < 0.05
