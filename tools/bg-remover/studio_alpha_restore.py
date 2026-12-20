"""Alpha Restoration: reparar una máscara alfa YA existente, sin segmentación IA.

Primera edición: WebM VP8/VP9 que declare alpha_mode=1. Decodifica de forma
explícita mediante libvpx para que FFmpeg no pierda el alfa de VP9.
El original nunca se sobrescribe. No inventa cabello o partes eliminadas
durante una edición previa: ese trabajo requiere un modelo de reconstrucción.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import threading
import time

import numpy as np
from PIL import Image

import app as bg
import studio_compare as comparison
import studio_matte as matte
import studio_review as review
import upscale_video as video
from studio_metrics import ProcessingMeter

STOP = threading.Event()

PRESETS = {
    "Filmora · recorte manual": dict(preserve=True, feather=0, dehalo=1, temporal=0, specks=0),
    "Anime / MMD · transparencia": dict(preserve=True, feather=0, dehalo=1, temporal=0, specks=0),
    "Cabello fino · conservador": dict(preserve=True, feather=0, dehalo=0, temporal=0, specks=0),
    "Estabilizar máscara": dict(preserve=False, feather=0, dehalo=1, temporal=1, specks=0),
    "Restauración intensiva": dict(preserve=False, feather=2, dehalo=2, temporal=2, specks=1),
}


def validate_options(*, preserve=True, feather=0, dehalo=1, temporal=0, specks=0):
    if type(preserve) is not bool:
        raise ValueError("Conservar alfa debe estar activado o desactivado.")
    for name, level in (("Suavidad", feather), ("Antihalos", dehalo),
                        ("Estabilización", temporal), ("Residuos", specks)):
        if type(level) is not int or level not in (0, 1, 2):
            raise ValueError(f"{name}: selecciona un nivel de 0 a 2.")
    # Conservar alfa tiene precedencia: solo se pueden tocar colores en bordes.
    return dict(preserve=preserve, feather=feather,
                dehalo=dehalo, temporal=temporal, specks=specks)


def alpha_info(source: str | Path) -> dict:
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError("Video original no encontrado: " + str(path))
    info = video.media_info(path)
    if path.suffix.lower() != ".webm" or not info["alpha"] or info["codec"] not in ("vp8", "vp9"):
        raise ValueError(
            "Alpha Restoration requiere un WebM VP8/VP9 con transparencia declarada "
            "(alpha_mode=1). Para un MP4 opaco utiliza Quitar fondo. "
            "La compatibilidad con MOV/ProRes alfa será una etapa posterior."
        )
    if info["width"] * info["height"] > 3840 * 2160:
        raise ValueError("El video supera el límite actual de 4K UHD.")
    if info["duration"] <= 0:
        raise ValueError("La duración del video debe ser positiva.")
    return info


def refine_existing(
    rgba: np.ndarray,
    previous: np.ndarray | None = None,
    previous_rgb: np.ndarray | None = None,
    *,
    preserve=True, feather=0, dehalo=1, temporal=0, specks=0
) -> np.ndarray:
    """No vuelve a hacer segmentación: actúa solo sobre el alfa ya presente."""
    opt = validate_options(preserve=preserve, feather=feather,
                           dehalo=dehalo, temporal=temporal, specks=specks)
    if rgba.ndim != 3 or rgba.shape[2] != 4 or rgba.dtype != np.uint8:
        raise ValueError("Se requiere imagen RGBA uint8.")
    rgb = np.ascontiguousarray(rgba[:, :, :3])
    output = matte.refine_rgba(
        rgba, rgb,
        None if preserve else previous,
        None if preserve else previous_rgb,
        feather=0 if preserve else feather,
        dehalo=dehalo,
        temporal=0 if preserve else temporal
    )
    if not preserve and specks:
        # Sólo componentes realmente aislados: un componente grande de
        # cabello / orejas / ropa se preserva. Desactivado por defecto.
        from scipy.ndimage import label
        foreground = output[:, :, 3] >= 12
        components, count = label(foreground)
        if count:
            sizes = np.bincount(components.ravel())
            max_area = 5 if specks == 1 else 18
            small = (components > 0) & (sizes[components] <= max_area)
            if small.any():
                output[small, 3] = 0
    if preserve:
        # Invariante explícita para evitar que cambios futuros del filtro
        # alteren sin querer una máscara aprobada por el usuario.
        output[:, :, 3] = rgba[:, :, 3]
    return output


def _source_frame(source: Path, info: dict, second: float) -> Image.Image:
    return review.extract_frame(source, info, second, stop=STOP)


def preview(
    source: str, at: float = 4.5, *,
    preserve=True, feather=0, dehalo=1, temporal=0, specks=0,
    report=print
) -> Path:
    opt = validate_options(preserve=preserve, feather=feather,
                           dehalo=dehalo, temporal=temporal, specks=specks)
    path = Path(source)
    info = alpha_info(path)
    second = min(max(0.0, float(at)), max(0, info["duration"] - .07))
    before = _source_frame(path, info, second).convert("RGBA")
    after_arr = refine_existing(np.array(before, dtype=np.uint8),
                                **opt)
    after = Image.fromarray(after_arr, "RGBA")
    dest = comparison.save_comparison(
        before, after, path.with_name(path.stem + "_ALFA_RESTAURADA_ANTES_DESPUES.png"),
        left_label="ALFA ORIGINAL", right_label="ALFA REFINADA",
        panel_width=620
    )
    maskpath = comparison.unused_path(
        path.with_name(path.stem + "_ALFA_RESTAURADA_MASCARA.png")
    )
    Image.fromarray(after_arr[:, :, 3], "L").save(maskpath)
    report(f"ALPHA RESTORATION: se usó la transparencia VP{info['codec'][-1]} existente, sin inferencia IA.")
    report("MÁSCARA ALFA: " + str(maskpath))
    report("COMPARACIÓN ANTES/DESPUÉS: " + str(dest))
    if opt["preserve"]:
        report("ALFA ORIGINAL INTACTO: solo se corrigieron los colores de borde.")
    return dest


def save_alpha_mask(source: Path, report=print) -> Path:
    """Genera la máscara REAL desde WebM codificado para inspección posterior.

    No altera ni vuelve a codificar el video. Solo lee un cuadro.
    """
    path = Path(source)
    info = alpha_info(path)
    at = min(max(.0, info["duration"] * .46), max(0, info["duration"] - .05))
    frame = _source_frame(path, info, at).convert("RGBA")
    maskpath = comparison.unused_path(
        path.with_name(path.stem + "_MASCARA_SALIDA.png")
    )
    frame.getchannel("A").save(maskpath)
    report("MÁSCARA ALFA: " + str(maskpath))
    return maskpath


def _unique_output(source: Path) -> Path:
    stem = source.stem + "_ALFA_REFINADA"
    for n in range(1, 10000):
        dest = source.with_name(stem + (f" ({n})" if n > 1 else "") + ".webm")
        if not dest.exists():
            return dest
    raise RuntimeError("No hay nombres de salida disponibles.")


def export(
    source: str, fps: float | None = None, *,
    preserve=True, feather=0, dehalo=1, temporal=0, specks=0,
    report=print, start_time=None, end_time=None
) -> Path:
    from studio_timeline import interval, timecode
    opt = validate_options(preserve=preserve, feather=feather,
                           dehalo=dehalo, temporal=temporal, specks=specks)
    path = Path(source).resolve()
    info = alpha_info(path)
    start, end = interval(info["duration"], start_time, end_time, fps=info["fps"])
    clip_duration = end - start
    trimmed = start > 1e-4 or end < info["duration"] - 1e-4
    rate = float(info["fps"] if fps is None else fps)
    if not (1 <= rate <= 120):
        raise ValueError("FPS de exportación fuera de rango.")
    w, h = info["width"], info["height"]
    # Evitar salida totalmente opaca que se confunda con máscara reparada.
    frame = _source_frame(path, info, start + min(.1, clip_duration / 2))
    sample_alpha = frame.getchannel("A").getextrema()
    if sample_alpha[0] == 255:
        report("AVISO: la primera muestra es opaca; confirma con la vista previa que el video contenga transparencia real.")

    out = _unique_output(path)
    part = out.with_name(out.stem + ".incompleto.webm")
    logpath = out.with_name(out.stem + "_FFMPEG_LOG.txt")
    if part.exists():
        raise FileExistsError("Hay una exportación incompleta previa: " + str(part))
    report(f"ALPHA RESTORATION: {info['codec'].upper()} {w}x{h}, {rate:g} FPS, {clip_duration:.2f} segundos.")
    if trimmed:
        report(f"SELECCIÓN IN/OUT: {timecode(start)} → {timecode(end)}")
    report("Modo preservar alfa: " + ("SÍ · solo cambia RGB" if preserve else "NO · máscara puede modificarse"))
    ff = video.ffmpeg()
    decoder = "libvpx-vp9" if info["codec"] == "vp9" else "libvpx"
    framebytes = w*h*4
    reader = writer = log = None
    count = 0
    prev_alpha = prev_rgb = None
    meter = ProcessingMeter(total_frames=clip_duration * rate, started=time.monotonic())
    try:
        reader = subprocess.Popen(
            [ff, "-hide_banner", "-loglevel", "error",
             "-c:v", decoder,
             *(['-ss', f'{start:.6f}'] if trimmed else []),
             "-i", str(path),
             *(['-t', f'{clip_duration:.6f}'] if trimmed else []),
             "-map", "0:v:0", "-vf", f"fps={rate:.6f}",
             "-pix_fmt", "rgba", "-f", "rawvideo", "pipe:1"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            bufsize=8*1024*1024, **video.hidden()
        )
        log = open(logpath, "wb")
        writer = subprocess.Popen(
            [ff, "-hide_banner", "-y", "-loglevel", "warning",
             "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}",
             "-r", f"{rate:.6f}", "-i", "pipe:0",
             *(['-ss', f'{start:.6f}'] if trimmed else []),
             "-i", str(path),
             "-map", "0:v:0", "-map", "1:a:0?",
             *(['-t', f'{clip_duration:.6f}'] if trimmed else []),
             "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "26",
             "-deadline", "good", "-cpu-used", "5", "-row-mt", "1",
             "-pix_fmt", "yuva420p", "-auto-alt-ref", "0",
             "-c:a", "libopus", "-b:a", "160k",
             "-metadata:s:v:0", "alpha_mode=1", "-shortest", str(part)],
            stdin=subprocess.PIPE, stderr=log, stdout=subprocess.DEVNULL,
            bufsize=8*1024*1024, **video.hidden()
        )
        while True:
            if STOP.is_set():
                raise InterruptedError("Operación cancelada; el original no ha sido modificado.")
            buf = reader.stdout.read(framebytes)
            if not buf:
                break
            if len(buf) != framebytes:
                raise RuntimeError("El decodificador devolvió un fotograma RGBA incompleto.")
            current = np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 4)).copy()
            refined = refine_existing(current, prev_alpha, prev_rgb, **opt)
            prev_alpha = refined[:, :, 3].copy()
            prev_rgb = current[:, :, :3].copy()
            try:
                writer.stdin.write(refined.tobytes())
            except BrokenPipeError:
                raise RuntimeError("FFmpeg terminó anticipadamente. Consulta " + str(logpath))
            count += 1
            if count == 1 or count % 10 == 0:
                report(meter.format(count))
        reader.stdout.close()
        if reader.wait(timeout=90) != 0:
            raise RuntimeError("Error al leer el WebM alfa de origen.")
        if count == 0:
            raise RuntimeError("El video no contiene cuadros decodificables.")
        report("Finalizando exportación WebM VP9 + Opus...")
        writer.stdin.close()
        if writer.wait(timeout=600) != 0:
            raise RuntimeError("Error al codificar WebM. Consulta " + str(logpath))
        log.close()
        if not part.exists() or part.stat().st_size < 4000:
            raise RuntimeError("La salida WebM está incompleta.")
        bg.verify_export(part, w, h)
        if out.exists():
            out = _unique_output(path)
        os.replace(part, out)
        report("LISTO: " + str(out))
        return out
    finally:
        if reader is not None and reader.poll() is None:
            reader.kill()
            reader.wait(timeout=15)
        if writer is not None and writer.poll() is None:
            writer.kill()
            writer.wait(timeout=15)
        if log is not None and not log.closed:
            log.close()
        if part.exists():
            try:
                part.unlink()
            except OSError:
                pass
