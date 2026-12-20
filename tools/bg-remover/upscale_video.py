# -*- coding: utf-8 -*-
"""Upscaling local con Real-ESRGAN, Real-CUGAN y Lanczos. Exporta MP4 o WebM VP9 con alfa."""
from __future__ import annotations

import argparse
import uuid
import hashlib
from contextlib import contextmanager
from itertools import islice
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from PIL import Image
import studio_upscale_filters as filters
import studio_compare as comparison
from studio_process_guard import capture, ProcessGuard, reap_process

CUGAN = {"realcugan-se": -1, "realcugan-se-denoise": 3}
ANIME = "realesr-animevideov3"
PRESETS = {
    "Anime / MMD (video)": "realesr-animevideov3",
    "Real-CUGAN SE · Anime": "realcugan-se",
    "Real-CUGAN SE · Ruido alto": "realcugan-se-denoise",
    "Anime / ilustración": "realesrgan-x4plus-anime",
    "Videos reales / general": "realesrgan-x4plus",
}
MODES = {
    "mmd": ("MMD / Anime HD", 0.80),
    "fidelity": ("Fidelidad · IA suave", 0.35),
    "ai": ("Real-ESRGAN · IA completa", 1.0),
    "lanczos": ("Lanczos · sin IA", 0.0),
}
DEFAULT_MODE = "mmd"
TARGETS = (1080, 1440, 2160)
# H.264 CRF, VP9 CRF. Preserve the previous quality setting as the default.
QUALITY = {"Alta": (19, 26), "Compacta": (23, 32), "Máxima": (16, 21)}
SCALES = (2, 3, 4)
STOP = threading.Event()
MAX_OUTPUT_PIXELS = 3840 * 2160   # VRAM y procesamiento: máximo 4K UHD en beta


def hidden():
    if sys.platform != "win32":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = subprocess.SW_HIDE
    return {"startupinfo": si, "creationflags": subprocess.CREATE_NO_WINDOW}


def ffmpeg():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def engine_dir() -> Path:
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    return base / "upscale_engine"


def engine_exe() -> Path:
    path = engine_dir() / "realesrgan-ncnn-vulkan.exe"
    if not path.is_file():
        raise FileNotFoundError(
            "Falta el motor Real-ESRGAN Vulkan en la carpeta upscale_engine. "
            "Extrae el ZIP portable completo; no descargues ejecutables de sitios desconocidos."
        )
    if not (engine_dir() / "models").is_dir():
        raise FileNotFoundError("Falta la carpeta de modelos de upscaling en upscale_engine/models.")
    return path


def cugan_exe() -> Path:
    root = engine_dir() / "realcugan"
    for name, expected in (
        ("realcugan-ncnn-vulkan.exe", "af5a36b124c993c77d0e69e42f640cdc108060874ed060d34ceef66d52c77a9d"),
        ("vcomp140.dll", "54fe6b087528b33c2969143d811eb62f1bd49071d37de9db0745fc079764d698"),
    ):
        path = root / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Real-CUGAN ausente o modificado ({name}). Usa el portable completo.")
    return root / "realcugan-ncnn-vulkan.exe"


def media_info(source: Path, *, stop=None) -> dict:
    proc = capture([ffmpeg(), "-hide_banner", "-i", str(source)],
                   timeout=45, stop=stop, **hidden())
    txt = proc.stderr.decode("utf-8", "replace")
    dm = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", txt)
    vm = re.search(r"Video:.*?[, ](\d{2,5})x(\d{2,5})(?:[, \[])", txt)
    fps_m = re.search(r"Video:[^\n]*?\b(\d+(?:\.\d+)?) fps", txt)
    codec_m = re.search(r"Video:\s*([a-zA-Z0-9_]+)", txt)
    codec = codec_m.group(1).lower() if codec_m else "unknown"
    if not dm or not vm:
        raise RuntimeError("No pude leer video/duración. FFmpeg: " + txt[-1200:])
    fps = float(fps_m.group(1)) if fps_m else 30.0
    if fps < 1 or fps > 240:
        raise RuntimeError("FPS de origen no admitidos: " + str(fps))
    duration = int(dm.group(1))*3600 + int(dm.group(2))*60 + float(dm.group(3))
    is_webm = source.suffix.lower() == ".webm"
    has_alpha = is_webm and re.search(r"alpha_mode\s*:\s*1", txt, flags=re.I) is not None
    has_audio = bool(re.search(r"Stream #\d+:\d+(?:\[\w+\])?(?:\([^)]+\))?: Audio:", txt))
    return {
        "hdr": bool(re.search(r"Video:[^\n]*?(?:smpte2084|arib-std-b67|bt2020)", txt, re.I)),
        "width": int(vm.group(1)), "height": int(vm.group(2)),
        "fps": fps, "duration": duration, "alpha": has_alpha,
        "audio": has_audio, "codec": codec,
    }


