"""Regression tests for v0.7.4 temporal matte stability."""
import unittest
import numpy as np
from studio_matte import refine_rgba


class TemporalQualityTests(unittest.TestCase):
    def test_strong_alpha_changes_do_not_ghost(self):
        rgb = np.zeros((2, 3, 3), dtype=np.uint8)
        rgba = np.zeros((2, 3, 4), dtype=np.uint8)
        rgba[:, :, 3] = [0, 255, 100]
        previous = np.tile(np.array([255, 0, 120], dtype=np.uint8), (2, 1))
        result = refine_rgba(rgba, rgb, previous, rgb, temporal=2)
        np.testing.assert_array_equal(result[:, :, 3], [[0, 255, 104]] * 2)
        np.testing.assert_array_equal(rgba[:, :, 3], [[0, 255, 100]] * 2)

    def test_level_one_preserves_legacy_blend(self):
        rng = np.random.default_rng(74)
        rgb = rng.integers(0, 256, (12, 15, 3), dtype=np.uint8)
        previous_rgb = rng.integers(0, 256, rgb.shape, dtype=np.uint8)
        previous_rgb[:6] = rgb[:6]
        rgba = rng.integers(0, 256, (12, 15, 4), dtype=np.uint8)
        previous = rng.integers(0, 256, (12, 15), dtype=np.uint8)
        expected = rgba.copy()
        still = np.abs(rgb.astype(np.int16) - previous_rgb.astype(np.int16)).mean(axis=2) < 14
        expected[:, :, 3][still] = (0.88 * rgba[:, :, 3][still] + 0.12 * previous[still]).astype(np.uint8)
        np.testing.assert_array_equal(refine_rgba(rgba, rgb, previous, previous_rgb, temporal=1), expected)

    def test_scene_cut_preserves_current_mask(self):
        rgb = np.full((3, 3, 3), 255, dtype=np.uint8)
        rgba = np.full((3, 3, 4), 100, dtype=np.uint8)
        previous = np.full((3, 3), 120, dtype=np.uint8)
        np.testing.assert_array_equal(refine_rgba(rgba, rgb, previous, np.zeros_like(rgb), temporal=2), rgba)
