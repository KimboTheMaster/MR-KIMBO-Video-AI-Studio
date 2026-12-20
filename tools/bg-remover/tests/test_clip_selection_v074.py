"""Pruebas de regresión para el modelo de selección v0.7.4."""
import unittest

from studio_clip_selection import ClipSelection


class ClipSelectionTests(unittest.TestCase):
    def test_full_clip_and_roundtrip(self):
        clip = ClipSelection.from_seconds("demo.webm", 20, 30000, 1001)
        self.assertEqual(clip.start_seconds, 0)
        self.assertEqual(clip.end_seconds, 20)
        self.assertEqual(ClipSelection.from_dict(clip.to_dict()), clip)

    def test_edit_is_non_destructive(self):
        original = ClipSelection.from_seconds("demo.webm", 20, 30)
        changed = original.with_range(2.5, 8.25)
        self.assertEqual(original.start_seconds, 0)
        self.assertEqual(original.end_seconds, 20)
        self.assertEqual(changed.length_seconds, 5.75)
        self.assertEqual(changed.clamp_playhead(100), 8.25)
        self.assertEqual(changed.clamp_playhead(-3), 2.5)

    def test_invalid_ranges(self):
        for start, end in ((-1, 5), (2, 2), (5, 2), (0, 21),
                           (float("nan"), 5), (0, float("inf")),
                           (0, 0.01)):
            with self.subTest(start=start, end=end):
                with self.assertRaises(ValueError):
                    ClipSelection.from_seconds("demo.webm", 20, 30,
                                               start=start, end=end)

    def test_short_clip_one_frame(self):
        clip = ClipSelection.from_seconds("one.webm", 1 / 25, 25)
        self.assertGreater(clip.length_seconds, 0)
        with self.assertRaises(ValueError):
            clip.with_range(0, .01)

    def test_invalid_metadata(self):
        with self.assertRaises(ValueError):
            ClipSelection.from_seconds("", 10, 30)
        with self.assertRaises(ValueError):
            ClipSelection.from_seconds("demo.webm", 10, 0)
        with self.assertRaises(ValueError):
            ClipSelection.from_dict({"source_path": "demo.webm"})


if __name__ == "__main__":
    unittest.main()
