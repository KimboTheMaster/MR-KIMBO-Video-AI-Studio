import unittest
import numpy as np
from studio_precision_matte import preview_matte


class PreviewMatteTests(unittest.TestCase):
    def setUp(self):
        self.rgb = np.zeros((12, 12, 3), np.uint8)
        self.rgba = np.zeros((12, 12, 4), np.uint8)
        self.rgba[:, :5, 3] = 255
        self.rgba[:, 5:7, 3] = 128
        self.messages = []

    def test_budget_skip(self):
        out = preview_matte(self.rgb, self.rgba, self.messages.append, max_pixels=10)
        self.assertIs(out, self.rgba)
        self.assertIn("límite", self.messages[-1])

    def test_solver_failure_preserves_baseline(self):
        def fail(*args):
            raise RuntimeError("solver")
        out = preview_matte(self.rgb, self.rgba, self.messages.append, solver=fail)
        self.assertIs(out, self.rgba)
        self.assertIn("RuntimeError", self.messages[-1])

    def test_success_is_separate_candidate(self):
        out = preview_matte(self.rgb, self.rgba, self.messages.append,
                            solver=lambda rgb, trimap: trimap)
        self.assertIsNot(out, self.rgba)
        self.assertIn("aplicado", self.messages[-1])
        self.assertEqual(int(self.rgba[5, 5, 3]), 128)

    def test_large_preview_refines_bounded_subject_without_changing_other_pixels(self):
        rgb = np.zeros((100, 140, 3), np.uint8)
        rgba = np.zeros((100, 140, 4), np.uint8)
        rgba[:, :, :3] = 60
        rgba[40:60, 55:75, 3] = 255
        rgba[40:60, 75:79, 3] = 90

        def solve(image, trimap):
            self.assertEqual(trimap.shape, (44, 48))
            self.assertTrue(np.all(trimap[[0, -1]] == 0))
            return trimap

        output = preview_matte(rgb, rgba, self.messages.append, max_pixels=2500, solver=solve)
        self.assertEqual(output.shape, rgba.shape)
        self.assertEqual(int(output[49, 77, 3]), 128)
        self.assertIn("región de 48×44", self.messages[-1])
        np.testing.assert_array_equal(output[:, :, :3], rgba[:, :, :3])
        np.testing.assert_array_equal(output[:28], rgba[:28])
        np.testing.assert_array_equal(output[72:], rgba[72:])

    def test_large_subject_preserves_base_if_crop_exceeds_budget(self):
        rgb = np.zeros((100, 140, 3), np.uint8)
        rgba = np.zeros((100, 140, 4), np.uint8)
        rgba[15:85, 20:120, 3] = 255
        result = preview_matte(rgb, rgba, self.messages.append, max_pixels=2000,
                               solver=lambda *args: self.fail("ran over budget"))
        self.assertIs(result, rgba)
        self.assertIn("límite", self.messages[-1])
