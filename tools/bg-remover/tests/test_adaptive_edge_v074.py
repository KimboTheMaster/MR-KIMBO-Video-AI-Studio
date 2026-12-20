import unittest
import numpy as np
from studio_matte import refine_rgba


class AdaptiveEdgeTests(unittest.TestCase):
    def fixture(self):
        rgba = np.zeros((9, 9, 4), dtype=np.uint8)
        rgba[:, :4, 3] = 255
        rgba[:, 4, 3] = 64
        return rgba

    def test_high_contrast_protects_partial_alpha(self):
        rgba = self.fixture()
        flat = np.zeros((9, 9, 3), dtype=np.uint8)
        edge = flat.copy()
        edge[:, :4] = 255
        a = refine_rgba(rgba, flat, feather=2, temporal=0)
        b = refine_rgba(rgba, edge, feather=2, temporal=0)
        self.assertLess(abs(int(b[4, 4, 3])-64), abs(int(a[4, 4, 3])-64))
        self.assertEqual(int(b[4, 5, 3]), 0)

    def test_level_one_unchanged_by_source_contrast(self):
        rgba = self.fixture()
        flat = np.zeros((9, 9, 3), dtype=np.uint8)
        edge = flat.copy()
        edge[:, :4] = 255
        np.testing.assert_array_equal(
            refine_rgba(rgba, flat, feather=1, temporal=0),
            refine_rgba(rgba, edge, feather=1, temporal=0))

    def test_isolated_detail_and_inputs_preserved(self):
        rgba = self.fixture()
        rgba[4, 7, 3] = 90
        original = rgba.copy()
        rgb = np.zeros((9, 9, 3), dtype=np.uint8)
        result = refine_rgba(rgba, rgb, feather=2, temporal=0)
        self.assertEqual(int(result[4, 7, 3]), 90)
        np.testing.assert_array_equal(rgba, original)
