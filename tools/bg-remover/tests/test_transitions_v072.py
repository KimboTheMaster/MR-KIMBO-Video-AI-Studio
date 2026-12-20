"""Transiciones de transparencia v0.7.2: curva, FFmpeg VP9+Opus y Qt6."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

import app as bg
import studio_quality as fx
import upscale_video as video
from test_upscale_video import make_source


class FadeMathTests(unittest.TestCase):
    def test_initial_configuration_and_curve(self):
        self.assertEqual(fx.validate_transition(), (0.6, True, True, True))
        self.assertEqual(fx.transition_gain(0.0, 4.0), 0.0)
        self.assertEqual(fx.transition_gain(.3, 4.0), .5)
        self.assertEqual(fx.transition_gain(2.0, 4.0), 1.0)
        self.assertAlmostEqual(fx.transition_gain(3.7, 4.0), .5)
        self.assertEqual(fx.transition_gain(4.0, 4.0), 0.0)

    def test_disabled_identity_and_no_mutation(self):
        rgba = np.full((4, 4, 4), 160, np.uint8)
        old = rgba.copy()
        for i in (0, 15, 29):
            out = fx.apply_alpha_fade(rgba, i, 30, 30, duration=0,
                                      fade_in=True, fade_out=True)
            np.testing.assert_array_equal(out, old)
            self.assertIsNot(out, rgba)
        np.testing.assert_array_equal(rgba, old)

    def test_rgb_unmodified_alpha_only_first_mid_last(self):
        rgba = np.zeros((6, 8, 4), np.uint8)
        rgba[:, :, :3] = (240, 30, 85)
        rgba[:, :, 3] = 200
        for i, expected in ((0, 0), (9, 200), (19, 0)):
            out = fx.apply_alpha_fade(rgba, i, 20, 10, duration=0.6)
            self.assertEqual(int(out[2, 2, 3]), expected)
            np.testing.assert_array_equal(out[:, :, :3], rgba[:, :, :3])
        self.assertEqual(int(rgba[2, 2, 3]), 200)

    def test_independent_in_and_out_and_short_clips(self):
        rgba = np.full((3, 3, 4), 255, np.uint8)
        only_in = fx.apply_alpha_fade(rgba, 19, 20, 10, fade_in=True, fade_out=False)
        only_out = fx.apply_alpha_fade(rgba, 0, 20, 10, fade_in=False, fade_out=True)
        self.assertEqual(int(only_in[0, 0, 3]), 255)
        self.assertEqual(int(only_out[0, 0, 3]), 255)
        self.assertEqual(fx.effective_fade(0.6, 0.4), .2)
        self.assertEqual(int(fx.apply_alpha_fade(rgba, 0, 1, 30)[0, 0, 3]), 255)

    def test_audio_filter_and_invalid_options(self):
        a = fx.audio_fade_filter(3.0)
        self.assertIn("asetpts=PTS-STARTPTS", a)
        self.assertIn("afade=t=in:st=0:d=0.600000", a)
        self.assertIn("afade=t=out:st=2.400000:d=0.600000", a)
        self.assertIsNone(fx.audio_fade_filter(3.0, fade_audio=False))
        self.assertIsNone(fx.audio_fade_filter(3.0, fade_in=False, fade_out=False))
        self.assertIn("d=0.200000", fx.audio_fade_filter(.4))
        for bad in (-1, 5.1, True, float("nan")):
            with self.assertRaises(ValueError):
                fx.validate_transition(bad)
        with self.assertRaises(ValueError):
            fx.validate_transition(fade_audio=1)
        with self.assertRaises(ValueError):
            fx.validate_transition(transition_out="unknown")

    def test_mixed_wipes_and_iris_use_alpha_from_the_existing_matte(self):
        rgba = np.full((12, 20, 4), (20, 40, 80, 170), np.uint8)
        rgba[6, 10, 3] = 0
        options = dict(duration=1.0, transition_in="wipe_x", transition_out="wipe_y")
        entrada = fx.apply_alpha_transition(rgba, 5, 31, 10, **options)
        salida = fx.apply_alpha_transition(rgba, 25, 31, 10, **options)
        np.testing.assert_array_equal(entrada[:, :10, 3], rgba[:, :10, 3])
        self.assertFalse(entrada[:, 10:, 3].any())
        np.testing.assert_array_equal(salida[6:, :, 3], rgba[6:, :, 3])
        self.assertFalse(salida[:6, :, 3].any())
        for frame in (0, 30):
            self.assertFalse(fx.apply_alpha_transition(rgba, frame, 31, 10, **options)[..., 3].any())
        np.testing.assert_array_equal(fx.apply_alpha_transition(rgba, 15, 31, 10, **options), rgba)
        circle = fx.apply_alpha_transition(rgba, 5, 31, 10, duration=1.0, transition_in="iris")
        self.assertEqual((circle[6, 10, 3], circle[6, 11, 3], circle[0, 0, 3]), (0, 170, 0))
        np.testing.assert_array_equal(circle[..., :3], rgba[..., :3])


class FadesOnRealWebmTests(unittest.TestCase):
    def setUp(self):
        bg.STOP.clear()

    def tearDown(self):
        bg.STOP.clear()

    def test_mixed_transitions_on_preview_and_decoded_webm(self):
        with tempfile.TemporaryDirectory(prefix="mk-transitions-") as folder:
            src = Path(folder) / "test.mkv"
            ff = bg.ffmpeg_binary()
            subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                            "testsrc2=s=96x64:r=12:d=2", "-f", "lavfi", "-i", "sine=d=2",
                            "-c:v", "ffv1", "-c:a", "pcm_s16le", str(src)],
                           check=True, timeout=30, **video.hidden())

            def visible_frame(rgb, *_args, **_options):
                return np.concatenate((rgb, np.full(rgb.shape[:2] + (1,), 255, np.uint8)), axis=2)

            options = dict(transition_in="wipe_x", transition_out="iris", fade_duration=.6,
                           fade_in=True, fade_out=True, fade_audio=True, report=lambda _: None)
            with (patch.object(bg, "load_model", return_value=object()),
                  patch.object(bg, "process_frame", side_effect=visible_frame),
                  patch.object(bg.comparison, "open_comparison")):
                image, _ = bg.make_preview(str(src), "isnet-anime", "Original", 0, .25,
                                           preview_fps=12, **options)
                out = bg.make_webm(str(src), "isnet-anime", "Original", 12, 0, **options)
            from PIL import Image
            with Image.open(image) as preview:
                self.assertEqual((preview.getpixel((10, 32))[3], preview.getpixel((80, 32))[3]), (255, 0))
            raw = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-c:v", "libvpx-vp9",
                                  "-i", str(out), "-pix_fmt", "rgba", "-f", "rawvideo", "pipe:1"],
                                 capture_output=True, check=True, timeout=30, **video.hidden())
            masks = np.frombuffer(raw.stdout, dtype=np.uint8).reshape((-1, 64, 96, 4))[..., 3]
            self.assertTrue(video.media_info(out)["audio"])
            self.assertFalse(masks[0].any())
            self.assertGreater(masks[3, 32, 10], 240)
            self.assertLess(masks[3, 32, 80], 15)
            self.assertGreater(masks[-4, 32, 48], 240)
            self.assertLess(masks[-4, 1, 1], 15)
            self.assertFalse(masks[-1].any())

    def test_audio_peak_protection_keeps_quiet_levels_and_limits_hot_samples(self):
        source = "aevalsrc=if(lt(t\\,0.35)\\,0.2\\,1.25)*sin(2*PI*440*t):s=48000:d=0.8"
        result = subprocess.run([video.ffmpeg(), "-hide_banner", "-loglevel", "error",
                                 "-f", "lavfi", "-i", source,
                                 "-af", fx.audio_delivery_filter(protect_peaks=True),
                                 "-f", "f32le", "pipe:1"],
                                capture_output=True, check=True, timeout=30, **video.hidden())
        audio = np.abs(np.frombuffer(result.stdout, dtype="<f4"))
        self.assertEqual(audio.size, 38400)
        self.assertAlmostEqual(float(audio[4800:9600].max()), .2, delta=.005)
        self.assertAlmostEqual(float(audio[24000:28000].max()), .75, delta=.02)

    def test_export_automatically_attenuates_only_the_loud_selection(self):
        with tempfile.TemporaryDirectory(prefix="mk-levels-") as folder:
            src = Path(folder) / "levels.mkv"
            ff = bg.ffmpeg_binary()
            tone = "aevalsrc=if(lt(t\\,2)\\,0.85\\,0.12)*sin(2*PI*440*t):s=48000:d=4"
            subprocess.run([ff, "-hide_banner", "-loglevel", "error",
                            "-f", "lavfi", "-i", "color=c=red:s=64x48:r=12:d=4",
                            "-f", "lavfi", "-i", tone,
                            "-c:v", "ffv1", "-c:a", "pcm_f32le", str(src)],
                           check=True, timeout=30, **video.hidden())

            def fake_frame(rgb, *_args, **_options):
                mask = np.zeros(rgb.shape[:2]+(1,), np.uint8)
                mask[:, :32] = 255
                return np.concatenate((rgb, mask), axis=2)

            with patch.object(bg, "load_model", return_value=object()), \
                 patch.object(bg, "process_frame", side_effect=fake_frame):
                for start, end, hot in ((0, 1.5, True), (2, 3.5, False)):
                    with self.subTest(start=start):
                        before, _ = bg.measure_export_audio(ff, src, start, end - start)
                        out = bg.make_webm(str(src), "isnet-anime", "Original", 12, 0,
                                           start_time=start, end_time=end, protect_audio_peaks=True,
                                           report=lambda _: None)
                        after, peak = bg.measure_export_audio(ff, out, 0, end - start)
                        self.assertTrue(video.media_info(out)["alpha"])
                        self.assertLess(peak, -1.0)
                        if hot:
                            self.assertGreater(before, -10.0)
                            self.assertAlmostEqual(after, -12.0, delta=0.5)
                        else:
                            self.assertLess(before, -18.0)
                            self.assertAlmostEqual(after, before, delta=0.5)

    def test_export_alpha_and_audio_preserved_with_fades(self):
        with tempfile.TemporaryDirectory(prefix="mk-fade-") as folder:
            src = make_source(Path(folder), alpha=False)
            def fake_segment(rgb, session, border=0, previous=None, last_rgb=None, **_):
                rgba = np.concatenate((rgb.copy(), np.full(rgb.shape[:2]+(1,), 255, np.uint8)), axis=2)
                rgba[:6, :6, 3] = 0
                return rgba
            with patch.object(bg, "load_model", return_value=object()), \
                 patch.object(bg, "process_frame", side_effect=fake_segment):
                out = bg.make_webm(str(src), "isnet-anime", "Original", 12, 0,
                                   fade_in=True, fade_out=True, fade_audio=True,
                                   fade_duration=0.6, protect_audio_peaks=True, report=lambda _: None)
            data = video.media_info(out)
            self.assertTrue(data["alpha"])
            self.assertTrue(data["audio"])
            self.assertEqual(data["codec"], "vp9")
            raw = subprocess.run([video.ffmpeg(), "-hide_banner", "-loglevel", "error",
                    "-c:v", "libvpx-vp9", "-i", str(out), "-map", "0:v:0",
                    "-pix_fmt", "rgba", "-f", "rawvideo", "pipe:1"],
                    capture_output=True, timeout=60, **video.hidden())
            self.assertEqual(raw.returncode, 0, raw.stderr.decode("utf8", "replace")[-500:])
            size = data["width"]*data["height"]*4
            self.assertEqual(len(raw.stdout) % size, 0)
            frames = np.frombuffer(raw.stdout, dtype=np.uint8).reshape(
                (-1, data["height"], data["width"], 4))
            self.assertGreaterEqual(frames.shape[0], 3)
            self.assertLess(int(frames[0, 20, 20, 3]), 50)
            self.assertGreater(int(frames[1, 20, 20, 3]), 80)
            self.assertLess(int(frames[-1, 20, 20, 3]), 80)
            self.assertTrue(src.exists())

    def test_export_without_audio_does_not_crash(self):
        with tempfile.TemporaryDirectory(prefix="mk-silent-fade-") as folder:
            src = make_source(Path(folder), alpha=False)
            silent = Path(folder)/"silent.mp4"
            proc = subprocess.run([video.ffmpeg(), "-hide_banner", "-loglevel", "error",
                                  "-y", "-i", str(src), "-an", "-c:v", "copy", str(silent)],
                                  capture_output=True, timeout=30, **video.hidden())
            self.assertEqual(proc.returncode, 0)
            def mock_frame(rgb, session, border=0, previous=None, last_rgb=None, **_):
                return np.concatenate((rgb, np.full(rgb.shape[:2]+(1,), 255, np.uint8)), axis=2)
            with patch.object(bg, "load_model", return_value=object()), \
                 patch.object(bg, "process_frame", side_effect=mock_frame):
                out = bg.make_webm(str(silent), "isnet-anime", "Original", 12, 0,
                                   fade_in=True, fade_out=True, fade_audio=True,
                                   protect_audio_peaks=True, report=lambda _: None)
            self.assertTrue(video.media_info(out)["alpha"])


try:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage
    import studio_qt
except ImportError:
    QApplication = None


class FakeSignal:
    def connect(self, callback):
        self.callback = callback


class FakeWorker:
    last = None
    def __init__(self, task, params, parent=None):
        self.task, self.params = task, params
        self.report, self.completed = FakeSignal(), FakeSignal()
        FakeWorker.last = self
    def isRunning(self):
        return False
    def start(self):
        pass


@unittest.skipUnless(QApplication is not None and os.getenv("QT_QPA_PLATFORM") == "offscreen",
                     "Solo Qt6 offscreen")
class FadeQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_qt_controls_preview_and_selected_segment(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "dummy.mp4"
            # The test injects decoded thumbnails below; avoid starting a real
            # asynchronous decoder for this deliberately invalid video fixture.
            path.write_bytes(b"dummy")
            win = studio_qt.StudioWindow()
            win.use_video(str(path))
            self.assertTrue(win.fade_in.isChecked())
            self.assertTrue(win.fade_out.isChecked())
            self.assertTrue(win.fade_audio.isChecked())
            self.assertEqual(win.fade_duration.value(), .6)
            self.assertEqual(win.fade_in_type.currentData(), "fade")
            win.fade_in_type.setCurrentIndex(win.fade_in_type.findData("wipe_y"))
            win.fade_out_type.setCurrentIndex(win.fade_out_type.findData("iris"))
            win._timeline_loaded(str(path), 8.0, 30.0, [QImage(32,32,QImage.Format_RGB32)]*8)
            win.timeline.set_range(2.0, 6.0)
            with (patch.object(studio_qt.mm, "is_ready", return_value=True),
                  patch.object(studio_qt, "StudioWorker", FakeWorker)):
                win.fade_preview_in.click()
                self.assertEqual(FakeWorker.last.task, "preview_bg")
                self.assertAlmostEqual(FakeWorker.last.params["start_time"], 2.0)
                self.assertAlmostEqual(FakeWorker.last.params["end_time"], 6.0)
                self.assertAlmostEqual(FakeWorker.last.params["at"], 2.3, delta=.05)
                self.assertTrue(FakeWorker.last.params["fade_audio"])
                self.assertEqual(FakeWorker.last.params["transition_in"], "wipe_y")
                win.run_job("export_bg")
                self.assertEqual(FakeWorker.last.params["fade_duration"], 0.6)
                self.assertTrue(FakeWorker.last.params["fade_in"])
                self.assertTrue(FakeWorker.last.params["fade_out"])
                self.assertEqual(FakeWorker.last.params["transition_out"], "iris")
                self.assertTrue(FakeWorker.last.params["protect_audio_peaks"])
                self.assertEqual(FakeWorker.last.params["audio_gain_db"], 0.0)
                self.assertEqual(FakeWorker.last.params["model"], "birefnet-general")
                self.assertTrue(FakeWorker.last.params["fade_audio"])
                self.assertAlmostEqual(FakeWorker.last.params["start_time"], 2.0)
                self.assertAlmostEqual(FakeWorker.last.params["end_time"], 6.0)
                win._enable_actions(True)  # termina la exportación simulada
                win.fade_preview_out.click()
                self.assertEqual(FakeWorker.last.task, "preview_bg")
                self.assertAlmostEqual(FakeWorker.last.params["at"], 5.7, delta=.05)
                win._enable_actions(True)
                win.bg_model.setCurrentText("isnet-anime")
                win.run_job("export_bg")
                self.assertEqual(FakeWorker.last.params["model"], "isnet-anime")
            win.close()


if __name__ == "__main__":
    unittest.main()
