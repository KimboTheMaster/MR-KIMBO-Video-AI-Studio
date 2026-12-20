"""Pruebas de upscaling sin GPU física: se simula la superresolución y se valida FFmpeg."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import upscale_video as up


def fake_ai(input_dir, output_dir, scale, model, stop=None, report=print):
    """En pruebas CI reemplaza la IA por resize bicúbico, sin afirmar calidad IA."""
    for file in sorted(Path(input_dir).glob("*.png")):
        with Image.open(file) as original:
            original.resize(
                (original.width*scale, original.height*scale),
                Image.Resampling.BICUBIC
            ).save(Path(output_dir)/file.name)


def make_source(directory: Path, alpha: bool, codec="vp9") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    frames = directory/"frames"
    frames.mkdir()
    for i in range(4):
        if alpha:
            pixels = np.zeros((48, 64, 4), dtype=np.uint8)
            pixels[:, :, :3] = (120, 10, 30)  # Colores ocultos que NO deben sangrar.
            pixels[10:36, 15+i:42+i, :3] = (10, 200, 80)
            pixels[10:36, 15+i:42+i, 3] = 255
            pic = Image.fromarray(pixels, "RGBA")
        else:
            pixels = np.zeros((48, 64, 3), dtype=np.uint8)
            pixels[:, :, :] = (30, 40, 80)
            pixels[10:36, 15+i:42+i, :] = (10, 200, 80)
            pic = Image.fromarray(pixels, "RGB")
        pic.save(frames/f"{i+1:08d}.png")
    path = directory/("with_alpha_" + codec + ".webm" if alpha else "normal.mp4")
    cmd = [
        up.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
        "-framerate", "12", "-start_number", "1", "-i", str(frames/"%08d.png"),
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=0.333",
        "-map", "0:v:0", "-map", "1:a:0", "-shortest",
    ]
    if alpha:
        encoder = {"vp8": "libvpx", "vp9": "libvpx-vp9"}[codec]
        cmd += ["-c:v", encoder, "-pix_fmt", "yuva420p",
                "-auto-alt-ref", "0", "-metadata:s:v:0", "alpha_mode=1",
                "-c:a", "libopus"]
    else:
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]
    cmd += [str(path)]
    p = subprocess.run(cmd, capture_output=True, timeout=40, **up.hidden())
    if p.returncode:
        raise RuntimeError(p.stderr.decode("utf-8", "replace"))
    return path


class UpscaleTests(unittest.TestCase):
    def test_models_and_limits(self):
        p = Path("test.webm")
        info = {"width": 640, "height": 360}
        with patch.object(Path, "is_file", return_value=True):
            self.assertEqual(up.validate_request(p, 2, "realesr-animevideov3", info), (1280, 720))
            with self.assertRaisesRegex(RuntimeError, "excede"):
                up.validate_request(p, 4, "realesr-animevideov3", {"width": 1920, "height": 1080})
            with self.assertRaises(ValueError):
                up.validate_request(p, 2, "fake-model", info)

    def test_alfa_outside_color_cleaned(self):
        pixels = np.zeros((8, 8, 4), np.uint8)
        pixels[:, :, :3] = (255, 0, 0)
        pixels[3:5, 3:5, :3] = (20, 100, 180)
        pixels[3:5, 3:5, 3] = 255
        result = up.fill_transparent_rgb(Image.fromarray(pixels, "RGBA"))
        self.assertEqual(result.getpixel((0, 0)), (20, 100, 180))
        self.assertEqual(result.getpixel((4, 4)), (20, 100, 180))

    def test_fidelity_combines_the_ai_frame_with_the_same_size_reference(self):
        source = Image.new("RGB", (12, 9), (100, 80, 10))
        generated = Image.new("RGB", (12, 9), (200, 120, 50))
        result = up.blend_frame(source, generated, up.strength_for("fidelity"))
        self.assertEqual(result.getpixel((6, 4)), (135, 94, 24))

    def test_lanczos_export_can_run_without_the_vulkan_engine(self):
        with tempfile.TemporaryDirectory(prefix="mk-upscale-lanczos-") as tmp:
            source = make_source(Path(tmp), alpha=True)
            with patch.object(up, "engine_exe") as engine, patch.object(up, "real_esrgan") as model, \
                 patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
                result = up.improve(str(source), mode="lanczos", model="realesrgan-x4plus",
                                    scale=2, stop=threading.Event(), report=lambda _: None)
            engine.assert_not_called()
            model.assert_not_called()
            decoded = up.verify_video(result, True, 128, 96)
            self.assertTrue(decoded["audio"])
            self.assertTrue(decoded["alpha"])

    def test_webm_alpha_music_survives_upscale(self):
        with tempfile.TemporaryDirectory(prefix="mk-upscale-test-") as tmp:
            src = make_source(Path(tmp), alpha=True)
            original = up.media_info(src)
            self.assertTrue(original["alpha"], "El video de prueba debe tener canal alfa")
            with patch.object(up, "engine_exe", return_value=Path("fake.exe")), \
                 patch.object(up, "real_esrgan", side_effect=fake_ai), \
                 patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
                out = up.improve(str(src), scale=2, fps=12, stop=threading.Event(),
                                 report=lambda _: None)
            self.assertTrue(out.is_file())
            result = up.verify_video(out, True, 128, 96)
            self.assertTrue(result["alpha"])
            self.assertTrue(result["audio"])
            # Leer alfa realmente con libvpx: los decodificadores VP9 genéricos pueden descartarlo.
            p = subprocess.run([up.ffmpeg(), "-hide_banner", "-loglevel", "error",
                "-c:v", "libvpx-vp9", "-i", str(out), "-frames:v", "1",
                "-pix_fmt", "rgba", "-f", "rawvideo", "pipe:1"],
                capture_output=True, timeout=40, **up.hidden())
            self.assertEqual(p.returncode, 0)
            pixels = np.frombuffer(p.stdout, dtype=np.uint8).reshape(96, 128, 4)
            self.assertLess(int(pixels[0, 0, 3]), 10)
            self.assertGreater(int(pixels[46, 50, 3]), 240)

    def test_webm_vp8_alpha_music_survives_upscale(self):
        # Reproduce el error reportado: fuente transparente VP8 enviada a libvpx-vp9.
        # Debe usar libvpx (VP8), no forzar libvpx-vp9.
        with tempfile.TemporaryDirectory(prefix="mk-vp8-alpha-") as tmp:
            src = make_source(Path(tmp), alpha=True, codec="vp8")
            info = up.media_info(src)
            self.assertEqual(info["codec"], "vp8")
            self.assertTrue(info["alpha"])
            with patch.object(up, "engine_exe", return_value=Path("fake.exe")), \
                 patch.object(up, "real_esrgan", side_effect=fake_ai), \
                 patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
                output = up.improve(str(src), scale=2, fps=12,
                                    stop=threading.Event(), report=lambda _: None)
            result = up.verify_video(output, True, 128, 96)
            self.assertTrue(result["alpha"])
            self.assertTrue(result["audio"])
            self.assertEqual(result["codec"], "vp9")

    def test_vp8_uses_libvpx_not_libvpx_vp9(self):
        with tempfile.TemporaryDirectory(prefix="mk-vp8-preview-") as tmp:
            src = make_source(Path(tmp), alpha=True, codec="vp8")
            info = up.media_info(src)
            frames_folder = Path(tmp)/"extract"
            frames_folder.mkdir()
            frames = up.extract_frames(src, frames_folder, info, info["fps"],
                                       stop=threading.Event(), report=lambda _: None)
            # FFmpeg -shortest puede recortar el último cuadro por la duración del audio.
            self.assertGreaterEqual(len(frames), 3)
            with Image.open(frames[0]) as image:
                self.assertEqual(image.mode, "RGBA")

    def test_regular_mp4_music_survives_upscale(self):
        with tempfile.TemporaryDirectory(prefix="mk-upscale-test-") as tmp:
            src = make_source(Path(tmp), alpha=False)
            with patch.object(up, "engine_exe", return_value=Path("fake.exe")), \
                 patch.object(up, "real_esrgan", side_effect=fake_ai), \
                 patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
                out = up.improve(str(src), scale=2, fps=12, stop=threading.Event(),
                                 report=lambda _: None)
            self.assertEqual(out.suffix, ".mp4")
            result = up.verify_video(out, False, 128, 96)
            self.assertFalse(result["alpha"])
            self.assertTrue(result["audio"])

    def test_preview_does_not_replace_video_if_viewer_cannot_open(self):
        with tempfile.TemporaryDirectory(prefix="mk-upscale-test-") as tmp:
            src = make_source(Path(tmp), alpha=False)
            reports = []
            with patch.object(up, "engine_exe", return_value=Path("fake.exe")), \
                 patch.object(up, "real_esrgan", side_effect=fake_ai), \
                 patch.object(os, "startfile", create=True, side_effect=PermissionError("visor no disponible")) as viewer, \
                 patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
                out = up.improve(str(src), scale=2, preview_at=0.1,
                                 stop=threading.Event(), report=reports.append)
            self.assertEqual(out.suffix, ".png")
            with Image.open(out) as img:
                self.assertEqual(img.size, (128, 96))
            self.assertTrue(src.is_file())
            if sys.platform == "win32":
                self.assertEqual(viewer.call_count, 1)
                self.assertTrue(Path(viewer.call_args.args[0]).is_file())
                self.assertTrue(any(line.startswith("No se pudo abrir el visor") for line in reports))


if __name__ == "__main__":
    unittest.main()
