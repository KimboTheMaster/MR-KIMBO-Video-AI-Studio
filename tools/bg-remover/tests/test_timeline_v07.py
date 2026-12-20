"""IN/OUT timeline v0.7: Qt offscreen, rangos, WebM alfa, audio y recortes IA."""
from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from test_upscale_video import make_source, fake_ai

import app as bg
import studio_timeline as clip
import studio_alpha_restore as alpha
import upscale_video as up
import studio_review as review


class IntervalTests(unittest.TestCase):
    def test_clip_range_timing_and_format(self):
        self.assertEqual(clip.interval(22.0, 3.5, 9.0), (3.5, 9.0))
        self.assertEqual(clip.interval(22.0), (0.0, 22.0))
        self.assertEqual(clip.timecode(65.042), "00:01:05.042")

    def test_reject_bad_or_too_short_intervals(self):
        for start, end in ((1, 1), (4, 1), (-1, 2), (1, 31),
                           (float("nan"), 5), (1, float("inf"))):
            with self.assertRaises(ValueError):
                clip.interval(20, start, end, fps=30)

    def test_output_filename_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "video.webm"
            file = clip.output_path(source, alpha=True)
            file.write_bytes(b"keep")
            other = clip.output_path(source, alpha=True)
            self.assertNotEqual(other, file)
            self.assertEqual(file.read_bytes(), b"keep")


class TimelineExportTests(unittest.TestCase):
    def setUp(self):
        clip.STOP.clear()
        alpha.STOP.clear()
        bg.STOP.clear()

    def tearDown(self):
        clip.STOP.clear()
        alpha.STOP.clear()
        bg.STOP.clear()

    def test_cut_transparent_vp8_vp9_keeps_music(self):
        for codec in ("vp8", "vp9"):
            with tempfile.TemporaryDirectory() as d:
                src = make_source(Path(d) / codec, alpha=True, codec=codec)
                original = src.read_bytes()
                new = clip.export_clip(str(src), .075, .265, report=lambda _: None)
                self.assertTrue(new.is_file())
                self.assertEqual(src.read_bytes(), original)
                info = up.media_info(new)
                self.assertEqual(info["codec"], "vp9")
                self.assertTrue(info["alpha"])
                self.assertTrue(info["audio"])
                self.assertLess(abs(info["duration"] - .190), .25)
                frame = review.extract_frame(new, info, .08)
                self.assertLess(frame.getchannel("A").getextrema()[0], 50)

    def test_cut_normal_mp4_keeps_sound(self):
        with tempfile.TemporaryDirectory() as d:
            src = make_source(Path(d), alpha=False)
            result = clip.export_clip(str(src), .08, .27, report=lambda _: None)
            meta = up.media_info(result)
            self.assertTrue(meta["audio"])
            self.assertFalse(meta["alpha"])
            self.assertEqual(result.suffix, ".mp4")

    def test_export_canceled_keeps_original(self):
        with tempfile.TemporaryDirectory() as d:
            src = make_source(Path(d), alpha=True)
            original = src.read_bytes()
            clip.STOP.set()
            with self.assertRaises(InterruptedError):
                clip.export_clip(str(src), .08, .27, report=lambda _: None)
            self.assertEqual(src.read_bytes(), original)
            self.assertEqual(list(src.parent.glob("*incompleto.webm")), [])

    def test_alpha_restoration_can_process_selected_range(self):
        with tempfile.TemporaryDirectory() as d:
            src = make_source(Path(d), alpha=True)
            result = alpha.export(str(src), fps=12,
                                  start_time=.0833, end_time=.25,
                                  report=lambda _: None)
            meta = up.media_info(result)
            self.assertTrue(meta["alpha"])
            self.assertTrue(meta["audio"])
            self.assertLess(meta["duration"], .31)

    def test_background_removal_selection(self):
        with tempfile.TemporaryDirectory() as d:
            src = make_source(Path(d), alpha=False)
            def fake_cut(rgb, session, border, previous=None, last_rgb=None, **_):
                a = np.full(rgb.shape[:2] + (4,), 255, dtype=np.uint8)
                a[:, :, :3] = rgb
                a[:5, :5, 3] = 0
                return a
            with patch.object(bg, "load_model", return_value=object()), \
                 patch.object(bg, "process_frame", side_effect=fake_cut):
                result = bg.make_webm(str(src), "isnet-anime", "Original", 12, 0,
                                      start_time=.0833, end_time=.25,
                                      report=lambda _: None)
            meta = up.media_info(result)
            self.assertTrue(meta["alpha"])
            self.assertTrue(meta["audio"])
            self.assertLess(meta["duration"], .32)

    def test_upscale_reads_only_selection_and_rejoins_audio(self):
        with tempfile.TemporaryDirectory() as d:
            src = make_source(Path(d), alpha=True)
            with patch.object(up, "engine_exe", return_value=Path("fake.exe")), \
                 patch.object(up, "real_esrgan", side_effect=fake_ai), \
                 patch.dict(os.environ, {"LOCALAPPDATA": d}):
                output = up.improve(str(src), scale=2, fps=12,
                                    start_time=.0833, end_time=.25,
                                    stop=threading.Event(), report=lambda _: None)
            meta = up.media_info(output)
            self.assertTrue(meta["alpha"])
            self.assertTrue(meta["audio"])
            self.assertLess(meta["duration"], .32)


try:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    import studio_qt
except ImportError:
    QApplication = None


class _Signal:
    def connect(self, _):
        pass


