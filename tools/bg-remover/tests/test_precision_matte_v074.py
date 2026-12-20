import unittest
import numpy as np
from studio_precision_matte import precision_matte


class PrecisionMatteTests(unittest.TestCase):
    def fixture(self):
        rgb = np.zeros((16, 16, 3), np.uint8)
        rgba = np.zeros((16, 16, 4), np.uint8)
        rgba[:, :7, 3] = 255
        rgba[:, 7:9, 3] = 100
        return rgb, rgba

    def test_known_regions_and_input_preserved(self):
        rgb, rgba = self.fixture()
        original = rgba.copy()
        out = precision_matte(rgb, rgba, solver=lambda im, t: np.full(t.shape, .5))
        self.assertEqual(out[8, 3, 3], 255)
        self.assertEqual(out[8, 13, 3], 0)
        self.assertEqual(out[8, 8, 3], 128)
        np.testing.assert_array_equal(rgba, original)
        np.testing.assert_array_equal(out[:, :, :3], original[:, :, :3])

    def test_pixel_budget_skips_solver(self):
        rgb, rgba = self.fixture()
        self.assertIsNone(precision_matte(rgb, rgba, max_pixels=100,
                         solver=lambda *a: self.fail("solver called")))

    def test_degenerate_mask_skips_solver(self):
        rgb, rgba = self.fixture()
        rgba[:, :, 3] = 255
        self.assertIsNone(precision_matte(rgb, rgba,
                         solver=lambda *a: self.fail("solver called")))

    def test_invalid_solver_output_rejected(self):
        rgb, rgba = self.fixture()
        with self.assertRaises(ValueError):
            precision_matte(rgb, rgba, solver=lambda im,t: np.full(t.shape, np.nan))

    def test_real_solver_synthetic_transition(self):
        # Known black background, white foreground, linear mixture.
        width = 32
        truth = np.clip((20 - np.arange(width)) / 8, 0, 1)
        rgb = np.broadcast_to(np.rint(truth * 255).astype(np.uint8)[None, :, None],
                              (24, width, 3)).copy()
        rgba = np.zeros((24, width, 4), np.uint8)
        rgba[:, :, :3] = rgb
        rgba[:, :12, 3] = 255
        rgba[:, 12:21, 3] = 128
        out = precision_matte(rgb, rgba)
        self.assertIsNotNone(out)
        target = truth[None, :] * 255
        before = np.abs(rgba[:, :, 3].astype(float) - target).mean()
        after = np.abs(out[:, :, 3].astype(float) - target).mean()
        self.assertLess(after, before)
        self.assertEqual(int(out[12, 3, 3]), 255)
        self.assertEqual(int(out[12, 27, 3]), 0)
