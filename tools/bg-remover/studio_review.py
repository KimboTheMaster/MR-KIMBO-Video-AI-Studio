"""Revisión visual posterior a la exportación de Video AI Studio.

No modifica el video original ni el archivo recién exportado. Inspecciona
fotogramas representativos con FFmpeg y produce una comparación PNG.
Usa libvpx/libvpx-vp9 al decodificar WebM alfa: otros decodificadores pueden
descartar silenciosamente la transparencia.
"""
from __future__ import annotations

import io
from pathlib import Path
import subprocess
import threading
from tempfile import TemporaryDirectory

from PIL import Image

import studio_compare as comparison
import upscale_video as video
from studio_process_guard import ProcessGuard, capture, reap_process

STOP = threading.Event()
PLAYBACK_BACKGROUNDS = {"Negro": "black", "Blanco": "white"}


def _decoder_args(info: dict) -> list[str]:
    if not info["alpha"]:
        return []
    decoder = {"vp8": "libvpx", "vp9": "libvpx-vp9"}.get(info["codec"])
    if not decoder:
        raise RuntimeError("WebM con alfa no compatible para revisión: " + info["codec"])
    return ["-c:v", decoder]


def extract_frame(path: Path, info: dict, second: float, stop=None) -> Image.Image:
    """Decodifica un fotograma sin alterar el archivo, preservando alfa VP8/VP9."""
    if stop is not None and stop.is_set():
        raise InterruptedError("Revisión visual cancelada.")
    cmd = [video.ffmpeg(), "-hide_banner", "-loglevel", "error", *_decoder_args(info)]
    cmd += [
        "-i", str(path), "-ss", f"{max(0.0, second):.4f}",
        "-map", "0:v:0", "-frames:v", "1", "-an", "-sn",
        "-pix_fmt", "rgba" if info["alpha"] else "rgb24",
        "-f", "image2pipe", "-c:v", "png", "pipe:1",
    ]
    result = capture(cmd, timeout=120, stop=stop, **video.hidden())
    if result.returncode or not result.stdout:
        raise RuntimeError(
            "No se pudo extraer un fotograma para revisar la exportación: "
            + result.stderr.decode("utf-8", "replace")[-700:]
        )
    with Image.open(io.BytesIO(result.stdout)) as image:
        return image.convert("RGBA" if info["alpha"] else "RGB")


def prepare_playback(source: Path, output: Path, background: str, stop: threading.Event) -> Path:
    """Compose a temporary, audio-synchronized preview from the decoded WebM."""
    if source.suffix.lower() != ".webm" or not source.is_file():
        raise ValueError("Selecciona un archivo WebM para reproducirlo.")
    if output.suffix.lower() != ".mp4" or output.exists():
        raise ValueError("La vista requiere un archivo temporal MP4 nuevo.")
    color = PLAYBACK_BACKGROUNDS.get(background)
    if color is None:
        raise ValueError("Fondo de reproducción desconocido.")

    guard = ProcessGuard(stop)
    guard.check()
    info = video.media_info(source)
    graph = (
        "[0:v:0]scale=w='min(1920,iw)':h='min(1080,ih)':"
        "force_original_aspect_ratio=decrease:force_divisible_by=2,"
        "format=yuva420p,split=2[front][base];"
        f"[base]format=yuv420p,drawbox=w=iw:h=ih:color={color}:t=fill[back];"
        "[back][front]overlay=shortest=1:format=yuv420[out]"
    )
    with TemporaryDirectory(dir=output.parent, prefix="render-") as folder:
        temporary = Path(folder) / "preview.mp4"
        command = [
            video.ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
            "-threads", "4", *_decoder_args(info), "-i", str(source),
            "-filter_complex_threads", "2", "-filter_complex", graph,
            "-map", "[out]", "-map", "0:a:0?", "-sn", "-dn", "-map_metadata", "-1",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-threads", "4", "-fps_mode", "passthrough", "-c:a", "aac", "-b:a", "160k",
            str(temporary),
        ]
        guard.check()
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   **video.hidden())
        try:
            guard.start(process)
            _, errors = process.communicate(timeout=1800)
            guard.check()
            if process.returncode or not temporary.is_file() or not temporary.stat().st_size:
                raise RuntimeError("No se pudo preparar la reproducción. " + errors.decode("utf-8", "replace")[-500:])
            return temporary.rename(output)
        finally:
            guard.close()
            reap_process(process)


def review_export(source: Path, output: Path, report=print, stop=None,
                  source_offset: float = 0) -> Path:
    """Genera una comparación y analiza alfa real en 3 instantes del video de salida.

    Si el archivo se exportó correctamente pero la revisión falla, el llamador
    debe notificarlo como advertencia, no declarar fallida la exportación.
    """
    source = Path(source)
    output = Path(output)
    if not source.is_file() or not output.is_file():
        raise FileNotFoundError("Falta el original o el resultado para la comparación.")
    src_info = video.media_info(source, stop=stop)
    out_info = video.media_info(output, stop=stop)
    duration = min(max(0.0, src_info["duration"] - source_offset),
                   out_info["duration"])
    if duration <= 0:
        raise RuntimeError("No hay duración válida para revisar fotogramas.")
    times = (min(0.1, duration * 0.1), duration * 0.46, duration * 0.76)
    sample = 0
    with_alpha = 0
    sample_frame = None

    for t in times:
        if stop is not None and stop.is_set():
            raise InterruptedError("Revisión cancelada.")
        try:
            pic = extract_frame(output, out_info, t, stop=stop)
        except RuntimeError as exc:
            report(f"AVISO: muestra a los {t:.2f}s no disponible: {exc}")
            continue
        if out_info["alpha"]:
            sample += 1
            if pic.getchannel("A").getextrema()[0] < 250:
                with_alpha += 1
        if sample_frame is None or abs(t - duration * 0.46) < 0.02:
            sample_frame = (t, pic)
    if sample_frame is None:
        raise RuntimeError("No hay muestras decodificables para crear la vista posterior.")
    if out_info["alpha"]:
        report(f"ALFA REAL EN VIDEO: {with_alpha}/{sample} muestras contienen transparencia.")
        if with_alpha == 0:
            report("ADVERTENCIA: el video marca canal alfa, pero las muestras observadas no muestran píxeles transparentes. Comprueba la composición en OBS.")
    else:
        report(f"SALIDA OPACA: el archivo {output.suffix.upper().lstrip('.')} no declara un canal alfa.")

    second, after = sample_frame
    before = extract_frame(source, src_info, source_offset + second, stop=stop)
    picture = comparison.save_comparison(
        before, after, output.with_name(output.stem + "_REVISION.png"),
        left_label="ORIGINAL", right_label="RESULTADO / ALFA" if out_info["alpha"] else "RESULTADO",
        panel_width=640,
    )
    report("COMPARACIÓN ANTES/DESPUÉS: " + str(picture))
    return picture
