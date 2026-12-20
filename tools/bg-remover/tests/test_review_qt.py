"""Comprobación de la UI Qt6 tras recibir resultado y diagnóstico alfa."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

try:
    from PySide6.QtWidgets import QApplication
    from PIL import Image
    from studio_qt import StudioWindow
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None or os.environ.get("QT_QPA_PLATFORM") != "offscreen",
                 "Prueba GUI solo en runner Qt6 offscreen")
class QtReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_export_log_loads_preview_alpha_and_open_button(self):
        with tempfile.TemporaryDirectory(prefix="mr-kimbo-qt-review-") as tmp:
            folder = Path(tmp)
            pic = folder / "review.png"
            Image.new("RGB", (400, 210), (45, 80, 140)).save(pic)
            video_file = folder / "output.webm"
            video_file.write_bytes(b"mock output path, not real video")
            window = StudioWindow()
            window.show()
            self.application.processEvents()
            try:
                self.assertEqual(window.transparency_status, "SIN VIDEO")
                self.assertFalse(window.open_output.isEnabled())
                self.assertFalse(window.play_export.isEnabled())
                window._on_log("RESULTADO DEL VIDEO: " + str(video_file))
                self.assertTrue(window.open_output.isEnabled())
                self.assertEqual(window.last_output, video_file)
                self.assertEqual(window.transparency_status, "EN REVISIÓN")
                window._on_log("ALFA REAL EN VIDEO: 3/3 muestras contienen transparencia.")
                self.assertEqual(window.transparency_status, "DETECTADA")
                window._on_log("AVISO: el video se exportó, pero no se pudo mostrar la revisión.")
                self.assertEqual(window.transparency_status, "DETECTADA")
                window._on_log("ALFA REAL EN VIDEO: 3/3 muestras contienen transparencia.")
                self.assertIn("3/3", window.audit.text())
                window._on_log("COMPARACIÓN ANTES/DESPUÉS: " + str(pic))
                self.assertIsNotNone(window.last_image)
                self.assertFalse(window.last_image.isNull())
                self.assertTrue(window.preview.pixmap() is not None)
                window._complete(True, "OK")
                self.assertEqual(window.progress.value(), 100)
                self.assertTrue(window.play_export.isEnabled())
                with patch("studio_qt.WebMPlaybackDialog") as dialog:
                    window.play_export.click()
                    dialog.assert_called_once_with(video_file, window.play_volume.value(), window)
                    dialog.return_value.exec.assert_called_once()
                window._enable_actions(False)
                window._complete(False, "Cancelado")
                self.assertTrue(window.open_output.isEnabled())
                self.assertTrue(window.play_export.isEnabled())
                self.assertEqual(window.last_output, video_file)
                window._on_log("RESULTADO DEL VIDEO: " + str(video_file))
                window._on_log("AVISO: revisión posterior cancelada; video exportado intacto.")
                self.assertEqual(window.transparency_status, "SIN REVISAR")
                window._on_log("ALFA REAL EN VIDEO: 0/3 muestras contienen transparencia.")
                self.assertEqual(window.transparency_status, "NO DETECTADA")
                window._on_log("SALIDA OPACA: el archivo MP4 no declara un canal alfa.")
                self.assertEqual(window.transparency_status, "SALIDA OPACA")
            finally:
                window.close()

    def test_imported_webm_can_be_reviewed_without_an_export_job(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "previous.webm"
            path.touch()
            window = StudioWindow()
            try:
                with patch.object(window, "_load_timeline"):
                    window.use_video(str(path))
                self.assertTrue(window.play_export.isEnabled())
                self.assertEqual(window.transparency_status, "SIN REVISAR")
                self.assertEqual(window._webm_for_review(), path)
            finally:
                window.close()


if __name__ == "__main__":
    unittest.main()