class _Worker:
    last = None
    def __init__(self, task, params, parent=None):
        self.task, self.params = task, params
        self.report, self.completed = _Signal(), _Signal()
        _Worker.last = self
    def isRunning(self):
        return False
    def start(self):
        pass


@unittest.skipUnless(QApplication is not None and os.environ.get("QT_QPA_PLATFORM") == "offscreen",
                     "Solo Qt6 offscreen.")
class TimelineQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_two_handles_and_playhead(self):
        widget = clip.FilmstripTimeline()
        widget.resize(820, 120)
        widget.show()
        self.app.processEvents()
        images = [QImage(64, 48, QImage.Format_RGB32) for _ in range(8)]
        widget.setup(20., 30., images)
        starts = []
        positions = []
        widget.rangeChanged.connect(lambda a,b: starts.append((a,b)))
        widget.positionChanged.connect(positions.append)
        x = int(widget._x(0.0))
        QTest.mousePress(widget, Qt.LeftButton, pos=QPoint(x, 42))
        QTest.mouseMove(widget, QPoint(round(widget._x(4.)), 42))
        QTest.mouseRelease(widget, Qt.LeftButton, pos=QPoint(round(widget._x(4.)), 42))
        self.assertGreater(widget.start, 3.0)
        self.assertLess(widget.start, widget.end)
        QTest.mouseClick(widget, Qt.LeftButton, pos=QPoint(round(widget._x(12.)), 40))
        self.assertTrue(positions)
        widget.close()

    def test_thumbnail_cache_lru_and_memory_bound(self):
        image = QImage(16, 16, QImage.Format_RGB32)
        image.fill(0xff123456)
        size = image.sizeInBytes()
        cache = clip.ThumbnailCache(max_bytes=2*size, max_entries=3)
        cache.put("a", image)
        cache.put("b", image)
        retrieved = cache.get("a")
        retrieved.fill(0)
        self.assertEqual(cache.get("a").pixel(0, 0), image.pixel(0, 0))
        cache.put("c", image)
        self.assertIsNone(cache.get("b"))
        self.assertIsNotNone(cache.get("a"))
        self.assertLessEqual(cache.bytes_used, 2*size)
        cache.put("large", QImage(128, 128, QImage.Format_RGB32))
        self.assertIsNone(cache.get("large"))
        cache.clear()
        self.assertEqual(cache.bytes_used, 0)

    def test_thumbnail_cache_source_change(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "clip.webm"
            src.write_bytes(b"one")
            first = clip.ThumbnailCache.source_key(src)
            src.write_bytes(b"changed length")
            self.assertNotEqual(first, clip.ThumbnailCache.source_key(src))

    def test_zoom_preserves_cursor_anchor_and_selection(self):
        widget = clip.FilmstripTimeline()
        widget.resize(820, 88)
        widget.setup(40., 30., [])
        widget.set_range(10., 30.)
        anchor = 20.
        before = widget._x(anchor)
        widget.set_zoom(4., anchor)
        self.assertAlmostEqual(widget._x(anchor), before)
        self.assertAlmostEqual(widget.visible_span, 10.)
        self.assertAlmostEqual(widget._time(before), anchor)
        self.assertEqual((widget.start, widget.end), (10., 30.))
        widget.pan(100.)
        self.assertAlmostEqual(widget.view_start, 30.)
        widget.pan(-100.)
        self.assertAlmostEqual(widget.view_start, 0.)
        widget.reset_view()
        self.assertEqual(widget.zoom, 1.)
        self.assertEqual(widget.view_start, 0.)
        widget.close()

    def test_zoom_limits_and_reset_on_import(self):
        widget = clip.FilmstripTimeline()
        widget.setup(10., 25., [])
        widget.set_zoom(100., 5.)
        self.assertEqual(widget.zoom, 16.)
        widget.set_zoom(.1)
        self.assertEqual(widget.zoom, 1.)
        widget.set_zoom(8., 5.)
        widget.setup(20., 30., [])
        self.assertEqual(widget.zoom, 1.)
        self.assertEqual(widget.view_start, 0.)
        self.assertEqual((widget.start, widget.end), (0., 20.))
        widget.close()

    def test_timeline_range_flows_to_export_operations(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "placeholder.mp4"
            src.write_bytes(b"dummy")
            win = studio_qt.StudioWindow()
            win.show()
            self.app.processEvents()
            try:
                win.use_video(str(src))
                img = QImage(64,48,QImage.Format_RGB32)
                win._timeline_loaded(str(src), 20.0, 30.0, [img]*8)
                win.timeline.set_range(3.0, 8.0)
                self.assertAlmostEqual(win.trim_in.value(), 3.0)
                self.assertAlmostEqual(win.trim_out.value(), 8.0)
                with patch.object(studio_qt, "StudioWorker", _Worker):
                    win.run_job("export_clip")
                    self.assertEqual(_Worker.last.params["start_time"], 3.0)
                    self.assertEqual(_Worker.last.params["end_time"], 8.0)
                    win.run_job("export_alpha")
                    self.assertEqual(_Worker.last.params["start_time"], 3.0)
                    self.assertEqual(_Worker.last.params["end_time"], 8.0)
                win._timeline_reset()
                self.assertAlmostEqual(win.timeline.start, 0)
                self.assertAlmostEqual(win.timeline.end, 20)
            finally:
                win.close()
            self.assertTrue(win.player.source().isEmpty())


if __name__ == "__main__":
    unittest.main()