def unique_output(source: Path, scale: int, alpha: bool, target=None) -> Path:
    tag = f"{target}p" if target else f"{scale}x"
    suffix = ".webm" if alpha else ".mp4"
    target = source.with_name(source.stem + f"_MEJORADO_{tag}" + suffix)
    for n in range(2, 10000):
        if not target.exists():
            return target
        target = source.with_name(source.stem + f"_MEJORADO_{tag}_{n}" + suffix)
    raise RuntimeError("Demasiados archivos de salida con este nombre.")


def strength_for(mode, intensity=None):
    if mode not in MODES:
        raise ValueError("Método de ampliación no admitido.")
    if intensity is None:
        return MODES[mode][1]
    if not isinstance(intensity, int) or not 0 <= intensity <= 100:
        raise ValueError("Intensidad IA fuera del rango de 0 a 100.")
    return intensity / 100


def output_size(width, height, scale, target=None):
    if scale not in SCALES or min(width, height) <= 0:
        raise ValueError("Escala o dimensiones no válidas.")
    if target is not None:
        if target not in TARGETS or target <= min(width, height):
            raise ValueError("Elige una resolución superior a la del original.")
        scale = target / min(width, height)
        if scale > 4:
            raise ValueError("La resolución elegida requiere más de 4×.")
    # 4:2:0 requires even dimensions, including for portrait videos.
    w, h = (2 * round(n * scale / 2) for n in (width, height))
    if w * h > MAX_OUTPUT_PIXELS or max(w, h) > 3840:
        raise RuntimeError(f"Salida {w}×{h} excede 4K UHD. Elige una resolución menor.")
    return w, h


def native_scale(model, scale, info, target=None):
    if model in ("realesrgan-x4plus-anime", "realesrgan-x4plus"):
        return 4
    if target is None:
        return scale
    return max(2, math.ceil(target / min(info["width"], info["height"])))


def validate_request(source: Path, scale: int, model: str, info: dict, *, mode=DEFAULT_MODE,
                     target=None, intensity=None):
    if not source.is_file():
        raise FileNotFoundError(str(source))
    if info.get("hdr"):
        raise ValueError("Este escalador SDR aún no convierte HDR ni BT.2020 a BT.709.")
    if model not in PRESETS.values():
        raise ValueError("Modelo de ampliación no admitido.")
    strength = strength_for(mode, intensity)
    size = output_size(info["width"], info["height"], scale, target)
    native = native_scale(model, scale, info, target)
    if strength and info["width"] * info["height"] * native ** 2 > 16 * 1024 ** 2:
        raise RuntimeError("El modelo requiere un intermedio demasiado grande. Elige Anime / MMD o Real-CUGAN.")
    return size


def _run(cmd, stop=STOP, progress=None, cwd=None, timeout=None):
    """Ejecutar y cancelar procesos locales. Nunca mostrar ventanas CMD."""
    # Evitar deadlock: FFmpeg puede producir más de 64 KiB de logs antes de terminar.
    with tempfile.TemporaryFile(mode="w+b") as errors:
        proc = subprocess.Popen(
            [str(s) for s in cmd], cwd=cwd, stdout=subprocess.DEVNULL,
            stderr=errors, **hidden(),
        )
        try:
            started = time.monotonic()
            while proc.poll() is None:
                if stop.is_set():
                    proc.kill()
                    proc.wait(timeout=10)
                    raise InterruptedError("Proceso cancelado.")
                if timeout and time.monotonic()-started > timeout:
                    proc.kill()
                    proc.wait(timeout=10)
                    raise TimeoutError("Proceso excedió el límite de ejecución.")
                time.sleep(0.15)
            if proc.returncode != 0:
                errors.seek(max(0, errors.tell()-2800))
                message = errors.read().decode("utf-8", "replace")
                raise RuntimeError("Proceso terminó con error: " + message)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


