"""Pruebas de regresión sin videos privados ni descargas de modelos."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

import app


class ExportTests(unittest.TestCase):
    def test_dimensions_original_and_1080(self):
        self.assertEqual(app.dimensions(2304, 1440, "Original"), (2304, 1440))
        self.assertEqual(app.dimensions(2304, 1440, "1080"), (1728, 1080))

    def test_no_overwrite_existing_output(self):
        with tempfile.TemporaryDirectory(prefix="mr-kimbo-") as temp:
            source = Path(temp) / "video.mp4"
            source.write_bytes(b"fake source")
            first = app.unique_output_path(source)
            self.assertEqual(first.name, "video_SIN_FONDO.webm")
            first.write_bytes(b"keep this existing video")
            second = app.unique_output_path(source)
            self.assertNotEqual(first, second)
            self.assertEqual(first.read_bytes(), b"keep this existing video")

    def test_webm_vp9_with_real_alpha_and_audio(self):
        ff = app.ffmpeg_binary()
        with tempfile.TemporaryDirectory(prefix="mr-kimbo-test-") as temp:
            output = Path(temp) / "alfa_con_audio.webm"
            w, h, fps, total = 96, 96, 15, 9
            frames = []
            for n in range(total):
                rgba = np.zeros((h, w, 4), dtype=np.uint8)
                rgba[:, :, :3] = (18, 80, 40)
                x = 20 + n
                rgba[20:76, x:x+35, :3] = (225, 40, 20)
                rgba[20:76, x:x+35, 3] = 255
                frames.append(rgba.tobytes())
            encoder = subprocess.run(
                [ff, "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "rawvideo", "-pixel_format", "rgba", "-video_size",
                 f"{w}x{h}", "-framerate", str(fps), "-i", "pipe:0",
                 "-f", "lavfi", "-i", "sine=frequency=500:duration=1",
                 "-map", "0:v:0", "-map", "1:a:0",
                 "-c:v", "libvpx-vp9", "-crf", "22", "-b:v", "0",
                 "-pix_fmt", "yuva420p", "-auto-alt-ref", "0",
                 "-c:a", "libopus", "-b:a", "96k", "-shortest",
                 str(output)],
                input=b"".join(frames), capture_output=True,
                timeout=90, **app.hidden_process_options()
            )
            self.assertEqual(encoder.returncode, 0, encoder.stderr.decode("utf-8", "replace")[-2000:])
            self.assertGreater(output.stat().st_size, 2000)
            app.verify_export(output, w, h)
            probe = subprocess.run(
                [ff, "-hide_banner", "-i", str(output)],
                capture_output=True, timeout=30, **app.hidden_process_options()
            )
            self.assertIn(b"Audio: opus", probe.stderr)
            # Check actual transparency, not only container's alpha_mode metadata.
            decoder = subprocess.run(
                [ff, "-hide_banner", "-loglevel", "error", "-c:v", "libvpx-vp9",
                 "-i", str(output), "-frames:v", "1", "-f", "rawvideo",
                 "-pix_fmt", "rgba", "pipe:1"],
                capture_output=True, timeout=30, **app.hidden_process_options()
            )
            self.assertEqual(decoder.returncode, 0, decoder.stderr.decode("utf-8", "replace")[-1000:])
            a = np.frombuffer(decoder.stdout, dtype=np.uint8).reshape(h, w, 4)[:, :, 3]
            self.assertLess(int(a[2, 2]), 20)
            self.assertGreater(int(a[40, 40]), 230)


if __name__ == "__main__":
    unittest.main()
