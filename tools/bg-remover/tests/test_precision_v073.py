"""Regresiones v0.7.3 Precision: comparador IA no destructivo y selección Qt6."""
from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import studio_precision as precision


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="mrkimbo-v073-")
        self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name) / "mmd_source.mp4"
        self.source.write_bytes(b"REFERENCE_SOURCE_DO_NOT_TOUCH")

    def fake_inference(self, rgb, session, border=0, **kw):
        out = np.zeros((*rgb.shape[:2], 4), np.uint8)
        out[:, :, :3] = rgb
        out[7:30, 8:38, 3] = 255
        if session == "birefnet-general-lite":
            out[7:30, 8:12, 3] = 24
        return out

    def compare(self, *, at=3.0, start_time=None, end_time=None,
                stop=None, fade_in=False, fade_out=False):
        rgb = np.full((40, 50, 3), (50, 180, 95), dtype=np.uint8)
        source_copy = self.source.read_bytes()
        seen = []
        def inference(image, session, border=0, **settings):
            seen.append((image.copy(), session, border, settings))
            return self.fake_inference(image, session, border, **settings)
        with (patch.object(precision.mm, "is_ready", return_value=True),
              patch.object(precision.bg, "video_details", return_value=(50, 40, 8.0)),
              patch.object(precision.bg, "dimensions", return_value=(50, 40)),
              patch.object(precision.bg, "grab_frame", return_value=rgb.copy()) as extract,
              patch.object(precision.bg, "load_model", side_effect=lambda model, *a, **kw: model) as load,
              patch.object(precision.bg, "process_frame", side_effect=inference)):
            result = precision.compare_models(
                str(self.source), "isnet-anime", "birefnet-general-lite",
                "Original", 0, at, backend="auto", feather=1, dehalo=2,
                temporal=1, spill=0, fade_in=fade_in, fade_out=fade_out,
                fade_duration=.6, fade_audio=True, start_time=start_time,
                end_time=end_time, preview_fps=30, stop=stop,
                report=lambda _: None)
        self.assertEqual(self.source.read_bytes(), source_copy)
        self.assertEqual(extract.call_count, 1, "Un solo fotograma RGB para ambos")
        self.assertEqual(load.call_count, 2)
        self.assertEqual(len(seen), 2)
        np.testing.assert_array_equal(seen[0][0], seen[1][0])
        self.assertEqual(seen[0][1], "isnet-anime")
        self.assertEqual(seen[1][1], "birefnet-general-lite")
        self.assertEqual(seen[0][3], seen[1][3])
        self.assertEqual(seen[0][3]["dehalo"], 2)
        self.assertEqual(seen[0][3]["feather"], 1)
        return result

    def test_compare_two_models_and_all_preview_surfaces(self):
        result = self.compare()
        self.assertEqual(result["models"], ("isnet-anime", "birefnet-general-lite"))
        self.assertEqual(set(result["timings"]), {"A", "B"})
        self.assertTrue(all(data["seconds"] >= 0 for data in result["timings"].values()))
        self.assertEqual(set(result["files"]), set(precision.SURFACES) | {"A", "B"})
        self.assertGreater(result["metrics"]["changed_pct"], 0)
        for key, path in result["files"].items():
            self.assertTrue(path.is_file(), key)
            with Image.open(path) as im:
                self.assertEqual(im.mode, "RGBA" if key in ("A", "B") else "RGB")
        with Image.open(result["files"]["A"]) as a, Image.open(result["files"]["B"]) as b:
            self.assertEqual(a.getpixel((9, 10))[3], 255)
            self.assertEqual(b.getpixel((9, 10))[3], 24)

    def test_repeated_comparison_never_overwrites_files(self):
        first = self.compare()
        previous = first["files"]["TABLERO"].read_bytes()
        second = self.compare()
        self.assertNotEqual(first["files"]["TABLERO"], second["files"]["TABLERO"])
        self.assertEqual(first["files"]["TABLERO"].read_bytes(), previous)

    def test_trim_and_fades_apply_equally(self):
        preview = self.compare(at=2.0, start_time=2.0, end_time=6.0,
                               fade_in=True, fade_out=True)
        with Image.open(preview["files"]["A"]) as a, Image.open(preview["files"]["B"]) as b:
            self.assertEqual(a.getpixel((15, 15))[3], 0)
            self.assertEqual(b.getpixel((15, 15))[3], 0)

    def test_invalid_or_missing_model_no_output_created(self):
        with patch.object(precision.mm, "is_ready", return_value=True):
            with self.assertRaisesRegex(ValueError, "diferentes"):
                precision.compare_models(str(self.source), "isnet-anime", "isnet-anime",
                                         "Original", 0, 3)
        with patch.object(precision.mm, "is_ready",
                          side_effect=lambda name: name == "isnet-anime"):
            with self.assertRaisesRegex(ValueError, "Modelo B"):
                precision.compare_models(str(self.source), "isnet-anime",
                                         "birefnet-general-lite", "Original", 0, 3)
        self.assertEqual(list(Path(self.tmp.name).glob("*COMPARACION_MODELOS*")), [])

    def test_cancellation_does_not_write_any_comparison(self):
        event = threading.Event()
        event.set()
        with (patch.object(precision.mm, "is_ready", return_value=True),
              patch.object(precision.bg, "video_details", return_value=(50, 40, 8)),
              patch.object(precision.bg, "dimensions", return_value=(50, 40))):
            with self.assertRaises(InterruptedError):
                precision.compare_models(str(self.source), "isnet-anime",
                                         "birefnet-general-lite", "Original", 0, 3,
                                         stop=event)
        self.assertEqual(list(Path(self.tmp.name).glob("*COMPARACION_MODELOS*")), [])

    def test_alpha_statistics_not_a_quality_score(self):
        a = np.array([[0, 255], [90, 120]], np.uint8)
        b = np.array([[0, 255], [200, 120]], np.uint8)
        m = precision.metrics(a, b)
        self.assertEqual(m["changed_pct"], 25.0)
        self.assertGreater(m["avg_alpha_delta"], 0.0)
        self.assertLessEqual(m["foreground_a_pct"], 100.0)
        with self.assertRaises(ValueError):
            precision.metrics(a, np.zeros((3, 3), np.uint8))


