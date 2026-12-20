import unittest
import numpy as np
from studio_matte import refine_rgba


class AdaptiveHaloTests(unittest.TestCase):
    def test_strong_dehalo_preserves_high_alpha_color(self):
        rgba = np.zeros((7, 7, 4), dtype=np.uint8)
        rgba[:, :3, 3] = 255
        rgba[:, 3, 3] = 220
        rgba[:, 3, 0] = 200
        rgb = rgba[:, :, :3].copy()
        low = refine_rgba(rgba, rgb, dehalo=1, temporal=0)
        high = refine_rgba(rgba, rgb, dehalo=2, temporal=0)
        self.assertGreater(int(high[3, 3, 0]), int(low[3, 3, 0]))
        np.testing.assert_array_equal(high[:, :, 3], rgba[:, :, 3])

    def test_low_alpha_still_receives_strong_correction(self):
        rgba = np.zeros((7, 7, 4), dtype=np.uint8)
        rgba[:, :3, 3] = 255
        rgba[:, 3, 3] = 64
        rgba[:, 3, 0] = 200
        rgb = rgba[:, :, :3].copy()
        low = refine_rgba(rgba, rgb, dehalo=1, temporal=0)
        high = refine_rgba(rgba, rgb, dehalo=2, temporal=0)
        self.assertLess(int(high[3, 3, 0]), int(low[3, 3, 0]))
        np.testing.assert_array_equal(high[:, :, 3], rgba[:, :, 3])
