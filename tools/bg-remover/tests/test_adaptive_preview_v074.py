import unittest
import app


class AdaptivePreviewTests(unittest.TestCase):
    def test_landscape_and_portrait_bounds(self):
        self.assertEqual(app.preview_dimensions(3840, 2160, "Original", "auto"), (1280, 720))
        self.assertEqual(app.preview_dimensions(2160, 3840, "Original", "auto"), (720, 1280))
        self.assertEqual(app.preview_dimensions(3840, 2160, "Original", "fast"), (960, 540))

    def test_small_source_and_full_quality(self):
        self.assertEqual(app.preview_dimensions(640, 360, "Original", "auto"), (640, 360))
        self.assertEqual(app.preview_dimensions(3840, 2160, "1080", "full"), app.dimensions(3840, 2160, "1080"))
        with self.assertRaises(ValueError):
            app.preview_dimensions(640, 360, "Original", "invalid")