try:
    from PySide6.QtWidgets import QApplication
    import studio_qt
except ImportError:
    QApplication = None


class FakeSignal:
    def connect(self, callback):
        self.callback = callback


class FakeWorker:
    last = None
    def __init__(self, task, params, parent=None):
        self.task = task
        self.params = params
        self.report = FakeSignal()
        self.completed = FakeSignal()
        FakeWorker.last = self
    def isRunning(self):
        return False
    def start(self):
        pass


@unittest.skipUnless(QApplication is not None and os.getenv("QT_QPA_PLATFORM") == "offscreen",
                     "Solo Qt6 offscreen")
class PrecisionQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_model_b_is_optional_and_comparison_uses_same_controls(self):
        with tempfile.TemporaryDirectory(prefix="mk-v073-ui-") as temp:
            source = Path(temp) / "source.mp4"
            source.write_bytes(b"x" * 2048)
            win = studio_qt.StudioWindow()
            try:
                win.use_video(str(source))
                self.assertTrue(win.bg_compare.isEnabled())
                self.assertEqual(win.compare_model_b.currentData(), "auto")
                self.assertFalse(win.choose_model_a.isEnabled())
                self.assertFalse(win.ab_surface.isEnabled())
                win.bg_feather.setCurrentIndex(1)
                win.bg_dehalo.setCurrentIndex(2)
                win.bg_time.setValue(3.2)
                with (patch.object(studio_qt.mm, "is_ready", return_value=True),
                      patch.object(studio_qt, "StudioWorker", FakeWorker)):
                    win.run_job("compare_models")
                    self.assertEqual(FakeWorker.last.task, "compare_models")
                    p = FakeWorker.last.params
                    self.assertEqual(p["model_a"], "birefnet-general")
                    self.assertEqual(p["model_b"], "birefnet-general-lite")
                    self.assertEqual(p["quality_preset"], "1080")
                    self.assertEqual(p["dehalo"], 2)
                    self.assertEqual(p["feather"], 1)
                    self.assertEqual(p["at"], 3.2)
                image = Image.new("RGB", (420, 220), (25, 65, 90))
                for surface in precision.SURFACES:
                    path = Path(temp) / (surface + ".png")
                    image.save(path)
                    win._on_log("COMPARACION A/B " + surface + ": " + str(path))
                win._on_log("COMPARACION A/B LISTA: " + temp)
                win._enable_actions(True)
                self.assertTrue(win.ab_surface.isEnabled())
                self.assertTrue(win.choose_model_b.isEnabled())
                win.ab_surface.setCurrentIndex(2)
                self.assertIn("NEGRO", win.preview_title.text())
                win.choose_model_b.click()
                self.assertEqual(win.bg_model.currentText(), "birefnet-general-lite")
                self.assertTrue(source.is_file())
            finally:
                win.close()

    def test_new_video_clears_old_comparison(self):
        with tempfile.TemporaryDirectory() as temp:
            src_a, src_b = Path(temp)/"one.mp4", Path(temp)/"two.mp4"
            for src in (src_a, src_b):
                src.write_bytes(b"x" * 2048)
            win = studio_qt.StudioWindow()
            try:
                win.ab_previews = {"TABLERO": Path(temp) / "fake.png"}
                win.ab_models = ("isnet-anime", "birefnet-general-lite")
                win.use_video(str(src_b))
                self.assertFalse(win.ab_previews)
                self.assertIsNone(win.ab_models)
                self.assertFalse(win.ab_surface.isEnabled())
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