@contextmanager
def _pipe(cmd, stop, *, writing=False):
    """Reap both ends on cancellation, including blocked reads and writes."""
    guard = ProcessGuard(stop)
    guard.check()
    with tempfile.TemporaryFile(mode="w+b") as errors:
        proc = subprocess.Popen(cmd, stderr=errors, **hidden(),
                                stdin=subprocess.PIPE if writing else subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL if writing else subprocess.PIPE)
        stream = proc.stdin if writing else proc.stdout
        guard.start(proc)
        try:
            try:
                yield stream
                stream.close()
            except BrokenPipeError:
                guard.check()
                if not writing:
                    raise
            code = proc.wait(timeout=180)
            guard.check()
            if code:
                errors.seek(max(0, errors.tell() - 1600))
                raise RuntimeError("FFmpeg falló. " + errors.read().decode("utf8", "replace"))
        finally:
            guard.close()
            reap_process(proc)
            if not stream.closed:
                try:
                    stream.close()
                except BrokenPipeError:
                    pass


@contextmanager
def decoded(source, info, fps, stop, report, preview_at=None, clip_start=None,
            clip_duration=None, temporal=False):
    cmd = [ffmpeg(), "-hide_banner", "-loglevel", "error", "-xerror"]
    start = clip_start or 0.0
    count = 1
    if preview_at is not None:
        start = preview_at
        if temporal and preview_at - (clip_start or 0.0) >= 1 / fps:
            start -= 1 / fps
            count = 2
    if start:
        cmd += ["-ss", f"{start:.8f}"]
    if info["alpha"]:
        codec = info.get("codec", "unknown")
        decoder = {"vp8": "libvpx", "vp9": "libvpx-vp9"}.get(codec)
        if not decoder:
            raise RuntimeError(f"WebM con transparencia y códec {codec} no admitido.")
        report(f"Decodificando alfa {codec.upper()} con {decoder}.")
        cmd += ["-c:v", decoder]
    cmd += ["-i", str(source), "-map", "0:v:0"]
    if preview_at is not None:
        cmd += ["-frames:v", str(count)]
    elif clip_duration is not None:
        cmd += ["-t", f"{clip_duration:.8f}"]
    size = info["width"], info["height"]
    mode = "RGBA" if info["alpha"] else "RGB"
    cmd += ["-vf", f"fps={fps:.9g}", "-pix_fmt", "rgba" if info["alpha"] else "rgb24",
            "-f", "rawvideo", "pipe:1"]
    length = size[0] * size[1] * len(mode)
    with _pipe(cmd, stop) as stream:
        def read():
            while True:
                block = stream.read(length)
                if stop.is_set():
                    raise InterruptedError("Proceso cancelado.")
                if not block:
                    return
                if len(block) != length:
                    raise RuntimeError("Fotograma incompleto en la decodificación.")
                yield Image.frombytes(mode, size, block)
        yield read()


def extract_frames(source, raw_dir, info, fps, stop=STOP, report=print, preview_at=None,
                   clip_start=None, clip_duration=None):
    """PNG extraction for callers needing frames on disk."""
    paths = []
    with decoded(source, info, fps, stop, report, preview_at, clip_start, clip_duration) as frames:
        for index, picture in enumerate(frames, 1):
            path = raw_dir / f"{index:08d}.png"
            picture.save(path)
            paths.append(path)
    if not paths:
        raise RuntimeError("FFmpeg no extrajo fotogramas.")
    return paths


def fill_transparent_rgb(image: Image.Image) -> Image.Image:
    """Evitar bleed oscuro en bordes: repetir el color del píxel opaco más cercano."""
    import numpy as np
    from scipy.ndimage import distance_transform_edt
    rgba = np.array(image.convert("RGBA"))
    rgb, a = rgba[:, :, :3].copy(), rgba[:, :, 3]
    visible = a >= 8
    if not visible.any():
        rgb[:] = 0
    elif (~visible).any():
        # El color externo a la máscara se rellena SIN copiar el fondo difuminado.
        positions = distance_transform_edt(~visible, return_distances=False, return_indices=True)
        rgb[~visible] = rgb[positions[0][~visible], positions[1][~visible]]
    return Image.fromarray(rgb, "RGB")


def real_esrgan(input_dir: Path, enhanced_dir: Path, scale: int, model: str,
                stop=STOP, report=print):
    if model in CUGAN:
        exe = cugan_exe()
        variant = "conservative" if CUGAN[model] == -1 else "denoise3x"
        for ext in ("param", "bin"):
            if not (exe.parent / "models-se" / f"up{scale}x-{variant}.{ext}").is_file():
                raise FileNotFoundError("Faltan los modelos SE de Real-CUGAN.")
        opts = ["-n", str(CUGAN[model]), "-m", "models-se"]
    else:
        exe = engine_exe()
        opts = ["-n", model, "-m", "models"]
    cmd = [exe, "-i", input_dir, "-o", enhanced_dir, "-s", str(scale), *opts, "-f", "png"]
    _run(cmd, stop=stop, cwd=exe.parent)


