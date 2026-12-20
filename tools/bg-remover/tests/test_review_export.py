"""Pruebas de exportación/revisión posterior: canales alfa reales y no sobrescritura."""
from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image

import studio_review as review
from test_upscale_video import make_source


class ExportReviewTests(unittest.TestCase):
    def test_vp9_alpha_three_samples_and_comparison(self):
        with tempfile.TemporaryDirectory(prefix="kimbo-review-vp9-") as tmp:
            base = Path(tmp)
            original = make_source(base/"original", alpha=False)
            output = make_source(base/"out", alpha=True, codec="vp9")
            info = review.video.media_info(output)
            self.assertEqual(info["codec"], "vp9")
            self.assertTrue(info["alpha"])
            messages = []
            result = review.review_export(original, output, report=messages.append)
            self.assertTrue(result.exists())
            self.assertIn("REVISION", result.name)
            self.assertTrue(any("ALFA REAL EN VIDEO:" in m for m in messages))
            self.assertTrue(any("COMPARACIÓN ANTES/DESPUÉS:" in m for m in messages))
            self.assertEqual(original.suffix, ".mp4")
            self.assertTrue(output.exists())
            with Image.open(result) as image:
                self.assertEqual(image.mode, "RGB")
                self.assertGreater(image.width, 1000)
            # No se pierde una revisión ya guardada.
            second = review.review_export(original, output, report=lambda _: None)
            self.assertNotEqual(result, second)
            self.assertTrue(result.exists())

    def test_vp8_transparent_source_supported(self):
        with tempfile.TemporaryDirectory(prefix="kimbo-review-vp8-") as tmp:
            source = make_source(Path(tmp)/"source", alpha=True, codec="vp8")
            info = review.video.media_info(source)
            self.assertEqual(info["codec"], "vp8")
            frame = review.extract_frame(source, info, 0.04)
            self.assertEqual(frame.mode, "RGBA")
            self.assertLess(frame.getchannel("A").getextrema()[0], 250)

    def test_opaque_output_identified_correctly(self):
        with tempfile.TemporaryDirectory(prefix="kimbo-review-opaque-") as tmp:
            a = make_source(Path(tmp)/"first", alpha=False)
            b = make_source(Path(tmp)/"second", alpha=False)
            messages = []
            review.review_export(a, b, report=messages.append)
            self.assertTrue(any("SALIDA OPACA:" in x for x in messages))

    def test_review_cancellation_does_not_change_output(self):
        with tempfile.TemporaryDirectory(prefix="kimbo-review-stop-") as tmp:
            a = make_source(Path(tmp)/"first", alpha=False)
            b = make_source(Path(tmp)/"second", alpha=True)
            before = b.read_bytes()
            stop = threading.Event()
            stop.set()
            with self.assertRaises(InterruptedError):
                review.review_export(a, b, stop=stop, report=lambda _: None)
            self.assertEqual(before, b.read_bytes())

    def test_no_output_raises_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = make_source(Path(tmp)/"source", alpha=False)
            with self.assertRaises(FileNotFoundError):
                review.review_export(source, Path(tmp)/"missing.webm")


if __name__ == "__main__":
    unittest.main()
