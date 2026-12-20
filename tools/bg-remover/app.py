# -*- coding: utf-8 -*-
"""MR. KIMBO BG Remover — beta Windows portable. Recorte local con modelos rembg."""
from __future__ import annotations

import argparse
import errno
import io
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

import model_manager as mm
import gpu_backend as accel
import upscale_video as superres
import studio_compare as comparison
import studio_matte as matte
from studio_session_cache import PreviewSessionCache
from studio_process_guard import ProcessGuard, capture, reap_process

preview_sessions = PreviewSessionCache(mm.ready_path)
from studio_metrics import ProcessingMeter, duration_text

VERSION = "0.2.0-alpha"
MODELS = tuple(mm.MODELS)
STOP = threading.Event()
DISK_FULL_MESSAGE = "Espacio insuficiente en la unidad de destino. Libera espacio y vuelve a exportar."


def is_disk_full(exc):
    return (exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC))
            or getattr(exc, "winerror", None) in (39, 112))


def ffmpeg_binary() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def hidden_process_options():
    """Evita ventanas CMD/PowerShell visibles al ejecutar FFmpeg en Windows."""
    if sys.platform != "win32":
        return {}
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    return {
        "creationflags": subprocess.CREATE_NO_WINDOW,
        "startupinfo": startup,
    }


def video_details(source: Path, *, stop=None):
    p = capture(
        [ffmpeg_binary(), "-hide_banner", "-i", str(source)],
        timeout=45, stop=stop,
        **hidden_process_options(),
    )
    info = p.stderr.decode("utf-8", "replace")
    dur = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", info)
    dims = re.search(r"Video:.*?[, ](\d{2,5})x(\d{2,5})(?:[, \[])", info)
    if not dur or not dims:
        raise RuntimeError("No puedo leer video/duración: " + info[-1300:])
    seconds = int(dur.group(1))*3600 + int(dur.group(2))*60 + float(dur.group(3))
    return int(dims.group(1)), int(dims.group(2)), seconds


