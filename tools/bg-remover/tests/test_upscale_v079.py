"""Regression checks for the 0.7.9 upscaler. No GPU or remote models required."""
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
import upscale_video as up
from test_upscale_video import fake_ai, make_source


class Upscale079(unittest.TestCase):
    def test_exact_80_percent_default_and_extremes(self):
        a, b = Image.new("RGB", (5, 9), (0, 100, 40)), Image.new("RGB", (5, 9), (200, 150, 80))
        result = up.blend_frame(a, b, up.strength_for(up.DEFAULT_MODE))
        self.assertEqual(result.getpixel((2, 2)), (160, 140, 72))
        self.assertIs(up.blend_frame(a, None, 0), a)
        self.assertIs(up.blend_frame(a, b, 1), b)
        self.assertEqual(up.strength_for("mmd", 37), .37)
        for n in (-1, 101, 1.5):
            with self.assertRaises(ValueError):
                up.strength_for("mmd", n)

    def test_portrait_landscape_native_and_limits(self):
        for height, width in ((1080, 1920), (1440, 2560), (2160, 3840)):
            self.assertEqual(up.output_size(1280, 720, 2, height), (width, height))
            self.assertEqual(up.output_size(720, 1280, 2, height), (height, width))
        info = dict(width=1280, height=720)
        self.assertEqual(up.native_scale(up.ANIME, 2, info, 2160), 3)
        self.assertEqual(up.native_scale("realesrgan-x4plus-anime", 2, info, 1080), 4)
        self.assertEqual(up.output_size(643, 361, 3), (1928, 1084))
        for size in ((1920, 1080, 2, 1080), (432, 240, 2, 2160)):
            with self.assertRaises(ValueError):
                up.output_size(*size)
        with self.assertRaisesRegex(ValueError, "HDR"):
            up.validate_request(Path(__file__), 2, up.ANIME, dict(info, hdr=True))

    def test_deblock_reduces_flat_noise_and_preserves_hard_edges(self):
        a = np.full((40, 64, 3), 60, np.uint8)
        a[:, 32:] = 210
        a[10, 10] += 8
        filtered = np.asarray(up.filters.clean_compression(Image.fromarray(a)))
        self.assertLess(filtered[10, 10, 0], 68)
        np.testing.assert_array_equal(filtered[:, 31:33], a[:, 31:33])

    def test_sharpness_bounded_and_effective_across_strips(self):
        ramp = np.array([60, 60, 76, 160, 180, 180], np.uint8)
        a = np.tile(ramp[None, :, None], (259, 1, 3))
        sharp = np.asarray(up.filters.sharpen(Image.fromarray(a)))
        self.assertGreater(int(sharp[0, 3, 0]) - int(sharp[0, 2, 0]), 84)
        self.assertEqual((sharp.min(), sharp.max()), (60, 180))
        np.testing.assert_array_equal(sharp[128], sharp[0])

    def test_temporal_rejects_motion_cuts_and_alpha_changes(self):
        history = up.filters.TemporalDetail()
        ref = Image.new("RGB", (40, 40), (100,)*3)
        older = Image.new("RGB", (40, 40), (110,)*3)
        mask = Image.new("L", ref.size, 255)
        self.assertIs(history.apply(ref, older, mask), older)
        new_mask = mask.copy()
        new_mask.paste(0, (10, 10, 15, 15))
        current = ref.copy()
        current.paste((140,)*3, (20, 20, 26, 26))
        result = history.apply(current, current, new_mask)
        self.assertEqual(result.getpixel((4, 4)), (104,)*3)
        self.assertEqual(result.getpixel((12, 12)), (100,)*3)
        self.assertEqual(result.getpixel((22, 22)), (140,)*3)
        cut = Image.new("RGB", ref.size, (200,)*3)
        self.assertIs(history.apply(cut, cut, new_mask), cut)

    def test_native_4x_resizes_and_batches_are_bounded(self):
        counts = []
        def ai(folder, dest, scale, *args):
            counts.append(len(list(folder.glob("*.png"))))
            self.assertEqual(scale, 4)
            fake_ai(folder, dest, scale, *args)
        with tempfile.TemporaryDirectory() as tmp, patch.object(up, "real_esrgan", side_effect=ai):
            originals = (Image.new("RGB", (16, 10), (v,)*3) for v in range(25))
            pairs = up.process_batches(originals, Path(tmp), (32, 20), 4, "realesrgan-x4plus", .8,
                                       threading.Event(), lambda _: None, cleanup=False,
                                       sharpness=False, temporal=True, total=25)
            self.assertEqual([r.getpixel((0, 0))[0] for _, r in pairs], list(range(25)))
            self.assertEqual(counts, [24, 1])
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_preview_callback_skips_external_viewer_and_matches_mask(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"LOCALAPPDATA": tmp}), \
             patch.object(up, "engine_exe"), patch.object(up, "real_esrgan", side_effect=fake_ai), \
             patch.object(up.comparison, "open_comparison") as viewer:
            src = make_source(Path(tmp), True)
            seen = []
            path = up.improve(src, preview_at=.2, cleanup=True, sharpness=True, temporal=True,
                              intensity=67, on_compare=lambda *args: seen.append(args), report=lambda _: None)
            self.assertTrue(path.exists())
            before, after, value = seen[0]
            self.assertEqual(value, .67)
            self.assertEqual(before.size, (128, 96))
            self.assertEqual(before.getchannel("A").tobytes(), after.getchannel("A").tobytes())
            viewer.assert_not_called()

    def test_silent_mp4_without_engine_or_audio(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"LOCALAPPDATA": tmp}), \
             patch.object(up, "engine_exe") as engine:
            src = Path(tmp) / "silent.mp4"
            subprocess.run([up.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=s=160x90:r=10:d=0.4", "-an", str(src)], check=True, **up.hidden())
            out = up.improve(src, intensity=0, quality="Compacta", report=lambda _: None)
            self.assertFalse(up.media_info(out)["audio"])
            engine.assert_not_called()
            self.assertIn(b"bt709", subprocess.run([up.ffmpeg(), "-i", str(out)],
                          capture_output=True, **up.hidden()).stderr)

    def test_cancel_mid_batch_removes_only_own_output(self):
        stop = threading.Event()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
            src = make_source(Path(tmp), False)
            other = src.with_name("normal_MEJORADO_2x.incompleto.mp4")
            other.write_bytes(b"keep")
            def cancel(line):
                if line.startswith("PROGRESO"):
                    stop.set()
            with self.assertRaises(InterruptedError):
                up.improve(src, intensity=0, stop=stop, report=cancel)
            self.assertEqual(other.read_bytes(), b"keep")
            self.assertEqual(len(list(Path(tmp).glob("*.mp4"))), 2)
            self.assertFalse(list(Path(tmp).rglob("mrk_upscale_*")))

    def test_missing_cugan_must_not_launch_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(up, "engine_dir", return_value=Path(tmp)), \
             patch.object(up, "_run") as run:
            with self.assertRaisesRegex(RuntimeError, "Real-CUGAN"):
                up.real_esrgan(Path(tmp), Path(tmp), 2, "realcugan-se")
            run.assert_not_called()


@unittest.skipUnless(os.getenv("QT_QPA_PLATFORM") == "offscreen", "Qt offscreen only")
class UpscaleView079(unittest.TestCase):
    def test_controls_pan_keyboard_and_split(self):
        from PySide6.QtCore import Qt, QPoint
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        import studio_qt
        app = QApplication.instance() or QApplication([])
        window = studio_qt.StudioWindow()
        self.addCleanup(window.close)
        window.tabs.setCurrentIndex(2)
        window.show()
        app.processEvents()
        self.assertEqual(window.up_percent.value(), 80)
        window.up_amount.setValue(0)
        self.assertFalse(window.up_model.isEnabled())
        window.up_method.setCurrentIndex(window.up_method.findData("mmd"))
        self.assertEqual(window.up_amount.value(), 80)
        frame = Image.new("RGB", (2400, 900))
        window._up_compare(frame, frame, .8)
        app.processEvents()
        view = window.up_view
        self.assertIs(window.preview_stack.currentWidget(), view)
        window.preview_zoom.setCurrentIndex(2)
        QTest.keyClick(view, Qt.Key_Right)
        self.assertAlmostEqual(view.split, .55)
        pos = QPoint(round(view.width()*.55), 60)
        QTest.mousePress(view, Qt.LeftButton, pos=pos)
        QTest.mouseMove(view, QPoint(70, 60))
        QTest.mouseRelease(view, Qt.LeftButton, pos=QPoint(70, 60))
        self.assertAlmostEqual(view.split, 70/view.width())
        QTest.mousePress(view, Qt.LeftButton, pos=QPoint(130, 70))
        QTest.mouseMove(view, QPoint(200, 90))
        QTest.mouseRelease(view, Qt.LeftButton, pos=QPoint(200, 90))
        self.assertEqual(view.offset.x(), 70)
        window.preview_stack.setCurrentWidget(window.preview_area)
        self.assertIsNone(view.before)
