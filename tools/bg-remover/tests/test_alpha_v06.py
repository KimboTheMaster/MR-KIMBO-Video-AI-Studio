"""Regresiones de Alpha Restoration, incluyendo WebM VP9 con audio real."""
from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import studio_alpha_restore as alpha
import studio_review as review
import upscale_video as video
from test_upscale_video import make_source


class AlphaPixelsTests(unittest.TestCase):
    def test_preserve_alpha_is_exact_even_with_aggressive_options(self):
        frame = np.zeros((24, 24, 4), np.uint8)
        frame[4:20, 4:20] = [35, 185, 125, 255]
        frame[4, 8] = [250, 250, 250, 130]
        original = frame.copy()
        edited = alpha.refine_existing(frame, preserve=True, feather=2,
                                        dehalo=2, temporal=2, specks=2)
        np.testing.assert_array_equal(edited[:, :, 3], original[:, :, 3])
        np.testing.assert_array_equal(frame, original)
        self.assertLess(int(edited[4, 8, 0]), int(original[4, 8, 0]))

    def test_no_filter_does_not_change_frame(self):
        a = np.random.default_rng(42).integers(0, 256, (24, 24, 4), dtype=np.uint8)
        b = alpha.refine_existing(a, preserve=True, feather=0, dehalo=0, temporal=0, specks=0)
        np.testing.assert_array_equal(b, a)

    def test_small_specks_removed_only_when_explicitly_enabled(self):
        a = np.zeros((26, 26, 4), np.uint8)
        a[3:20, 3:20, 3] = 255
        a[24, 24, 3] = 255
        keep = alpha.refine_existing(a, preserve=True, dehalo=0, specks=2)
        clean = alpha.refine_existing(a, preserve=False, dehalo=0, specks=1)
        self.assertEqual(int(keep[24, 24, 3]), 255)
        self.assertEqual(int(clean[24, 24, 3]), 0)
        self.assertEqual(int(clean[9, 9, 3]), 255)

    def test_options_reject_invalid_or_executable_values(self):
        for key, value in (("specks", 5), ("dehalo", -2),
                           ("preserve", "false"), ("temporal", True)):
            opts = dict(preserve=True, feather=0, dehalo=0, temporal=0, specks=0)
            opts[key] = value
            with self.assertRaises(ValueError):
                alpha.validate_options(**opts)

    def test_builtin_presets_have_safe_defaults(self):
        for name, parameters in alpha.PRESETS.items():
            self.assertEqual(alpha.validate_options(**parameters), parameters)
        self.assertTrue(alpha.PRESETS["Filmora · recorte manual"]["preserve"])
        self.assertEqual(alpha.PRESETS["Filmora · recorte manual"]["specks"], 0)


class AlphaFileTests(unittest.TestCase):
    def setUp(self):
        alpha.STOP.clear()

    def tearDown(self):
        alpha.STOP.clear()

    def test_reject_non_alpha_mp4(self):
        with tempfile.TemporaryDirectory() as d:
            src = make_source(Path(d) / "opaque", alpha=False)
            with self.assertRaisesRegex(ValueError, "requiere un WebM"):
                alpha.alpha_info(src)

    def test_real_vp8_vp9_preview_and_alpha_mask(self):
        with tempfile.TemporaryDirectory() as d:
            for codec in ("vp8", "vp9"):
                src = make_source(Path(d) / codec, alpha=True, codec=codec)
                messages = []
                dest = alpha.preview(str(src), at=0.07, report=messages.append)
                self.assertTrue(dest.exists())
                masks = list(src.parent.glob("*_MASCARA*.png"))
                self.assertTrue(masks)
                with Image.open(masks[-1]) as mask:
                    self.assertEqual(mask.mode, "L")
                    self.assertEqual(mask.size, (64, 48))
                    self.assertLess(mask.getextrema()[0], 250)
                self.assertTrue(any("COMPARACIÓN ANTES/DESPUÉS:" in x for x in messages))

    def test_export_vp9_preserves_original_and_audio(self):
        with tempfile.TemporaryDirectory() as d:
            src = make_source(Path(d) / "with_music", alpha=True)
            before = src.read_bytes()
            messages = []
            dest = alpha.export(str(src), fps=12, report=messages.append)
            self.assertTrue(dest.exists())
            self.assertNotEqual(dest, src)
            self.assertEqual(src.read_bytes(), before)
            info = video.media_info(dest)
            self.assertTrue(info["alpha"])
            self.assertTrue(info["audio"])
            self.assertEqual(info["codec"], "vp9")
            original_frame = review.extract_frame(src, video.media_info(src), 0.10)
            result_frame = review.extract_frame(dest, info, 0.10)
            orig = np.asarray(original_frame.getchannel("A"))
            result = np.asarray(result_frame.getchannel("A"))
            # Codificación con pérdidas VP9: comprobar conservación espacial,
            # no identidad bit a bit del alfa comprimido.
            foreground_original = orig > 200
            foreground_result = result > 200
            agreement = np.mean(foreground_original == foreground_result)
            self.assertGreater(agreement, .94)
            self.assertTrue(any("LISTO:" in x for x in messages))

    def test_export_cancel_does_not_remove_original(self):
        with tempfile.TemporaryDirectory() as d:
            src = make_source(Path(d) / "cancel", alpha=True)
            before = src.read_bytes()
            alpha.STOP.set()
            with self.assertRaises(InterruptedError):
                alpha.export(str(src), fps=12, report=lambda _: None)
            self.assertEqual(before, src.read_bytes())
            self.assertFalse(any(src.parent.glob("*incompleto.webm")))

    def test_output_file_never_overwrites_previous_export(self):
        with tempfile.TemporaryDirectory() as d:
            src = make_source(Path(d) / "separate", alpha=True)
            initial = alpha._unique_output(src)
            initial.write_bytes(b"keep existing")
            second = alpha._unique_output(src)
            self.assertNotEqual(initial, second)
            self.assertEqual(initial.read_bytes(), b"keep existing")