def dimensions(ow: int, oh: int, mode: str):
    if mode == "Original":
        return ow, oh
    height = min(int(mode), oh)
    height = max(2, height // 2 * 2)
    width = max(2, round(ow * height / oh / 2) * 2)
    return width, height


def load_model(model: str, report=print, backend="auto"):
    if not mm.is_ready(model):
        raise FileNotFoundError(
            "Modelo aún no descargado: " + model
            + ". Abre 'Gestionar modelos IA' para descargarlo o importar el ONNX oficial."
        )
    path = mm.ready_path(model)
    report("Modelo activo: " + model + " (" + str(path) + ")")
    session = accel.create_session(model, backend=backend, report=report)
    providers = session.inner_session.get_providers()
    report("ONNX realmente activo: " + ", ".join(providers))
    return session


def process_frame(rgb, session, border=0, previous=None, last_rgb=None,
                  feather=0, dehalo=0, temporal=1, spill=0):
    import numpy as np
    from PIL import Image, ImageFilter
    from rembg import remove

    image = Image.fromarray(rgb, "RGB")
    result = remove(image, session=session, decontaminate=True)
    if isinstance(result, (bytes, bytearray)):
        result = Image.open(io.BytesIO(result))
    rgba = np.array(result.convert("RGBA"), dtype=np.uint8, copy=True)
    alpha = rgba[:, :, 3].copy()
    if border < 0:
        alpha = np.array(Image.fromarray(alpha).filter(ImageFilter.MinFilter(3)))
    elif border > 0:
        alpha = np.array(Image.fromarray(alpha).filter(ImageFilter.MaxFilter(3)))
    rgba[:, :, 3] = alpha
    return matte.refine_rgba(
        rgba, rgb, previous, last_rgb,
        feather=feather, dehalo=dehalo, temporal=temporal, spill=spill
    )

def grab_frame(source: Path, w: int, h: int, seconds: float):
    import numpy as np
    from PIL import Image
    proc = subprocess.run(
        [ffmpeg_binary(), "-hide_banner", "-loglevel", "error",
         "-ss", str(seconds), "-i", str(source),
         "-frames:v", "1", "-vf", f"scale={w}:{h}:flags=lanczos",
         "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
        capture_output=True, check=False, timeout=90,
        **hidden_process_options(),
    )
    if proc.returncode or not proc.stdout:
        raise RuntimeError("Error al extraer fotograma: " + proc.stderr.decode("utf-8", "replace")[-500:])
    return np.asarray(Image.open(io.BytesIO(proc.stdout)).convert("RGB")).copy()


def preview_dimensions(ow, oh, quality, mode="full"):
    """Bound interactive previews without changing export dimensions."""
    w, h = dimensions(ow, oh, quality)
    if mode == "full":
        return w, h
    if mode not in ("auto", "fast"):
        raise ValueError("Modo de vista previa no válido.")
    limit = 1280 if mode == "auto" else 960
    if max(w, h) <= limit:
        return w, h
    scale = limit / max(w, h)
    return max(2, round(w * scale / 2) * 2), max(2, round(h * scale / 2) * 2)


def make_preview(source: str, model: str, quality: str, border: int, at: float,
                 report=print, backend="auto", feather=0, dehalo=0, temporal=1, spill=0,
                 fade_in=False, fade_out=False, fade_duration=0.6, fade_audio=False,
                 start_time=None, end_time=None, preview_fps=30, preview_mode="full", experimental_matte=False,
                 *, transition_in="fade", transition_out="fade"):
    import numpy as np
    from PIL import Image
    import studio_quality as transitions
    transitions.validate_transition(fade_duration, fade_in, fade_out, fade_audio,
                                    transition_in=transition_in, transition_out=transition_out)
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(source)
    ow, oh, duration = video_details(path, stop=STOP)
    w, h = preview_dimensions(ow, oh, quality, preview_mode)
    start = 0.0 if start_time is None else max(0.0, float(start_time))
    end = duration if end_time is None else min(duration, float(end_time))
    if end <= start:
        raise ValueError("La selección de vista previa debe durar al menos un fotograma.")
    at = min(max(start, float(at)), max(start, end-0.001))
    report(f"Vista previa: {w}x{h} a los {at:.3f}s (IN {start:.3f}s, OUT {end:.3f}s)")
    rgb = grab_frame(path, w, h, at)
    report(f"Refinar máscara: suavidad={feather}, antihalos={dehalo}, temporal={temporal}")
    with preview_sessions.lease(model, backend, lambda: load_model(model, report, backend=backend)) as session:
        rgba = process_frame(rgb, session, border, feather=feather,
                             dehalo=dehalo, temporal=temporal, spill=spill)
    if experimental_matte:
        from studio_precision_matte import preview_matte
        rgba = preview_matte(rgb, rgba, report)
    if fade_in or fade_out:
        rate = float(preview_fps)
        if not 1 <= rate <= 240:
            raise ValueError("FPS de previsualización fuera de rango.")
        total_frames = max(1, round((end-start)*rate))
        frame_index = min(total_frames-1, max(0, round((at-start)*rate)))
        rgba = transitions.apply_alpha_transition(
            rgba, frame_index, total_frames, rate, duration=fade_duration,
            fade_in=fade_in, fade_out=fade_out, transition_in=transition_in, transition_out=transition_out)
        report(f"VISTA TRANSICIÓN ALFA: {at-start:.3f}s relativos al IN.")
    number = str(round(at * 10))
    path_alpha = comparison.unused_path(path.with_name(path.stem + "_VISTA_" + number + "_ALFA.png"))
    path_board = comparison.unused_path(path.with_name(path.stem + "_VISTA_" + number + "_TABLERO.png"))
    Image.fromarray(rgba, "RGBA").save(path_alpha)
    y, x = np.indices((h, w))
    tile = ((x // 32 + y // 32) % 2).astype(bool)
    background = np.where(tile[..., None], 70, 180).astype(np.uint8)
    a = rgba[..., 3:4].astype(np.float32) / 255
    board = (rgba[..., :3] * a + background * (1-a)).astype(np.uint8)
    Image.fromarray(board, "RGB").save(path_board)
    path_comparison = comparison.save_comparison(
        Image.fromarray(rgb, "RGB"), Image.fromarray(rgba, "RGBA"),
        path.with_name(path.stem + "_VISTA_" + number + "_ANTES_DESPUES.png"),
        left_label="VIDEO ORIGINAL", right_label="SIN FONDO / ALFA"
    )
    report("Imagen con alfa: " + str(path_alpha))
    report("Tablero para comprobar bordes: " + str(path_board))
    report("COMPARACIÓN ANTES/DESPUÉS: " + str(path_comparison))
    comparison.open_comparison(path_comparison, report)
    return path_alpha, path_board


def unique_output_path(source: Path) -> Path:
    """No reemplaza un WebM previo: video_SIN_FONDO (2).webm, etc."""
    base = source.with_name(source.stem + "_SIN_FONDO.webm")
    if not base.exists():
        return base
    for n in range(2, 10000):
        candidate = source.with_name(f"{source.stem}_SIN_FONDO ({n}).webm")
        if not candidate.exists():
            return candidate
    raise RuntimeError("Ya existen demasiados archivos exportados con este nombre.")


def verify_export(path: Path, width: int, height: int, *, stop=None) -> None:
    """Lee el alfa con libvpx-vp9; decodificadores VP9 genéricos pueden descartarlo."""
    ff = ffmpeg_binary()
    info = capture(
        [ff, "-hide_banner", "-i", str(path)],
        timeout=45, stop=stop, **hidden_process_options(),
    )
    info_text = info.stderr.decode("utf-8", "replace").lower()
    if "alpha_mode" not in info_text or "vp9" not in info_text:
        raise RuntimeError(
            "La exportación no contiene la marca VP9 alpha_mode. "
            "Se conserva el archivo anterior; revisa la salida de FFmpeg."
        )
    decoded = capture(
        [ff, "-hide_banner", "-loglevel", "error",
         "-c:v", "libvpx-vp9", "-i", str(path),
         "-frames:v", "1", "-pix_fmt", "rgba",
         "-f", "rawvideo", "pipe:1"],
        timeout=90, stop=stop, **hidden_process_options(),
    )
    if decoded.returncode or len(decoded.stdout) != width * height * 4:
        raise RuntimeError(
            "No se pudo verificar el canal alfa del WebM (libvpx-vp9): "
            + decoded.stderr.decode("utf-8", "replace")[-500:]
        )


def measure_export_audio(ff, path, start, duration, audio_fade=None):
    """Measure the first audio track over the selected clip, after its optional fades."""
    filters = [f"atrim=duration={duration:.6f}"]
    if audio_fade:
        filters.append(audio_fade)
    filters.append("ebur128=peak=true:framelog=verbose")
    guard = ProcessGuard(STOP)
    guard.check()
    process = subprocess.Popen(
        [ff, "-hide_banner", "-nostats", "-ss", f"{start:.6f}", "-i", str(path),
         "-map", "0:a:0", "-vn", "-sn", "-dn", "-af", ",".join(filters),
         "-t", f"{duration:.6f}", "-f", "null", "-"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **hidden_process_options())
    try:
        guard.start(process)
        _, stderr = process.communicate(timeout=max(60, duration))
        guard.check()
    finally:
        guard.close()
        reap_process(process)
    if process.returncode:
        raise ValueError("FFmpeg no pudo medir la pista de audio.")
    summary = stderr.decode("utf-8", "replace").rsplit("Summary:", 1)[-1]
    loudness = re.search(r"^\s*I:\s*(-?\d+(?:\.\d+)?|-inf)\s+LUFS", summary, re.MULTILINE)
    peak = re.search(r"^\s*Peak:\s*(-?\d+(?:\.\d+)?|-inf)\s+dBFS", summary, re.MULTILINE)
    if not loudness or not peak:
        raise ValueError("FFmpeg no devolvió la sonoridad y el pico real.")
    return float(loudness.group(1)), float(peak.group(1))


def make_webm(source: str, model: str, quality: str, fps: int, border: int,
              report=print, backend="auto", feather=0, dehalo=0, temporal=1,
              start_time=None, end_time=None, spill=0, crf=26,
              fade_in=False, fade_out=False, fade_duration=0.6, fade_audio=False,
              audio_gain_db=0, protect_audio_peaks=False, *, transition_in="fade", transition_out="fade"):
    from studio_timeline import interval, timecode
    from studio_frame_io import prefetch_cuda_frames, read_rgb_frames, write_rgba
    import studio_quality as transitions
    crf = transitions.validate_crf(crf)
    transitions.validate_transition(fade_duration, fade_in, fade_out, fade_audio,
                                    transition_in=transition_in, transition_out=transition_out)
    audio_delivery = transitions.audio_delivery_filter(audio_gain_db, protect_audio_peaks)

    path = Path(source).resolve()
    if not path.is_file():
        raise FileNotFoundError(source)
    guard = ProcessGuard(STOP)
    guard.check()
    if shutil.disk_usage(path.parent).free == 0:
        raise RuntimeError(DISK_FULL_MESSAGE)
    ow, oh, duration = video_details(path, stop=STOP)
    start, end = interval(duration, start_time, end_time, fps=fps)
    clip_duration = end - start
    trimmed = start > 1e-4 or end < duration-1e-4
    w, h = dimensions(ow, oh, quality)
    output = unique_output_path(path)
    report("Archivo de salida: " + str(output))
    log_file = path.with_name(path.stem + "_BG_REMOVER_LOG.txt")
    report(f"Entrada {ow}x{oh}, salida {w}x{h} / {fps} FPS, duración {clip_duration:.2f}s")
    if trimmed:
        report(f"SELECCIÓN IN/OUT: {timecode(start)} → {timecode(end)}")
    report(f"Refinar máscara: suavidad={feather}, antihalos={dehalo}, temporal={temporal}, limpieza verde={spill}")
    report(f"Calidad WebM seleccionada: CRF {crf} (menor = mayor calidad)")
    from studio_cuda_recovery import FrameRecovery
    guard.check()
    session, receipt = preview_sessions.checkout_export(
        model, backend, lambda: load_model(model, report, backend=backend), report,
    )
    recovery = FrameRecovery(
        session, backend, lambda: load_model(model, report, backend="cpu"), report, STOP
    )
    del session  # FrameRecovery owns the session, including during an OOM fallback.
    ff = ffmpeg_binary()
    reader = writer = log = partial = None
    prepared_frames = None
    count = 0
    before_alpha = before_rgb = None
    started = time.monotonic()
    meter = ProcessingMeter(total_frames=clip_duration * fps, started=started)
    # FFmpeg puede emitir un último cuadro menos que round(duración*FPS)
    # cuando la duración del contenedor redondea los timestamps a centésimas.
    # Anticipar 1 cuadro evita que la cola del fade quede semivisible.
    total_frames = max(1, round(clip_duration * fps) - 1)
    guard.check()
    audio_fade = transitions.audio_fade_filter(
        clip_duration, fade_duration, fade_in, fade_out, fade_audio)
    if audio_fade or audio_delivery:
        if not superres.media_info(path, stop=STOP)["audio"]:
            # FFmpeg -af fallaría sobre una pista opcional que no existe.
            audio_fade = audio_delivery = None
        elif protect_audio_peaks:
            report("Analizando sonoridad y picos del audio seleccionado…")
            try:
                loudness, peak = measure_export_audio(ff, path, start, clip_duration, audio_fade)
                audio_gain_db = transitions.export_audio_gain(audio_gain_db, loudness, peak)
                audio_delivery = transitions.audio_delivery_filter(audio_gain_db, protect_audio_peaks)
                report(f"Audio medido: {loudness:.1f} LUFS, {peak:.1f} dBTP.")
            except (FileNotFoundError, ValueError, subprocess.TimeoutExpired) as ex:
                report(f"Análisis de audio incompleto. Se conserva la ganancia manual y el limitador. {ex}")
    audio_fx = ",".join(effect for effect in (audio_fade, audio_delivery) if effect)
    if fade_in or fade_out:
        styles = transitions.TRANSITION_STYLES
        entry = styles[transition_in] if fade_in else "ninguna"
        exit_effect = styles[transition_out] if fade_out else "ninguna"
        report(f"TRANSICIONES ALFA: entrada {entry}, salida {exit_effect}, {fade_duration:.2f}s por extremo. "
               f"Fundido de audio {'activado' if audio_fade else 'desactivado'}.")
    if audio_delivery:
        report(f"Audio de exportación {audio_gain_db:g} dB. Control de picos "
               + ("activo." if protect_audio_peaks else "desactivado."))
    try:
        guard.check()
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".mr-kimbo-",
                                         suffix=".incompleto.webm", delete=False) as temporary:
            partial = Path(temporary.name)
        log = open(log_file, "w+b")
        reader = subprocess.Popen(
            [ff, "-hide_banner", "-loglevel", "error",
             *(['-ss', f'{start:.6f}'] if trimmed else []),
             "-i", str(path),
             *(['-t', f'{clip_duration:.6f}'] if trimmed else []),
             "-map", "0:v:0", "-vf", f"fps={fps},scale={w}:{h}:flags=lanczos",
             "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=4*1024*1024,
            **hidden_process_options())
        writer = subprocess.Popen(
            [ff, "-hide_banner", "-y", "-loglevel", "warning",
             "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}",
             "-r", str(fps), "-i", "pipe:0",
             *(['-ss', f'{start:.6f}'] if trimmed else []),
             "-i", str(path),
             "-map", "0:v:0", "-map", "1:a:0?",
             *(["-af", audio_fx] if audio_fx else []),
             *(['-t', f'{clip_duration:.6f}'] if trimmed else []),
             "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", str(crf),
             "-deadline", "good", "-cpu-used", "5", "-row-mt", "1",
             "-pix_fmt", "yuva420p", "-auto-alt-ref", "0",
             "-c:a", "libopus", "-b:a", "160k",
             "-metadata:s:v:0", "alpha_mode=1",
             *(["-t", f"{clip_duration:.6f}"] if (fade_in or fade_out) else ["-shortest"]),
             str(partial)],
            stdin=subprocess.PIPE, stderr=log, stdout=subprocess.DEVNULL,
            bufsize=4*1024*1024,
            **hidden_process_options())
        guard.start(reader, writer)
        was_recovered = False
        frames = read_rgb_frames(reader.stdout, w, h, guard.check)
        if model == "birefnet-general" and recovery.uses_cuda():
            prepared_frames = prefetch_cuda_frames(frames, recovery)
        else:
            prepared_frames = ((rgb, None, False) for rgb in frames)
        for rgb, predicted, recovered in prepared_frames:
            def cutout(session):
                return process_frame(
                    rgb, session, border, before_alpha, before_rgb,
                    feather=feather, dehalo=dehalo, temporal=temporal, spill=spill
                )

            if predicted is None:
                rgba = recovery.run(cutout)
                recovered = recovery.recovered
            else:
                guard.check()
                rgba = cutout(predicted)
            if recovered and not was_recovered:
                meter.reset_rate()
                meter.snapshot(count, now=time.monotonic())
                was_recovered = True
            before_alpha = rgba[:, :, 3].copy()
            # RGB is a read-only view backed by immutable frame bytes.
            before_rgb = rgb
            if fade_in or fade_out:
                rgba = transitions.apply_alpha_transition(
                    rgba, min(count, total_frames-1), total_frames, fps, duration=fade_duration,
                    fade_in=fade_in, fade_out=fade_out, transition_in=transition_in, transition_out=transition_out)
            write_rgba(writer.stdin, rgba)
            guard.check()
            count += 1
            if count == 1 or count % 10 == 0:
                report(meter.format(count))
        report("Finalizando codificación VP9/Opus; la ETA anterior solo contemplaba los cuadros.")
        reader.stdout.close()
        if reader.wait(timeout=60) != 0:
            guard.check()
            raise RuntimeError("Error al leer fotogramas del archivo original.")
        writer.stdin.close()
        if writer.wait(timeout=600) != 0:
            guard.check()
            raise BrokenPipeError("El codificador WebM terminó con un error.")
        guard.check()
        # Clips muy cortos sin pista de audio pueden pesar menos de 4 KiB.
        # verify_export valida el contenido real a continuación.
        if count == 0 or not partial.exists() or partial.stat().st_size < 800:
            raise RuntimeError("No se generaron fotogramas válidos.")
        report("Validando canal alfa VP9 antes de entregar el archivo...")
        verify_export(partial, w, h, stop=STOP)
        from studio_webm_gate import verify_tail
        verify_tail(ff, partial, w, h, count, fps, hidden_process_options(), stop=STOP)
        while True:
            guard.check()
            try:
                # Windows rename no reemplaza el destino. En POSIX link garantiza lo mismo.
                if sys.platform == "win32":
                    partial.rename(output)
                else:
                    os.link(partial, output)
                break
            except FileExistsError:
                output = unique_output_path(path)
                report("Se detectó una salida existente; se guardará como " + output.name)
        report("LISTO: " + str(output))
        report(f"RENDIMIENTO TOTAL: {count} cuadros / {duration_text(time.monotonic()-started)} transcurrido (incluye VP9).")
        report("OBS > Fuente multimedia > Archivo local > WebM. SIN filtro de chroma key.")
    except BrokenPipeError as exc:
        guard.check()
        if writer is not None:
            try:
                writer.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        guard.check()
        diagnostic = ""
        if log is not None:
            log.seek(max(0, log.seek(0, os.SEEK_END) - 8192))
            diagnostic = log.read().decode("utf-8", "replace").lower()
        if ("no space left on device" in diagnostic or "not enough space on the disk" in diagnostic
                or "disk quota exceeded" in diagnostic or shutil.disk_usage(path.parent).free == 0):
            raise RuntimeError(DISK_FULL_MESSAGE) from exc
        raise RuntimeError("El codificador WebM terminó con un error. Revisa " + str(log_file)) from exc
    except OSError as exc:
        if is_disk_full(exc):
            raise RuntimeError(DISK_FULL_MESSAGE) from exc
        raise
    finally:
        guard.close()
        if prepared_frames is not None:
            prepared_frames.close()
        reap_process(reader)
        reap_process(writer)
        if log is not None and not log.closed:
            log.close()
        if partial is not None:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
    if not STOP.is_set():
        preview_sessions.finish_export(receipt, recovery.session)
    return output


def desktop():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    app = tk.Tk()
    app.title("MR. KIMBO Video AI Studio v0.2 | RTX + Upscaling")
    app.geometry("980x740")
    app.minsize(850, 660)
    app.configure(bg="#111821")
    video = tk.StringVar()
    model = tk.StringVar(value="isnet-anime")
    quality = tk.StringVar(value="1440")
    fps = tk.StringVar(value="60")
    border = tk.StringVar(value="0")
    preview_at = tk.StringVar(value="4.5")
    progress_value = tk.DoubleVar(value=0)
    progress_status = tk.StringVar(value="Listo para procesar · métricas reales durante la exportación")
    backend_choice = tk.StringVar(value="Automático (RTX / CPU)")
    updates = queue.Queue()
    busy = False
    download_busy = False
    download_stop = threading.Event()
    models_window = None
    model_rows = {}
    model_buttons = {}
    manager_message = tk.StringVar(value="Selecciona un modelo para instalarlo.")
    model_hint = tk.StringVar(value="")
    upscale_window = None
    upscale_status = tk.StringVar(value="Upscaling IA con Real-ESRGAN: listo.")

    def choose():
        f = filedialog.askopenfilename(title="Elegir video", filetypes=[
            ("Videos", "*.mp4 *.mkv *.mov *.webm *.avi"), ("Todos", "*.*")])
        if f:
            video.set(f)
            try:
                ow, oh, dur = video_details(Path(f))
                preview_at.set(str(round(min(4.5, dur/3), 1)))
                log(f"Detectado: {ow}x{oh}, {dur:.2f}s. Video original intacto.")
            except Exception as ex:
                log("Aviso: " + str(ex))

    def log(line):
        updates.put(line)

    def refresh_hint():
        selection = model.get()
        model_hint.set("Modelo: " + mm.status(selection))

    def set_main_actions():
        state = "disabled" if busy or download_busy else "normal"
        preview_btn.config(state=state)
        export_btn.config(state=state)
        probe_btn.config(state=state)
        upscale_btn.config(state=state)

    def refresh_model_rows():
        if models_window is None or not models_window.winfo_exists():
            return
        for name, variable in model_rows.items():
            variable.set(mm.status(name))
            if name in model_buttons:
                model_buttons[name].config(
                    state="disabled" if download_busy or mm.is_ready(name) else "normal"
                )
        refresh_hint()

    def start_model_job(name, imported_file=None):
        nonlocal download_busy
        if download_busy or busy:
            messagebox.showinfo("En uso", "Termina primero la exportación o la descarga actual.")
            return
        download_busy = True
        download_stop.clear()
        set_main_actions()
        refresh_model_rows()
        manager_message.set("Preparando " + name + "...")
        def work_model():
            def update(s):
                updates.put(("model_progress", name, s))
            try:
                if imported_file is None:
                    result = mm.download_model(name, update, cancel_event=download_stop)
                else:
                    result = mm.import_model(name, Path(imported_file), update)
                updates.put(("model_done", name, True, "Instalado: " + str(result)))
            except InterruptedError:
                updates.put(("model_done", name, False, "Descarga cancelada. No se instaló ningún archivo incompleto."))
            except Exception as ex:
                updates.put(("model_done", name, False, "Error de instalación: " + str(ex)))
        threading.Thread(target=work_model, daemon=True).start()

    def import_selected_model(name):
        filename = filedialog.askopenfilename(
            title="Importar modelo ONNX oficial para " + name,
            filetypes=[("Modelo ONNX", "*.onnx"), ("Todos los archivos", "*.*")]
        )
        if filename:
            start_model_job(name, filename)

    def open_model_manager():
        nonlocal models_window
        if models_window is not None and models_window.winfo_exists():
            models_window.lift()
            models_window.focus_force()
            return
        models_window = tk.Toplevel(app)
        models_window.title("MR. KIMBO | Gestionar modelos IA")
        models_window.configure(bg="#121924")
        models_window.geometry("850x475")
        models_window.minsize(730, 420)
        models_window.transient(app)
        model_rows.clear()
        model_buttons.clear()

        tk.Label(
            models_window, text="MODELOS DE INTELIGENCIA ARTIFICIAL",
            bg="#121924", fg="#eff4fb", font=("Segoe UI", 15, "bold")
        ).pack(anchor="w", padx=20, pady=(16, 4))
        tk.Label(
            models_window,
            text="Descarga solo lo que necesitas. Anime/MMD ya está incluido y no necesita Internet.",
            bg="#121924", fg="#adbcd0",
        ).pack(anchor="w", padx=20, pady=(0, 12))

        for name, meta in mm.MODELS.items():
            line = tk.Frame(models_window, bg="#1d2939", padx=12, pady=10)
            line.pack(fill="x", padx=20, pady=3)
            info = tk.Frame(line, bg="#1d2939")
            info.pack(side="left", fill="x", expand=True)
            tk.Label(
                info, text=meta["label"] + "   [" + name + "]",
                bg="#1d2939", fg="#f0f5fa", anchor="w",
                font=("Segoe UI", 10, "bold")
            ).pack(anchor="w")
            tk.Label(info, text=meta["description"], bg="#1d2939",
                     fg="#9ab0c5", anchor="w", wraplength=335,
                     justify="left").pack(anchor="w", pady=(3, 0))
            status_var = tk.StringVar(value=mm.status(name))
            model_rows[name] = status_var
            tk.Label(line, textvariable=status_var, bg="#1d2939",
                     fg="#9ce3bc", width=18, anchor="e").pack(side="right", padx=(5, 0))
            if name != "isnet-anime":
                cmd = tk.Frame(line, bg="#1d2939")
                cmd.pack(side="right")
                install = tk.Button(
                    cmd, text="Descargar", bg="#255a94", fg="white",
                    command=lambda key=name: start_model_job(key)
                )
                install.pack(side="left", padx=(0, 5))
                model_buttons[name] = install
                tk.Button(
                    cmd, text="Importar .onnx",
                    command=lambda key=name: import_selected_model(key)
                ).pack(side="left", padx=(0, 5))

        footer = tk.Frame(models_window, bg="#121924")
        footer.pack(fill="x", padx=20, pady=12)
        tk.Label(footer, textvariable=manager_message, bg="#121924",
                 fg="#dce6f6", wraplength=630, justify="left").pack(side="left", fill="x", expand=True)
        tk.Button(footer, text="Cancelar descarga", command=download_stop.set).pack(side="right")
        refresh_model_rows()

    def open_upscale_dialog():
        nonlocal upscale_window
        if upscale_window is not None and upscale_window.winfo_exists():
            upscale_window.lift()
            return
        upscale_window = tk.Toplevel(app)
        upscale_window.title("MR. KIMBO | Mejorar resolución con IA")
        upscale_window.configure(bg="#111821")
        upscale_window.geometry("780x485")
        upscale_window.minsize(670, 445)
        upscale_window.transient(app)

        source = tk.StringVar(value=video.get())
        preset = tk.StringVar(value="Anime / MMD (video)")
        factor = tk.StringVar(value="2")
        fps_pick = tk.StringVar(value="Original")
        at_time = tk.StringVar(value="4.5")

        def update_scale(*_):
            factor.set("2")
        preset.trace_add("write", update_scale)

        def chooser():
            file = filedialog.askopenfilename(title="Elegir video para mejorar",
                filetypes=[("Videos", "*.mp4 *.mkv *.mov *.webm *.avi"), ("Todos", "*.*")])
            if file:
                source.set(file)
                video.set(file)

        def start_upscale(is_preview):
            nonlocal busy
            if busy or download_busy:
                messagebox.showinfo("En uso", "Termina antes la operación en curso.")
                return
            f = Path(source.get())
            if not f.is_file():
                messagebox.showwarning("Video no encontrado", "Selecciona un video válido.")
                return
            try:
                meta = superres.media_info(f)
                size = int(factor.get())
                selected = superres.PRESETS[preset.get()]
                w, h = superres.validate_request(f, size, selected, meta)
                seconds = float(at_time.get())
                if is_preview and not (0 <= seconds < meta["duration"]):
                    raise ValueError("El segundo de previsualización debe estar dentro del video.")
                rate = None if fps_pick.get() == "Original" else float(fps_pick.get())
            except Exception as exc:
                messagebox.showerror("No se puede iniciar upscaling", str(exc))
                return
            if not is_preview:
                accepted = messagebox.askyesno(
                    "Procesamiento intensivo",
                    f"El modelo ampliará {meta['width']}×{meta['height']} a {w}×{h}.\n\n"
                    "Este proceso puede ocupar varios gigabytes TEMPORALES y mucha GPU/CPU. "
                    "La fuente original no se modifica.\n\n¿Continuar?"
                )
                if not accepted:
                    return
            busy = True
            superres.STOP.clear()
            set_main_actions()
            upscale_status.set("Procesando con IA. Conservando música y transparencia...")
            def on_report(msg):
                updates.put(("upscale_report", str(msg)))
            def worker():
                try:
                    result = superres.improve(
                        str(f), scale=size, model=selected, fps=rate,
                        preview_at=seconds if is_preview else None,
                        report=on_report, stop=superres.STOP
                    )
                    on_report("UPSCALING TERMINADO: " + str(result))
                except InterruptedError:
                    on_report("Upscaling cancelado; no se ha modificado el video original.")
                except Exception as exc:
                    on_report("ERROR UPSCALING: " + str(exc))
                    on_report(traceback.format_exc()[-1000:])
                finally:
                    updates.put(("done",))
            threading.Thread(target=worker, daemon=True).start()

        tk.Label(upscale_window, text="MEJORAR RESOLUCIÓN CON IA",
                 bg="#111821", fg="#eef4fa", font=("Segoe UI", 18, "bold")
                 ).pack(anchor="w", padx=20, pady=(18, 5))
        tk.Label(upscale_window, text="Real-ESRGAN Vulkan · Anime / MMD / Videos reales · 100% local",
                 bg="#111821", fg="#aabed2").pack(anchor="w", padx=20)
        files = tk.Frame(upscale_window, bg="#111821")
        files.pack(fill="x", padx=20, pady=(19, 12))
        tk.Entry(files, textvariable=source, font=("Segoe UI", 10)).pack(side="left", fill="x", expand=True, ipady=7)
        tk.Button(files, text="Elegir video", command=chooser).pack(side="left", padx=(9, 0))
        selections = tk.Frame(upscale_window, bg="#111821")
        selections.pack(fill="x", padx=20)
        for name, var, options, width in [
            ("Modelo Real-ESRGAN", preset, list(superres.PRESETS), 25),
            ("Ampliación", factor, ("2", "3", "4"), 8),
            ("FPS de salida", fps_pick, ("Original", "30", "60"), 10)
        ]:
            item = tk.Frame(selections, bg="#111821")
            item.pack(side="left", padx=(0, 14))
            tk.Label(item, text=name, bg="#111821", fg="#eef4fa").pack(anchor="w")
            ttk.Combobox(item, textvariable=var, values=options,
                         state="readonly", width=width).pack(anchor="w", pady=5)
        tk.Label(upscale_window,
                 text="El upscaling no recupera detalles perfectos. Se conserva la música y el alfa WebM.",
                 bg="#111821", fg="#9fb6cb", wraplength=690, justify="left"
                 ).pack(anchor="w", padx=20, pady=(10, 3))
        row = tk.Frame(upscale_window, bg="#111821")
        row.pack(fill="x", padx=20, pady=12)
        tk.Label(row, text="Segundo a previsualizar:", bg="#111821",
                 fg="#eef4fa").pack(side="left")
        tk.Entry(row, textvariable=at_time, width=7).pack(side="left", padx=10)
        tk.Button(row, text="1. Probar imagen", bg="#2d4a76", fg="white",
                  padx=9, pady=8, command=lambda: start_upscale(True)).pack(side="left", padx=(8, 6))
        tk.Button(row, text="2. Mejorar video completo", bg="#23734f",
                  fg="white", padx=9, pady=8,
                  command=lambda: start_upscale(False)).pack(side="left", padx=(0, 6))
        tk.Button(row, text="Cancelar", command=superres.STOP.set,
                  padx=8, pady=8).pack(side="left")
        tk.Label(upscale_window, textvariable=upscale_status, bg="#111821",
                 fg="#9fe0b9", wraplength=690, justify="left").pack(anchor="w", padx=20)
        tk.Label(upscale_window,
                 text="Usa la vista previa antes del video completo. Salida: MP4 para videos normales / WebM alfa para transparentes.",
                 bg="#111821", fg="#aabed2", wraplength=690, justify="left"
                 ).pack(anchor="w", padx=20, pady=(12, 0))

    def probe_gpu():
        nonlocal busy
        if busy or download_busy:
            messagebox.showinfo("En uso", "Termina el trabajo actual primero.")
            return
        if not mm.is_ready(model.get()):
            messagebox.showwarning("Modelo no instalado", "Instala primero el modelo seleccionado.")
            return
        busy = True
        set_main_actions()
        log("DIAGNÓSTICO RTX: intentando inicializar y ejecutar una inferencia con CUDA...")
        selected = model.get()

        def test_gpu():
            try:
                session = load_model(selected, report=log, backend="gpu")
                active = session.inner_session.get_providers()
                if "CUDAExecutionProvider" in active:
                    log("RESULTADO: RTX CUDA inicializada y probada con el modelo " + selected)
                else:
                    log("RESULTADO: se utilizó CPU; RTX CUDA todavía no funciona en este equipo/paquete.")
            except Exception as ex:
                log("ERROR en prueba RTX: " + str(ex))
            finally:
                updates.put(("done",))

        threading.Thread(target=test_gpu, daemon=True).start()

    def work(preview_only, source, selection, q, rate, edge, second, backend):
        try:
            if preview_only:
                make_preview(source, selection, q, edge, second, log, backend=backend)
            else:
                make_webm(source, selection, q, rate, edge, log, backend=backend)
        except InterruptedError:
            log("CANCELADO: no se modificó el video original. Se eliminó el archivo temporal.")
        except Exception as ex:
            log("ERROR: " + str(ex))
            log(traceback.format_exc()[-1600:])
        finally:
            updates.put(("done",))

    def run(preview_only):
        nonlocal busy
        if busy or download_busy:
            messagebox.showinfo("En uso", "Termina primero el trabajo actual.")
            return
        if not Path(video.get()).is_file():
            messagebox.showwarning("Falta video", "Primero selecciona el video.")
            return
        if not mm.is_ready(model.get()):
            messagebox.showwarning(
                "Modelo no instalado",
                "El modelo seleccionado no está listo. Abre 'Gestionar modelos IA' para descargarlo."
            )
            open_model_manager()
            return
        try:
            rate, edge, second = int(fps.get()), int(border.get()), float(preview_at.get())
            if second < 0:
                raise ValueError("El tiempo no puede ser negativo.")
        except ValueError:
            messagebox.showerror("Valores incorrectos", "Revisa FPS, borde y segundo de vista previa.")
            return
        STOP.clear()
        busy = True
        progress_value.set(0)
        progress_status.set("Preparando IA y decodificación...")
        set_main_actions()
        backend = accel.BACKENDS[backend_choice.get()]
        threading.Thread(target=work, args=(preview_only, video.get(), model.get(),
                                            quality.get(), rate, edge, second, backend),
                         daemon=True).start()

    def pump():
        nonlocal busy, download_busy
        try:
            while True:
                line = updates.get_nowait()
                if line == ("done",):
                    busy = False
                    set_main_actions()
                    if progress_status.get().startswith("Procesando"):
                        progress_status.set("Proceso finalizado; revisa el registro.")
                elif isinstance(line, tuple) and line[0] == "model_progress":
                    name, msg = line[1], line[2]
                    manager_message.set(name + " — " + msg)
                    if "100%" in msg or msg.startswith("Integridad"):
                        log(name + ": " + msg)
                elif isinstance(line, tuple) and line[0] == "upscale_report":
                    upscale_status.set(line[1])
                    if line[1].startswith("UPSCALING TERMINADO"):
                        progress_status.set("Upscaling completo; audio y alfa verificados.")
                        progress_value.set(100)
                    console.insert(tk.END, "UPSCALING: " + line[1] + "\n")
                    console.see(tk.END)
                elif isinstance(line, tuple) and line[0] == "model_done":
                    name, ok, msg = line[1], line[2], line[3]
                    download_busy = False
                    manager_message.set(msg)
                    log(("LISTO: " if ok else "AVISO: ") + msg)
                    refresh_model_rows()
                    set_main_actions()
                else:
                    if isinstance(line, str) and line.startswith("PROGRESO "):
                        match = re.search(r"PROGRESO\s+([\d.]+)%", line)
                        if match:
                            progress_value.set(float(match.group(1)))
                        progress_status.set("Procesando · " + line)
                    elif isinstance(line, str) and line.startswith("LISTO:"):
                        progress_value.set(100)
                        progress_status.set("Exportación completada y alfa comprobado.")
                    elif isinstance(line, str) and line.startswith("ERROR:"):
                        progress_status.set("Error de procesamiento: revisa el registro.")
                    elif isinstance(line, str) and line.startswith("Finalizando codificación"):
                        progress_status.set("Finalizando codificación VP9 y audio...")
                    console.insert(tk.END, str(line) + "\n")
                    console.see(tk.END)
        except queue.Empty:
            pass
        app.after(150, pump)

    fg = "#eef2f9"
    tk.Label(app, text="MR. KIMBO   /   VIDEO AI STUDIO",
             bg="#111821", fg=fg, font=("Segoe UI", 19, "bold")).pack(pady=(18, 4))
    tk.Label(app, text="Quitar fondo con RTX / CPU  ·  Upscaling Vulkan  ·  WebM transparente + audio",
             bg="#111821", fg="#adb8c9", font=("Segoe UI", 10)).pack()
    p = tk.Frame(app, bg="#111821")
    p.pack(fill="x", padx=20, pady=18)
    tk.Entry(p, textvariable=video, font=("Segoe UI", 10)).pack(side="left", fill="x", expand=True, ipady=7)
    tk.Button(p, text="Elegir video", command=choose, padx=14).pack(side="left", padx=(8, 0))
    p2 = tk.Frame(app, bg="#111821")
    p2.pack(fill="x", padx=20, pady=5)
    for title, var, options, width in [
        ("Modelo IA", model, MODELS, 22),
        ("Resolución alto", quality, ("1080", "1440", "Original"), 11),
        ("FPS", fps, ("30", "60"), 7),
        ("Borde ±1 px", border, ("-1", "0", "1"), 9),
    ]:
        segment = tk.Frame(p2, bg="#111821")
        segment.pack(side="left", padx=(0, 16))
        tk.Label(segment, text=title, bg="#111821", fg=fg).pack(anchor="w")
        ttk.Combobox(segment, state="readonly", textvariable=var, values=options, width=width).pack()
    p_models = tk.Frame(app, bg="#111821")
    p_models.pack(fill="x", padx=20, pady=(7, 0))
    tk.Button(
        p_models, text="Gestionar modelos IA",
        command=open_model_manager, bg="#254669", fg="white",
        padx=12, pady=5
    ).pack(side="left")
    upscale_btn = tk.Button(
        p_models, text="Mejorar resolución IA",
        command=open_upscale_dialog, bg="#39645d", fg="white",
        padx=12, pady=5
    )
    upscale_btn.pack(side="left", padx=(9, 0))
    tk.Label(p_models, textvariable=model_hint, bg="#111821",
             fg="#a6d1bc").pack(side="left", padx=12)
    model.trace_add("write", lambda *_: refresh_hint())
    refresh_hint()
    p_accel = tk.Frame(app, bg="#111821")
    p_accel.pack(fill="x", padx=20, pady=(7, 0))
    tk.Label(p_accel, text="Procesamiento IA:", bg="#111821", fg=fg).pack(side="left")
    ttk.Combobox(p_accel, textvariable=backend_choice,
                 values=list(accel.BACKENDS), state="readonly", width=27).pack(side="left", padx=10)
    probe_btn = tk.Button(p_accel, text="Probar RTX", command=probe_gpu, padx=8)
    probe_btn.pack(side="left", padx=(0, 8))
    tk.Label(p_accel, text="RTX: IA | CPU: VP9 alfa",
             bg="#111821", fg="#adb8c9").pack(side="left")

    p3 = tk.Frame(app, bg="#111821")
    p3.pack(fill="x", padx=20, pady=10)
    tk.Label(p3, text="Vista previa, segundo:", bg="#111821", fg=fg).pack(side="left")
    tk.Entry(p3, textvariable=preview_at, width=8).pack(side="left", padx=10)
    tk.Label(p3, text="1440 + 60 FPS es ideal para conservar el original, pero exige CPU.",
             bg="#111821", fg="#adb8c9").pack(side="left")
    p4 = tk.Frame(app, bg="#111821")
    p4.pack(fill="x", padx=20, pady=12)
    preview_btn = tk.Button(p4, text="1. VISTA PREVIA (PNG)", command=lambda: run(True),
                            bg="#304a6d", fg="white", padx=16, pady=12)
    preview_btn.pack(side="left")
    export_btn = tk.Button(p4, text="2. CREAR WEBM + MÚSICA", command=lambda: run(False),
                           bg="#226947", fg="white", padx=16, pady=12)
    export_btn.pack(side="left", padx=12)
    tk.Button(p4, text="Cancelar", command=STOP.set, padx=16, pady=12).pack(side="left")
    section_progress = tk.Frame(app, bg="#111821")
    section_progress.pack(fill="x", padx=20, pady=(3, 5))
    tk.Label(section_progress, text="RENDIMIENTO Y PROGRESO", bg="#111821", fg="#c4d7ed",
             font=("Segoe UI", 9, "bold")).pack(anchor="w")
    ttk.Progressbar(section_progress, variable=progress_value, maximum=100,
                    mode="determinate").pack(fill="x", pady=(5, 3))
    tk.Label(section_progress, textvariable=progress_status, bg="#111821",
             fg="#9ed8bd", anchor="w", wraplength=900, justify="left").pack(fill="x")

    tk.Label(app, text="Antes de exportar, revisa el tablero para comprobar cabello, transparencias y bordes.",
             bg="#111821", fg="#adb8c9").pack(anchor="w", padx=20)
    console = tk.Text(app, bg="#090e15", fg="#d0dfec", font=("Consolas", 9),
                      insertbackground="white", wrap="word", height=16)
    console.pack(fill="both", expand=True, padx=20, pady=(10, 20))
    console.insert(tk.END, "Programa portable. Python no necesita instalarse en Windows.\n")
    console.insert(tk.END, "isnet-anime integrado: funciona SIN INTERNET. Modelos opcionales: gestionar desde el botón.\n")
    console.insert(tk.END, "v0.2.0-alpha: Métricas de procesamiento y comparación antes/después.\n")
    console.insert(tk.END, "Sugerencia: isnet-anime para MMD y birefnet-general-lite para otros videos.\n")
    app.after(150, pump)
    app.mainloop()


def entry():
    parser = argparse.ArgumentParser(description="MR. KIMBO BG Remover")
    parser.add_argument("video", nargs="?")
    parser.add_argument("--model", choices=MODELS, default="isnet-anime")
    parser.add_argument("--quality", choices=("1080", "1440", "Original"), default="1440")
    parser.add_argument("--fps", type=int, choices=(30, 60), default=60)
    parser.add_argument("--border", type=int, choices=(-1, 0, 1), default=0)
    parser.add_argument("--at", type=float, default=4.5)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--self-test", action="store_true", help="Verifica recursos locales, sin descargar modelos")
    parser.add_argument("--self-test-model", action="store_true", help="Prueba el modelo integrado")
    parser.add_argument("--list-models", action="store_true", help="Lista modelos disponibles sin descargar")
    parser.add_argument("--backend", choices=("auto", "gpu", "cpu"), default="auto",
                        help="Aceleración de inferencia: auto, gpu, cpu")
    parser.add_argument("--gpu-info", action="store_true", help="Diagnóstico de librerías CUDA sin iniciar el modelo")
    parser.add_argument("--probe-gpu", action="store_true", help="Prueba inferencia CUDA o fallback CPU con el modelo incluido")
    parser.add_argument("--feature-check", action="store_true", help="Verifica CUDA/Real-ESRGAN/modelo incluidos, sin GPU física")
    parser.add_argument("--upscale-engine-check", action="store_true", help="Verifica binario y modelos NCNN Vulkan")
    parser.add_argument("--upscale", action="store_true", help="Mejora la resolución del video con Real-ESRGAN")
    parser.add_argument("--upscale-model", choices=tuple(superres.PRESETS.values()),
                        default="realesr-animevideov3")
    parser.add_argument("--upscale-factor", type=int, choices=superres.SCALES, default=2)
    parser.add_argument("--upscale-mode", choices=superres.MODES, default=superres.DEFAULT_MODE)
    superres.add_controls(parser, "upscale-")
    parser.add_argument("--upscale-preview", type=float, default=None)
    args = parser.parse_args()
    if args.feature_check:
        import onnxruntime as ort
        bundled = accel.capabilities()
        engine = superres.engine_exe()
        anime = mm.ready_path("isnet-anime")
        cuda = "CUDAExecutionProvider" in ort.get_available_providers()
        if not anime or not engine.is_file() or not bundled["cuda_included"] or not cuda:
            raise RuntimeError(
                "Portable incompleto: RTX CUDA, Vulkan o modelo anime no están incluidos. "
                + str({"anime": bool(anime), "vulkan": engine.is_file(),
                       "cuda_dlls": bundled["bundled_cuda_dlls"], "provider": cuda})
            )
        print("UNIFIED FEATURES OK:", "RTX/CUDA", "Vulkan", "isnet-anime offline")
        return
    if args.upscale_engine_check:
        print("Real-ESRGAN Vulkan:", superres.engine_exe())
        return
    if args.upscale:
        if not args.video:
            parser.error("--upscale requiere una ruta de video")
        superres.improve(args.video, scale=args.upscale_factor, model=args.upscale_model,
                         preview_at=args.upscale_preview, mode=args.upscale_mode, **superres.control_values(args))
        return
    if args.gpu_info:
        print("GPU BACKEND:", accel.capabilities())
        return
    if args.probe_gpu:
        session = load_model("isnet-anime", backend="gpu")
        print("PROBE RESULT:", session.inner_session.get_providers())
        return
    if args.list_models:
        for name in MODELS:
            print(name, mm.status(name))
        return
    if args.self_test_model:
        import numpy as np
        session = load_model("isnet-anime", backend="cpu")
        image = np.zeros((64, 64, 3), dtype=np.uint8)
        rgba = process_frame(image, session)
        if rgba.shape != (64, 64, 4):
            raise RuntimeError("Modelo respondió con dimensiones incorrectas")
        print("SELF-TEST MODELO OK")
        return
    if args.self_test:
        import numpy
        from PIL import Image
        ff = ffmpeg_binary()
        hidden = hidden_process_options()
        if sys.platform == "win32":
            assert hidden["creationflags"] & subprocess.CREATE_NO_WINDOW
            assert hidden["startupinfo"].dwFlags & subprocess.STARTF_USESHOWWINDOW
        p = subprocess.run([ff, "-hide_banner", "-encoders"],
                           capture_output=True, text=True, timeout=30,
                           **hidden)
        if p.returncode or "libvpx-vp9" not in p.stdout or "libopus" not in p.stdout:
            raise RuntimeError("FFmpeg incluido no permite codificar VP9 y Opus.")
        print("SELF-TEST OK", VERSION, numpy.__version__, Image.__version__, ff)
        return
    if not args.video:
        desktop()
    elif args.preview:
        make_preview(args.video, args.model, args.quality, args.border, args.at,
                     backend=args.backend)
    else:
        make_webm(args.video, args.model, args.quality, args.fps, args.border,
                  backend=args.backend)


if __name__ == "__main__":
    try:
        entry()
    except (KeyboardInterrupt, InterruptedError):
        sys.exit(130)
    except Exception:
        traceback.print_exc()
        sys.exit(1)