def blend_frame(reference, generated, strength):
    if not strength:
        return reference
    if generated.size != reference.size:
        generated = generated.resize(reference.size, Image.Resampling.LANCZOS)
    return generated if strength == 1 else Image.blend(reference, generated, strength)


def process_batches(frames, root, size, native, model, strength, stop, report, *,
                    cleanup, sharpness, temporal, total, preview=False):
    """Keep only the current batch on disk. Temporal state also crosses batches."""
    history = filters.TemporalDetail() if temporal and strength else None
    done = 0
    while True:
        if stop.is_set():
            raise InterruptedError("Proceso cancelado.")
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            folder = Path(tmp)
            inputs, enhanced = folder / "input", folder / "enhanced"
            inputs.mkdir()
            enhanced.mkdir()
            items = []
            # Bound raw RGB memory and avoid writing PNGs in Lanczos-only mode.
            for pic in islice(frames, 24 if strength else 1):
                alpha = pic.getchannel("A") if pic.mode == "RGBA" else None
                rgb = fill_transparent_rgb(pic) if alpha is not None else pic
                path = inputs / f"{len(items)+1:08d}.png"
                cleaned = filters.clean_compression(rgb) if cleanup else rgb
                if strength:
                    cleaned.save(path, compress_level=1)
                items.append((path, rgb if preview else None, cleaned, alpha))
                if len(items) * pic.width * pic.height >= 24 * 1024 ** 2:
                    break
            if not items:
                return
            if strength:
                real_esrgan(inputs, enhanced, native, model, stop, report)
                if {p.name for p in enhanced.glob("*.png")} != {item[0].name for item in items}:
                    raise RuntimeError("La IA no devolvió todos los fotogramas esperados.")
            for path, original, rgb, mask in items:
                if stop.is_set():
                    raise InterruptedError("Proceso cancelado.")
                if strength:
                    with Image.open(enhanced / path.name) as image:
                        if image.size != (rgb.width * native, rgb.height * native):
                            raise RuntimeError("La IA devolvió dimensiones inesperadas.")
                        generated = image.convert("RGB")
                else:
                    generated = None
                reference = rgb.resize(size, Image.Resampling.LANCZOS)
                result = blend_frame(reference, generated, strength)
                if sharpness:
                    result = filters.sharpen(result)
                if mask is not None:
                    mask = mask.resize(size, Image.Resampling.BICUBIC)
                if history:
                    result = history.apply(reference, result, mask)
                if mask is not None:
                    result = result.copy()
                    result.putalpha(mask)
                done += 1
                if done == 1 or done % 10 == 0:
                    report(f"PROGRESO {min(99.9, done * 100 / total):.1f}% | Upscaling · cuadro {done}")
                yield original or rgb, result


def save_upscale_comparison(source_rgb, processed, output, strength):
    """Compare the same pixel region at output resolution against a conventional resize."""
    resampling = Image.Resampling.NEAREST if not strength else Image.Resampling.LANCZOS
    reference = source_rgb.convert("RGB").resize(processed.size, resampling)
    if "A" in processed.getbands():
        reference.putalpha(processed.getchannel("A"))
    width, height = min(640, processed.width), min(420, processed.height)
    x, y = (processed.width - width) // 2, (processed.height - height) // 2
    region = (x, y, x + width, y + height)
    return comparison.save_comparison(
        reference.crop(region), processed.crop(region), output,
        left_label="REFERENCIA · PÍXELES ORIGINALES" if not strength else "REFERENCIA · LANCZOS",
        right_label=f"RESULTADO · {strength:.0%} IA", panel_width=max(160, width),
    )


