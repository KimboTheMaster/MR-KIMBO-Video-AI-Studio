"""Pruebas de las mejoras v0.2 sin GPU ni contenido privado."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import app
import studio_compare as compare
from studio_metrics import ProcessingMeter, duration_text


class MeterTests(unittest.TestCase):
    def test_zero_elapsed_does_not_divide_by_zero(self):
        meter = ProcessingMeter(total_frames=600, started=100.0)
        snapshot = meter.snapshot(0, now=100.0)
        self.assertEqual(snapshot["fps"], 0)
        self.assertIsNone(snapshot["remaining_s"])
        self.assertEqual(snapshot["percent"], 0)

    def test_eta_represents_frames_not_final_encoding(self):
        meter = ProcessingMeter(total_frames=600, started=0.0)
        progress = meter.snapshot(150, now=50.0)
        self.assertAlmostEqual(progress["fps"], 3.0)
        self.assertAlmostEqual(progress["remaining_s"], 150)
        self.assertAlmostEqual(progress["percent"], 25)
        self.assertIn("3.00 cuadros/s", meter.format(150, now=50.0))

    def test_no_false_100_percent_before_finalize(self):
        meter = ProcessingMeter(total_frames=20, started=0)
        self.assertEqual(meter.snapshot(20, now=10)["percent"], 99.9)
        self.assertEqual(meter.snapshot(999, now=10)["percent"], 99.9)

    def test_clock_hms(self):
        self.assertEqual(duration_text(None), "calculando")
        self.assertEqual(duration_text(70), "01:10")
        self.assertEqual(duration_text(3661), "1:01:01")


class CompareTests(unittest.TestCase):
    def test_preview_with_rgba_shows_checkerboard_and_does_not_change_source(self):
        with tempfile.TemporaryDirectory(prefix="mr-kimbo-v02-") as tmp:
            dest = Path(tmp) / "comparacion.png"
            original = Image.new("RGB", (120, 80), (120, 55, 25))
            result = Image.new("RGBA", (240, 160), (250, 0, 30, 0))
            for y in range(40, 120):
                for x in range(60, 180):
                    result.putpixel((x, y), (20, 240, 70, 255))
            target = compare.save_comparison(original, result, dest, panel_width=200)
            self.assertTrue(target.exists())
            self.assertEqual(original.getpixel((0, 0)), (120, 55, 25))
            self.assertEqual(result.getpixel((0, 0)), (250, 0, 30, 0))
            with Image.open(target) as view:
                self.assertEqual(view.size[0], 436)
                # La esquina derecha contiene los cuadros, no el RGB oculto rojo.
                checker = view.getpixel((225, 53))
                self.assertNotEqual(checker, (250, 0, 30))
                self.assertEqual(view.mode, "RGB")
            duplicate = compare.save_comparison(original, result, dest, panel_width=200)
            self.assertNotEqual(duplicate, dest)
            self.assertEqual(dest.read_bytes(), target.read_bytes())

    def test_invalid_panel_width(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                compare.save_comparison(Image.new("RGB", (2, 2)), Image.new("RGBA", (2, 2)),
                                        Path(d) / "a.png", panel_width=32)

    def test_background_remover_generates_actual_comparison(self):
        with tempfile.TemporaryDirectory(prefix="mr-kimbo-preview-") as tmp:
            file = Path(tmp) / "clip.mp4"
            file.write_bytes(b"synthetic placeholder")
            w, h = 96, 64
            source = np.full((h, w, 3), (25, 90, 145), dtype=np.uint8)
            cut = np.zeros((h, w, 4), dtype=np.uint8)
            cut[12:52, 15:80, :] = (220, 40, 80, 255)
            with patch.object(app, "video_details", return_value=(w, h, 10.0)), \
                 patch.object(app, "load_model", return_value=object()), \
                 patch.object(app, "grab_frame", return_value=source), \
                 patch.object(app, "process_frame", return_value=cut), \
                 patch.object(app.os, "startfile", create=True):
                app.make_preview(str(file), "isnet-anime", "Original", 0, 1.5, lambda _: None)
            self.assertEqual(len(list(Path(tmp).glob("*ANTES_DESPUES*.png"))), 1)
            self.assertEqual(len(list(Path(tmp).glob("*ALFA.png"))), 1)


if __name__ == "__main__":
    unittest.main()
