"""Prueba de cableado Qt6 -> motor RTX/CPU sin procesar contenido privado."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

try:
    from PySide6.QtWidgets import QApplication
    import studio_qt
except ImportError:
    QApplication = None


class _Signal:
    def connect(self, callback):
        self.callback = callback


class _FakeWorker:
    last = None

    def __init__(self, task, params, parent=None):
        self.task = task
        self.params = params
        self.report = _Signal()
        self.completed = _Signal()
        _FakeWorker.last = self

    def isRunning(self):
        return False

    def start(self):
        pass


@unittest.skipUnless(QApplication is not None and os.environ.get("QT_QPA_PLATFORM") == "offscreen",
                     "Solo se evalúa en el runner Qt6 sin pantalla.")
class MatteQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_200_and_400_percent_zoom_keep_full_image_scrollable(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "preview.png"
            Image.new("RGB", (480, 240), (20, 130, 170)).save(file)
            window = studio_qt.StudioWindow()
            window.show()
            self.app.processEvents()
            try:
                window.load_comparison(file)
                window.preview_zoom.setCurrentText("200%")
                self.app.processEvents()
                self.assertEqual(window.preview.pixmap().width(), 960)
                self.assertEqual(window.preview.pixmap().height(), 480)
                window.preview_zoom.setCurrentText("400%")
                self.app.processEvents()
                self.assertEqual(window.preview.pixmap().width(), 1920)
                self.assertGreater(window.preview_area.horizontalScrollBar().maximum(), 0)
                window.preview_zoom.setCurrentText("Ajustar a ventana")
                self.app.processEvents()
                self.assertLessEqual(window.preview.pixmap().width(),
                                     window.preview_area.viewport().width())
            finally:
                window.close()

    def test_matte_settings_reach_both_preview_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "video_de_prueba.mp4"
            source.write_bytes(b"fake file, no inference")
            window = studio_qt.StudioWindow()
            window.use_video(str(source))
            window.bg_feather.setCurrentIndex(2)
            window.bg_dehalo.setCurrentIndex(1)
            window.bg_temporal.setCurrentIndex(0)

            with patch.object(studio_qt.mm, "is_ready", return_value=True), \
                 patch.object(studio_qt, "StudioWorker", _FakeWorker):
                window.run_job("preview_bg")
                self.assertEqual(_FakeWorker.last.task, "preview_bg")
                self.assertEqual(_FakeWorker.last.params["feather"], 2)
                self.assertEqual(_FakeWorker.last.params["dehalo"], 1)
                self.assertEqual(_FakeWorker.last.params["temporal"], 0)
                self.assertEqual(_FakeWorker.last.params["at"], 4.5)
                window.run_job("export_bg")
                self.assertEqual(_FakeWorker.last.task, "export_bg")
                self.assertEqual(_FakeWorker.last.params["feather"], 2)
                self.assertEqual(_FakeWorker.last.params["dehalo"], 1)
                self.assertEqual(_FakeWorker.last.params["temporal"], 0)
                self.assertEqual(_FakeWorker.last.params["fps"], 30)
            window.close()


if __name__ == "__main__":
    unittest.main()