def encode_video(source, pairs, out_partial, fps, size, alpha, stop, report,
                 *, quality, clip_start=None, clip_duration=None):
    """Convert RGB to limited-range BT.709 explicitly. Keep alpha on the VP9 path."""
    mp4_crf, vp9_crf = QUALITY[quality]
    fmt = "yuva420p" if alpha else "yuv420p"
    cmd = [ffmpeg(), "-hide_banner", "-n", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgba" if alpha else "rgb24",
           "-s", f"{size[0]}x{size[1]}", "-framerate", f"{fps:.9g}", "-i", "pipe:0"]
    if clip_start:
        cmd += ["-ss", f"{clip_start:.8f}"]
    cmd += ["-i", str(source), "-map", "0:v:0", "-map", "1:a:0?",
            "-af", "apad", "-shortest",
            "-vf", f"scale=out_color_matrix=bt709:out_range=tv,format={fmt},"
                   "setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
            "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709",
            "-color_trc", "bt709"]
    if clip_duration is not None:
        cmd += ["-t", f"{clip_duration:.8f}"]
    if alpha:
        cmd += ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", str(vp9_crf),
                "-deadline", "good", "-cpu-used", "5", "-row-mt", "1",
                "-auto-alt-ref", "0", "-metadata:s:v:0", "alpha_mode=1",
                "-c:a", "libopus", "-b:a", "160k"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(mp4_crf),
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    cmd.append(str(out_partial))
    report(f"Salida {quality} · BT.709 · CRF {vp9_crf if alpha else mp4_crf}.")
    count = 0
    with _pipe(cmd, stop, writing=True) as sink:
        for _, image in pairs:
            sink.write(image.tobytes())
            count += 1
        if count == 0:
            raise RuntimeError("FFmpeg no extrajo fotogramas.")
    return count


def verify_video(path: Path, alpha: bool, expected_w: int, expected_h: int):
    info = media_info(path)
    if (info["width"], info["height"]) != (expected_w, expected_h):
        raise RuntimeError("Dimensiones incorrectas en la exportación final.")
    if alpha:
        if not info["alpha"]:
            raise RuntimeError("El archivo WebM exportado perdió alpha_mode.")
        ff = ffmpeg()
        result = subprocess.run(
            [ff, "-hide_banner", "-loglevel", "error", "-c:v", "libvpx-vp9",
             "-i", str(path), "-frames:v", "1", "-pix_fmt", "rgba",
             "-f", "rawvideo", "pipe:1"],
            capture_output=True, timeout=120, **hidden()
        )
        if result.returncode or len(result.stdout) != expected_w*expected_h*4:
            raise RuntimeError("FFmpeg no pudo decodificar el canal alfa VP9 del archivo.")
    return info


