"""Regresiones de refinamiento de máscaras MMD y cableado de IA, sin GPU."""
from __future__ import annotations

import sys
import types
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import app
import studio_matte as matte


def sample(width=9, height=9):
    rgb = np.full((height, width, 3), (20, 60, 100), dtype=np.uint8)
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[2:7, 2:7, :3] = (20, 100, 70)
    rgba[2:7, 2:7, 3] = 255
    rgba[1, 4, :3] = (250, 250, 250)
    rgba[1, 4, 3] = 120
    return rgba, rgb


class MatteTests(unittest.TestCase):
    def test_defaults_reproduce_previous_temporal_blend(self):
        rgba, rgb = sample()
        prev = rgba[:, :, 3].copy()
        prev[4, 4] = 55
        out = matte.refine_rgba(rgba, rgb, prev, rgb.copy())
        expected = np.uint8(np.clip(.88 * 255 + .12 * 55, 0, 255))
        self.assertEqual(out[4, 4, 3], expected)
        self.assertEqual(out[4, 4, :3].tolist(), rgba[4, 4, :3].tolist())
        self.assertEqual(rgba[4, 4, 3], 255, "No modifica el buffer original")

    def test_disable_all_exact_identity(self):
        rgba, rgb = sample()
        out = matte.refine_rgba(rgba, rgb, temporal=0, feather=0, dehalo=0)
        np.testing.assert_array_equal(out, rgba)
        self.assertIsNot(out, rgba)

    def test_temporal_smoothing_reduces_static_alpha_flicker(self):
        rgba, rgb = sample()
        current = rgba.copy()
        current[4, 4, 3] = 125
        prev = rgba[:, :, 3].copy()
        static = matte.refine_rgba(current, rgb, prev, rgb, temporal=2)
        raw = matte.refine_rgba(current, rgb, prev, rgb, temporal=0)
        self.assertGreater(static[4, 4, 3], raw[4, 4, 3])

    def test_temporal_does_not_ghost_moving_foreground(self):
        rgba, rgb = sample()
        rgba[4, 4, 3] = 30
        last_rgb = rgb.copy()
        last_rgb[4, 4, :] = (210, 210, 210)
        previous = np.full((9, 9), 255, np.uint8)
        out = matte.refine_rgba(rgba, rgb, previous, last_rgb, temporal=2)
        self.assertEqual(out[4, 4, 3], 30)

    def test_temporal_resets_on_major_scene_cut(self):
        rgba, rgb = sample()
        previous = np.full((9, 9), 255, np.uint8)
        changed = np.full_like(rgb, 255)
        out = matte.refine_rgba(rgba, rgb, previous, changed, temporal=2)
        np.testing.assert_array_equal(out[:, :, 3], rgba[:, :, 3])

    def test_dehalo_lessens_bright_fringe_but_preserves_alpha(self):
        rgba, rgb = sample()
        # Semi-transparent white fringe near multiple opaque neighbors.
        rgba[2, 4, :3] = (250, 250, 250)
        rgba[2, 4, 3] = 130
        no_filter = matte.refine_rgba(rgba, rgb, temporal=0)
        improved = matte.refine_rgba(rgba, rgb, dehalo=2, temporal=0)
        self.assertLess(int(improved[2, 4, 0]), int(no_filter[2, 4, 0]))
        self.assertLess(int(improved[2, 4, 1]), int(no_filter[2, 4, 1]))
        self.assertEqual(int(improved[2, 4, 3]), 130)
        self.assertEqual(int(improved[4, 4, 0]), int(rgba[4, 4, 0]))

    def test_isolated_fine_hair_is_not_painted_over(self):
        rgba, rgb = sample()
        rgba[0, 0] = [230, 205, 170, 75]  # pelo de 1 píxel, sin centro opaco
        improved = matte.refine_rgba(rgba, rgb, dehalo=2, temporal=0)
        self.assertEqual(improved[0, 0].tolist(), rgba[0, 0].tolist())

    def test_feather_does_not_erase_semitransparent_isolated_hair(self):
        rgba, rgb = sample()
        rgba[0, 0] = [230, 205, 170, 65]
        smooth = matte.refine_rgba(rgba, rgb, feather=2, temporal=0)
        self.assertEqual(smooth[0, 0].tolist(), rgba[0, 0].tolist())

    def test_feather_only_modifies_partial_alpha_not_opaque_or_clear(self):
        rgba, rgb = sample()
        rgba[2, 4, 3] = 115
        improved = matte.refine_rgba(rgba, rgb, feather=2, temporal=0)
        self.assertNotEqual(int(improved[2, 4, 3]), 115)
        self.assertEqual(int(improved[4, 4, 3]), 255)
        self.assertEqual(int(improved[0, 0, 3]), 0)
        self.assertEqual(rgba[2, 4, 3], 115)

    def test_reject_wrong_ranges_or_shapes_without_crashes(self):
        rgba, rgb = sample()
        for mode in (-1, 3, 7, True):
            with self.assertRaises(ValueError):
                matte.refine_rgba(rgba, rgb, feather=mode)
        with self.assertRaises(ValueError):
            matte.refine_rgba(rgba, np.zeros((4, 5, 3), np.uint8))
        with self.assertRaises(ValueError):
            matte.refine_rgba(rgba, rgb, previous_alpha=np.zeros((9, 9), np.uint8))

    def test_background_remover_forwards_matte_controls_to_real_processing(self):
        rgba, rgb = sample()
        original = rgba.copy()
        original[2, 4, 3] = 115
        fake_rembg = types.ModuleType("rembg")
        fake_rembg.remove = lambda image, session, decontaminate: Image.fromarray(original, "RGBA")
        # No usar patch.dict(sys.modules): al restaurar el diccionario completo
        # puede eliminar extensiones importadas (SciPy/NumPy) e impedir recargarlas.
        old_module = sys.modules.get("rembg")
        sys.modules["rembg"] = fake_rembg
        try:
            result = app.process_frame(rgb, object(), border=0, feather=1, dehalo=2, temporal=0)
        finally:
            if old_module is None:
                sys.modules.pop("rembg", None)
            else:
                sys.modules["rembg"] = old_module
        self.assertEqual(result.shape, rgba.shape)
        self.assertEqual(result.dtype, np.uint8)
        self.assertNotEqual(result[2, 4, 3], rgba[2, 4, 3])


if __name__ == "__main__":
    unittest.main()