try:
    from PySide6.QtWidgets import QApplication
    import studio_qt
except ImportError:
    QApplication = None


class _Signal:
    def connect(self, _):
        pass


class _Worker:
    most_recent = None

    def __init__(self, task, params, parent=None):
        self.task = task
        self.params = params
        self.report, self.completed = _Signal(), _Signal()
        _Worker.most_recent = self

    def isRunning(self):
        return False

    def start(self):
        pass


@unittest.skipUnless(QApplication is not None and os.environ.get("QT_QPA_PLATFORM") == "offscreen",
                     "Requiere GUI Qt6 offscreen.")
class AlphaGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def test_four_tabs_and_ui_restore_controls(self):
        win = studio_qt.StudioWindow()
        win.show()
        self.qt_app.processEvents()
        try:
            self.assertEqual(win.tabs.count(), 4)
            win.tabs.setCurrentIndex(1)
            self.qt_app.processEvents()
            self.assertTrue(win.alpha_preserve.isChecked())
            self.assertFalse(win.alpha_feather.isEnabled())
            self.assertTrue(win.alpha_dehalo.isEnabled())
            self.assertTrue(win.alpha_preview.isVisible())
            self.assertTrue(win.alpha_export.isVisible())
            idx = win.alpha_preset.findText("Estabilizar máscara")
            self.assertGreater(idx, 0)
            win.alpha_preset.setCurrentIndex(idx)
            self.assertFalse(win.alpha_preserve.isChecked())
            self.assertEqual(win.alpha_temporal.currentData(), 1)
            self.assertTrue(win.alpha_temporal.isEnabled())
            win.alpha_preserve.setChecked(True)
            self.assertFalse(win.alpha_specks.isEnabled())
        finally:
            win.close()

    def test_viewer_mask_mode_switch_and_worker_parameters(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "fake.webm"
            src.write_bytes(b"fake video without FFmpeg validation; worker owns parsing")
            mask = Path(d) / "mask.png"
            image = Path(d) / "comparison.png"
            Image.new("L", (64, 64), 70).save(mask)
            Image.new("RGB", (128, 64), (80, 120, 140)).save(image)
            win = studio_qt.StudioWindow()
            win.show()
            self.qt_app.processEvents()
            try:
                win.use_video(str(src))
                with patch.object(studio_qt, "StudioWorker", _Worker):
                    win.run_job("preview_alpha")
                    self.assertEqual(_Worker.most_recent.task, "preview_alpha")
                    self.assertTrue(_Worker.most_recent.params["preserve"])
                    self.assertEqual(_Worker.most_recent.params["dehalo"], 1)
                    win.run_job("export_alpha")
                    self.assertEqual(_Worker.most_recent.task, "export_alpha")
                    self.assertIsNone(_Worker.most_recent.params["fps"])
                win._on_log("MÁSCARA ALFA: " + str(mask))
                win._on_log("COMPARACIÓN ANTES/DESPUÉS: " + str(image))
                win.view_mode.setCurrentText("Máscara alfa")
                self.qt_app.processEvents()
                self.assertEqual(win.last_image.width(), 64)
                win.view_mode.setCurrentText("Antes / Después")
                self.assertEqual(win.last_image.width(), 128)
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
