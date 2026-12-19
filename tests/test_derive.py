import numpy as np
import pytest

from matgen_addon.generation import derive


def _noise(size=64, seed=1):
    return np.random.default_rng(seed).random((size, size, 3), dtype=np.float32)


def test_height_and_roughness_ranges_and_shapes():
    base = _noise()
    height = derive.derive_height(base)
    rough = derive.derive_roughness(base)
    assert height.shape == (64, 64) and rough.shape == (64, 64)
    assert 0.0 <= height.min() and height.max() <= 1.0
    assert 0.05 <= rough.min() and rough.max() <= 1.0


def test_roughness_is_centred_on_mean():
    rough = derive.derive_roughness(_noise(128), mean=0.6, contrast=0.4)
    assert abs(float(rough.mean()) - 0.6) < 0.08


def test_flat_height_gives_straight_up_normal():
    normal = derive.derive_normal(np.full((32, 32), 0.5, dtype=np.float32))
    assert np.allclose(normal, [0.5, 0.5, 1.0], atol=1e-6)


def test_normal_is_unit_length_and_points_up():
    normal = derive.derive_normal(derive.derive_height(_noise()))
    vec = normal * 2.0 - 1.0
    assert np.allclose(np.linalg.norm(vec, axis=-1), 1.0, atol=1e-4)
    assert (vec[..., 2] > 0).all()


def test_normal_tilts_away_from_rising_height():
    # Height rising along +X (columns): surface faces toward -X, so red < 0.5.
    h = np.tile(np.linspace(0, 1, 64, dtype=np.float32), (64, 1))
    inner = derive.derive_normal(h)[:, 8:-8, :]  # skip the wrap-around seam
    assert inner[..., 0].mean() < 0.5
    assert abs(inner[..., 1].mean() - 0.5) < 1e-3

    # Height rising along +Y (rows, "up" in Blender's convention): green < 0.5.
    h = np.tile(np.linspace(0, 1, 64, dtype=np.float32)[:, None], (1, 64))
    inner = derive.derive_normal(h)[8:-8, :, :]
    assert inner[..., 1].mean() < 0.5
    assert abs(inner[..., 0].mean() - 0.5) < 1e-3


def test_blur_wraps_so_tiling_is_preserved():
    a = np.zeros((16, 16), dtype=np.float32)
    a[0, 0] = 9.0
    blurred = derive.box_blur_wrap(a, 1)
    assert blurred[15, 15] > 0  # energy crossed the edges
    assert blurred.sum() == pytest.approx(9.0, rel=1e-5)


def test_guess_metallic():
    assert derive.guess_metallic("brushed steel plate") == 1.0
    assert derive.guess_metallic("Weathered OAK planks") == 0.0
    assert derive.guess_metallic("tiny pebbles") == 0.0  # 'tin' must not match 'tiny'


def test_complete_maps_fills_only_what_is_missing():
    base = _noise()
    done = derive.complete_maps({"basecolor": base}, "oak wood")
    assert set(done.derived) == {"height", "roughness", "normal"}
    assert done.metallic_value == 0.0

    done = derive.complete_maps(
        {"basecolor": base, "roughness": np.zeros((64, 64), np.float32)}, "copper pipe"
    )
    assert set(done.derived) == {"height", "normal"}
    assert done.metallic_value == 1.0


def test_complete_maps_uses_provided_height_for_normal():
    base = _noise()
    ramp = np.tile(np.linspace(0, 1, 64, dtype=np.float32), (64, 1))
    done = derive.complete_maps({"basecolor": base, "height": ramp}, "stone")
    assert "height" not in done.derived
    assert done.derived["normal"][:, 8:-8, 0].mean() < 0.5


def test_complete_maps_requires_basecolor():
    with pytest.raises(ValueError):
        derive.complete_maps({"height": np.zeros((4, 4), np.float32)}, "x")