def improve(source: str, scale=2, model=ANIME, fps=None, preview_at=None,
            report=print, stop=STOP, start_time=None, end_time=None, *, mode=DEFAULT_MODE,
            intensity=None, target=None, cleanup=False, sharpness=False, temporal=False,
            quality="Alta", on_compare=None) -> Path:
    """Run the same processing pipeline for the viewer and the encoded video."""
    path = Path(source).expanduser().resolve()
    info = media_info(path, stop=stop)
    from studio_timeline import interval, timecode
    start, end = interval(info["duration"], start_time, end_time, fps=info["fps"])
    trimmed = start > 1e-4 or end < info["duration"] - 1e-4
    size = validate_request(path, scale, model, info, mode=mode, target=target, intensity=intensity)
    native = native_scale(model, scale, info, target)
    strength = strength_for(mode, intensity)
    if quality not in QUALITY:
        raise ValueError("Calidad de exportación desconocida.")
    if strength:
        if model in CUGAN:
            cugan_exe()
        else:
            engine_exe()
        report(f"Vulkan · {model} · escala nativa {native}×")
    rate = info["fps"] if fps is None else fps
    if not 0 < rate <= 120:
        raise ValueError("FPS fuera de rango.")
    preview = preview_at is not None
    if preview and not start <= preview_at < end:
        raise ValueError("El segundo de la vista previa está fuera del intervalo.")
    report(f"Fuente {info['width']}×{info['height']}, salida {size[0]}×{size[1]}, {rate:g} FPS.")
    report(f"IA {strength:.0%} · limpieza {int(cleanup)} · nitidez {int(sharpness)} · "
           f"estabilidad {int(temporal and bool(strength))}")
    if trimmed:
        report(f"Selección {timecode(start)} → {timecode(end)}")
    if info["alpha"]:
        report("Se conservará la máscara de transparencia original por separado.")

    tag = f"{target}p" if target else f"{scale}x"
    if preview:
        output = comparison.unused_path(path.with_name(path.stem + f"_PREVIA_UPSCALE_{tag}.png"))
        partial = None
    else:
        output = unique_output(path, scale, info["alpha"], target)
        partial = output.with_name(f".mrk-{uuid.uuid4().hex}.incompleto{output.suffix}")

    tmp_root = Path(os.getenv("LOCALAPPDATA") or tempfile.gettempdir()) / "MR_KIMBO_BG_Remover"
    tmp_root.mkdir(parents=True, exist_ok=True)
    total = 2 if preview else max(1, math.ceil((end - start) * rate))
    pixels = info["width"] * info["height"]
    if strength:
        batch = min(total, 24, math.ceil(24 * 1024 ** 2 / pixels))
        needed = batch * pixels * (1 + native ** 2) * 4
        if shutil.disk_usage(tmp_root).free < needed:
            raise RuntimeError(f"El lote necesita aproximadamente {needed / 1024**2:.0f} MiB libres.")
    try:
        with tempfile.TemporaryDirectory(prefix="mrk_upscale_", dir=tmp_root) as temp, decoded(
            path, info, rate, stop, report, preview_at, start, end - start if trimmed else None,
            temporal and bool(strength)
        ) as frames:
            pairs = process_batches(frames, Path(temp), size, native, model, strength, stop, report,
                                    cleanup=cleanup, sharpness=sharpness, temporal=temporal,
                                    total=total, preview=preview)
            try:
                if preview:
                    pair = None
                    for pair in pairs:
                        pass
                    if pair is None:
                        raise RuntimeError("No hay un fotograma disponible en esa posición.")
                    before, after = pair
                    after.save(output)
                    report("VISTA PREVIA CREADA: " + str(output))
                    if on_compare:
                        ref = before.resize(size, Image.Resampling.LANCZOS if strength else Image.Resampling.NEAREST)
                        if info["alpha"]:
                            ref.putalpha(after.getchannel("A"))
                        on_compare(ref, after, strength)
                    else:
                        comp = save_upscale_comparison(
                            before, after, path.with_name(path.stem + f"_UPSCALE_{tag}_ANTES_DESPUES.png"),
                            strength)
                        report("COMPARACIÓN ANTES/DESPUÉS: " + str(comp))
                        comparison.open_comparison(comp, report)
                    return output
                count = encode_video(path, pairs, partial, rate, size, info["alpha"], stop, report,
                                     quality=quality, clip_start=start,
                                     clip_duration=end - start if trimmed else None)
            finally:
                pairs.close()
        if stop.is_set():
            raise InterruptedError("Proceso cancelado.")
        if not partial.exists() or partial.stat().st_size < 1000:
            raise RuntimeError("No se generó un video válido.")
        meta = verify_video(partial, info["alpha"], *size)
        if info["audio"] and not meta["audio"]:
            raise RuntimeError("No se pudo conservar la pista de audio.")
        if stop.is_set():
            raise InterruptedError("Proceso cancelado.")
        if output.exists():
            output = unique_output(path, scale, info["alpha"], target)
        partial.rename(output)
        report(f"PROGRESO 100% | {count} cuadros · {output.stat().st_size/1024**2:.1f} MiB")
        report("LISTO: " + str(output))
        return output
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)


def add_controls(parser, prefix=""):
    def option(name, **kwargs):
        parser.add_argument("--" + prefix + name, dest="up_" + name, **kwargs)
    option("intensity", type=int)
    option("target", type=int, choices=TARGETS)
    option("quality", choices=QUALITY, default="Alta")
    for flag in ("cleanup", "sharpness", "temporal"):
        option(flag, action="store_true")


def control_values(args):
    return {name[3:]: value for name, value in vars(args).items() if name.startswith("up_")}


def cli():
    parser = argparse.ArgumentParser(description="Upscale local de videos con Real-ESRGAN ncnn Vulkan.")
    parser.add_argument("source", nargs="?")
    parser.add_argument("--model", default="realesr-animevideov3", choices=tuple(PRESETS.values()))
    parser.add_argument("--scale", type=int, default=2, choices=SCALES)
    parser.add_argument("--mode", default=DEFAULT_MODE, choices=MODES)
    parser.add_argument("--fps", type=float, default=None)
    parser.add_argument("--preview", type=float)
    parser.add_argument("--check-engine", action="store_true")
    add_controls(parser)
    args = parser.parse_args()
    if args.check_engine:
        print("Motor Real-ESRGAN:", engine_exe())
    elif args.source:
        improve(args.source, scale=args.scale, model=args.model,
                fps=args.fps, preview_at=args.preview, mode=args.mode, **control_values(args))
    else:
        parser.print_help()


if __name__ == "__main__":
    cli()
