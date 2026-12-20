"""Calidad v0.7.2: sin regresiones, sin necesidad de GPU ni videos privados."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

import studio_quality as quality
import studio_matte as matte
import studio_presets as presets


def sample_green():
    src = np.zeros((14, 14, 3), np.uint8)
    src[:] = (22, 230, 22)  # fondo verde REAL
    rgba = np.zeros((14, 14, 4), np.uint8)
    rgba[:, :, :3] = (22, 230, 22)
    rgba[3:11, 3:11] = (95, 180, 60, 120)  # halo
    rgba[4:10, 4:10] = (145, 80, 50, 255)  # personaje
    src[4:10, 4:10] = (145, 80, 50)
    rgba[0, 0] = (100, 210, 70, 80)  # pelo aislado, sin sólido
    return rgba, src


class QualityPixelsTests(unittest.TestCase):
    def test_quality_validation(self):
        for crf in (18, 22, 26):
            self.assertEqual(quality.validate_crf(crf), crf)
        for wrong in (0, 17, 30, True, 22.0, "22"):
            with self.assertRaises(ValueError):
                quality.validate_crf(wrong)

    def test_disabled_returns_exact_independent_copy(self):
        rgba, src = sample_green()
        actual = quality.clean_green_spill(rgba, src)
        np.testing.assert_array_equal(actual, rgba)
        self.assertIsNot(actual, rgba)

    def test_conservative_cleanup_preserves_alpha_opaque_hair_and_orig(self):
        rgba, src = sample_green()
        original = rgba.copy()
        a = quality.clean_green_spill(rgba, src, 1)
        b = quality.clean_green_spill(rgba, src, 2)
        self.assertLess(int(a[3, 5, 1]), int(rgba[3, 5, 1]))
        self.assertLessEqual(int(b[3, 5, 1]), int(a[3, 5, 1]))
        np.testing.assert_array_equal(a[:, :, 3], rgba[:, :, 3])
        np.testing.assert_array_equal(b[:, :, 3], rgba[:, :, 3])
        np.testing.assert_array_equal(a[4:10, 4:10], rgba[4:10, 4:10])
        np.testing.assert_array_equal(a[0, 0], rgba[0, 0])
        np.testing.assert_array_equal(rgba, original)

    def test_no_green_background_does_not_repaint_green_clothes(self):
        rgba, src = sample_green()
        src[:] = (40, 90, 150)
        src[4:10, 4:10] = (60, 230, 50)  # ropa verde opaca
        out = quality.clean_green_spill(rgba, src, 2)
        np.testing.assert_array_equal(out, rgba)

    def test_no_solid_neighbors_keeps_isolated_hair(self):
        rgba, src = sample_green()
        rgba[3:11, 3:11, 3] = 0
        out = quality.clean_green_spill(rgba, src, 2)
        np.testing.assert_array_equal(out[0, 0], rgba[0, 0])
        np.testing.assert_array_equal(out, rgba)

    def test_integration_matte_only_opt_in(self):
        rgba, src = sample_green()
        original = matte.refine_rgba(rgba, src, temporal=0, dehalo=0, feather=0)
        with_spill = matte.refine_rgba(rgba, src, temporal=0, dehalo=0, feather=0, spill=1)
        np.testing.assert_array_equal(original, rgba)
        self.assertLess(int(with_spill[3, 5, 1]), int(original[3, 5, 1]))

    def test_bad_levels_and_shapes_rejected(self):
        rgba, src = sample_green()
        for bad in (-1, 3, True, "1"):
            with self.assertRaises(ValueError):
                quality.clean_green_spill(rgba, src, bad)
            with self.assertRaises(ValueError):
                matte.refine_rgba(rgba, src, spill=bad)
        with self.assertRaises(ValueError):
            quality.clean_green_spill(rgba, src[:, :7], 2)

    def test_legacy_presets_upgrade_with_safe_defaults(self):
        previous = {k: v for k, v in presets.PRESETS["Anime / MMD · equilibrado"].items()
                    if k not in ("spill", "crf")}
        upgraded = presets.validate(previous)
        self.assertEqual(upgraded["spill"], 0)
        self.assertEqual(upgraded["crf"], 26)
        self.assertEqual(len(upgraded), 9)
        with self.assertRaises(ValueError):
            presets.validate({**previous, "spill": 2, "crf": 26, "unexpected": 1})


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
class QualityQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_ui_wiring_to_preview_export_and_preset(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "source.mp4"
            src.write_bytes(b"synthetic, UI only")
            win = studio_qt.StudioWindow()
            win.use_video(str(src))
            self.assertEqual(win.bg_spill.currentData(), 0)
            self.assertEqual(win.bg_crf.currentData(), 26)
            win.bg_spill.setCurrentIndex(1)   # green mild
            win.bg_crf.setCurrentIndex(2)     # CRF 18
            with (patch.object(studio_qt.mm, "is_ready", return_value=True),
                  patch.object(studio_qt, "StudioWorker", FakeWorker)):
                win.run_job("preview_bg")
                self.assertEqual(FakeWorker.last.params["spill"], 1)
                self.assertNotIn("crf", FakeWorker.last.params)
                win.run_job("export_bg")
                self.assertEqual(FakeWorker.last.params["spill"], 1)
                self.assertEqual(FakeWorker.last.params["crf"], 18)
            win.close()


if __name__ == "__main__":
    unittest.main()
