"""Small real VP9/Opus integration fixture; no AI model or GPU required."""
import errno
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import imageio_ffmpeg
import numpy as np
import app
from studio_review import prepare_playback
from studio_webm_gate import verify_tail
from upscale_video import media_info


class RealWebmTests(unittest.TestCase):
    def test_export_retries_after_cancel_and_full_disk_without_replacing_files(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(app, "STOP", threading.Event()):
            src = Path(folder) / "entrada.mp4"
            subprocess.run(
                [app.ffmpeg_binary(), "-loglevel", "error", "-f", "lavfi", "-i",
                 "testsrc2=size=64x64:rate=10:duration=1", "-f", "lavfi", "-i",
                 "sine=frequency=440:duration=1", "-c:v", "libx264", "-c:a", "aac", str(src)],
                capture_output=True, check=True, timeout=30)
            original = src.read_bytes()
            existing = app.unique_output_path(src)
            existing.write_bytes(b"previous export")
            foreign_partial = existing.with_suffix(".incompleto.webm")
            foreign_partial.write_bytes(b"other job")
            taken_during_export = app.unique_output_path(src)

            def cutout(rgb, *args, **kwargs):
                rgba = np.empty((*rgb.shape[:2], 4), dtype=np.uint8)
                rgba[:, :, :3] = rgb
                rgba[:, :, 3] = 255
                rgba[:, :32, 3] = 0
                return rgba

            def cancel(message):
                if message.startswith("PROGRESO"):
                    app.STOP.set()

            def export(report=lambda _: None):
                return app.make_webm(str(src), "isnet-anime", "Original", 10, 0, report=report, backend="cpu")

            with (patch.object(app.preview_sessions, "checkout_export", return_value=(object(), None)) as checkout,
                  patch.object(app.preview_sessions, "finish_export"),
                  patch.object(app, "process_frame", side_effect=cutout)):
                with patch("app.shutil.disk_usage") as usage:
                    usage.return_value.free = 0
                    with self.assertRaisesRegex(RuntimeError, "Espacio insuficiente"):
                        export()
                    checkout.assert_not_called()
                with self.assertRaises(InterruptedError):
                    export(cancel)
                app.STOP.clear()
                self.assertFalse(taken_during_export.exists())
                self.assertEqual(list(src.parent.glob("*incompleto.webm")), [foreign_partial])
                with patch("studio_frame_io.write_rgba", side_effect=OSError(errno.ENOSPC, "disk full")):
                    with self.assertRaisesRegex(RuntimeError, "Espacio insuficiente"):
                        export()
                self.assertFalse(taken_during_export.exists())
                self.assertEqual(list(src.parent.glob("*incompleto.webm")), [foreign_partial])

                def concurrent_result(message):
                    if message.startswith("Validando canal alfa"):
                        taken_during_export.write_bytes(b"concurrent export")

                result = export(concurrent_result)

            self.assertEqual(result.name, "entrada_SIN_FONDO (3).webm")
            app.verify_export(result, 64, 64)
            self.assertTrue(media_info(result)["audio"])
            self.assertEqual(src.read_bytes(), original)
            self.assertEqual(existing.read_bytes(), b"previous export")
            self.assertEqual(taken_during_export.read_bytes(), b"concurrent export")
            self.assertEqual(list(src.parent.glob("*incompleto.webm")), [foreign_partial])
            self.assertEqual(foreign_partial.read_bytes(), b"other job")

    def test_real_alpha_audio_and_tail(self):
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        w = h = 32
        fps = 10
        frames = 20
        row = bytes([200, 40, 30, 0]) * 16 + bytes([200, 40, 30, 255]) * 16
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "alpha.webm"
            subprocess.run(
                [ff, "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "rawvideo", "-pix_fmt", "rgba", "-s", "32x32",
                 "-r", str(fps), "-i", "pipe:0",
                 "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                 "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libvpx-vp9",
                 "-pix_fmt", "yuva420p", "-auto-alt-ref", "0",
                 "-c:a", "libopus", "-t", "2", str(path)],
                input=row * h * frames, capture_output=True, check=True, timeout=60)
            verify_tail(ff, path, w, h, frames, fps)
            decoded = subprocess.run(
                [ff, "-hide_banner", "-loglevel", "error", "-c:v", "libvpx-vp9",
                 "-i", str(path), "-map", "0:v:0", "-frames:v", "1",
                 "-pix_fmt", "rgba", "-f", "rawvideo", "pipe:1"],
                capture_output=True, check=True, timeout=30).stdout
            self.assertEqual(len(decoded), w * h * 4)
            self.assertLess(decoded[(16 * w + 4) * 4 + 3], 16)
            self.assertGreater(decoded[(16 * w + 28) * 4 + 3], 239)
            audio = subprocess.run(
                [ff, "-hide_banner", "-loglevel", "error", "-i", str(path),
                 "-map", "0:a:0", "-ac", "1", "-ar", "48000",
                 "-f", "s16le", "pipe:1"],
                capture_output=True, check=True, timeout=30).stdout
            self.assertGreater(len(audio), 48000 * 2 * 1.9)
            self.assertLess(len(audio), 48000 * 2 * 2.1)
            self.assertTrue(any(audio))

    def test_playback_uses_real_alpha_and_keeps_audio(self):
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        row = bytes([200, 40, 30, 0]) * 16 + bytes([200, 40, 30, 255]) * 16
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "alpha.webm"
            subprocess.run(
                [ff, "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
                 "-s", "32x32", "-r", "10", "-i", "pipe:0", "-f", "lavfi",
                 "-i", "sine=frequency=440:sample_rate=48000", "-c:v", "libvpx-vp9",
                 "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", "-c:a", "libopus", "-t", "1", str(source)],
                input=row * 32 * 10, capture_output=True, check=True, timeout=30)
            original = source.read_bytes()
            colors = {}
            for background in ("Negro", "Blanco"):
                output = Path(folder) / f"{background}.mp4"
                prepare_playback(source, output, background, threading.Event())
                meta = media_info(output)
                self.assertEqual((meta["width"], meta["height"], meta["fps"]), (32, 32, 10))
                self.assertTrue(meta["audio"])
                self.assertAlmostEqual(meta["duration"], 1, delta=0.1)
                frame = subprocess.run(
                    [ff, "-loglevel", "error", "-i", str(output), "-frames:v", "1", "-pix_fmt", "rgb24",
                     "-f", "rawvideo", "pipe:1"], capture_output=True, check=True, timeout=30).stdout
                colors[background] = frame[(16 * 32 + 4) * 3:(16 * 32 + 4) * 3 + 3]
                self.assertGreater(frame[(16 * 32 + 28) * 3], 170)
            self.assertLess(max(colors["Negro"]), 15)
            self.assertGreater(min(colors["Blanco"]), 235)
            self.assertEqual(source.read_bytes(), original)
            stop = threading.Event()
            stop.set()
            cancelled = Path(folder) / "cancelled.mp4"
            with self.assertRaises(InterruptedError):
                prepare_playback(source, cancelled, "Negro", stop)
            self.assertFalse(cancelled.exists())
