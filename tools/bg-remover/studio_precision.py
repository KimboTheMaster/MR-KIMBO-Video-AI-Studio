"""MR. KIMBO v0.7.3 - Comparación A/B de modelos IA sin reprocesar el video completo.

Los dos modelos reciben EXACTAMENTE el mismo cuadro RGB y ajustes. Exporta
PNG RGBA de cada modelo y vistas visuales (tablero, blanco, negro, alfa y
diferencias) para elegir manualmente; nunca afirma cuál segmenta mejor.
"""
from __future__ import annotations

import gc
from pathlib import Path
from time import perf_counter
import numpy as np
from PIL import Image, ImageDraw, ImageOps

import app as bg
import model_manager as mm
import studio_compare as compare
import studio_quality as quality


SURFACES = ("TABLERO", "BLANCO", "NEGRO", "ALFA", "DIFERENCIAS")


def validate_models(model_a: str, model_b: str) -> tuple[str, str]:
    if model_a not in mm.MODELS or model_b not in mm.MODELS:
        raise ValueError("Selecciona dos modelos IA reconocidos.")
    if model_a == model_b:
        raise ValueError("Selecciona modelos diferentes para comparar.")
    if not mm.is_ready(model_a):
        raise ValueError(f"Modelo A '{model_a}' sin instalar. Consulta Modelos IA.")
    if not mm.is_ready(model_b):
        raise ValueError(f"Modelo B '{model_b}' sin instalar. Consulta Modelos IA.")
    return model_a, model_b


def unique_folder(source: Path) -> Path:
    base = source.with_name(source.stem + "_COMPARACION_MODELOS")
    if not base.exists():
        return base
    for i in range(2, 10000):
        candidate = source.with_name(source.stem + f"_COMPARACION_MODELOS_{i}")
        if not candidate.exists():
            return candidate
    raise RuntimeError("Demasiadas comparaciones previas; elige otro nombre de video.")


def metrics(alpha_a: np.ndarray, alpha_b: np.ndarray) -> dict:
    if alpha_a.shape != alpha_b.shape or alpha_a.ndim != 2:
        raise ValueError("Las máscaras A y B deben tener las mismas dimensiones.")
    difference = np.abs(alpha_a.astype(np.int16) - alpha_b.astype(np.int16))
    return {
        "avg_alpha_delta": float(difference.mean()),
        "changed_pct": float(100 * np.count_nonzero(difference > 25) / difference.size),
        "foreground_a_pct": float(100 * np.count_nonzero(alpha_a >= 128) / alpha_a.size),
        "foreground_b_pct": float(100 * np.count_nonzero(alpha_b >= 128) / alpha_b.size),
    }


def panel(rgba: np.ndarray, surface: str, width: int, height: int) -> Image.Image:
    image = Image.fromarray(rgba, "RGBA")
    if surface == "ALFA":
        image = Image.fromarray(rgba[:, :, 3], "L").convert("RGB")
    else:
        if surface == "TABLERO":
            background = compare.checkerboard(rgba.shape[1], rgba.shape[0], tile=32)
        else:
            background = Image.new("RGB", (rgba.shape[1], rgba.shape[0]),
                                   "white" if surface == "BLANCO" else "black")
        background.paste(image, (0, 0), image)
        image = background
    return ImageOps.contain(image, (width, height), Image.Resampling.LANCZOS)


def side_by_side(a: np.ndarray, b: np.ndarray, model_a: str, model_b: str,
                 surface: str, *, max_panel=800) -> Image.Image:
    if (a.ndim != 3 or a.shape[-1] != 4 or a.dtype != np.uint8
            or b.shape != a.shape or b.dtype != np.uint8):
        raise ValueError("Los dos resultados deben ser RGBA uint8 de igual tamaño.")
    if surface not in SURFACES:
        raise ValueError("Fondo de comparación desconocido.")
    height, width = a.shape[:2]
    panel_w = max(180, min(max_panel, width))
    panel_h = max(110, min(900, round(height * panel_w / width)))
    gap, top, bottom = 12, 54, 34
    canvas = Image.new("RGB", (2*panel_w + 3*gap, panel_h + top + bottom),
                       (17, 23, 33))
    draw = ImageDraw.Draw(canvas)
    if surface == "DIFERENCIAS":
        diff = np.abs(a[:, :, 3].astype(np.int16) - b[:, :, 3].astype(np.int16)).astype(np.uint8)
        # Igual imagen diferencial en ambos paneles para un diagnóstico claro.
        view = np.zeros((height, width, 3), np.uint8)
        view[:, :, 0] = diff
        view[:, :, 1] = (diff // 4).astype(np.uint8)
        left = right = ImageOps.contain(Image.fromarray(view, "RGB"),
                                       (panel_w, panel_h), Image.Resampling.NEAREST)
    else:
        left, right = panel(a, surface, panel_w, panel_h), panel(b, surface, panel_w, panel_h)
    for x, rendered in ((gap, left), (panel_w+2*gap, right)):
        canvas.paste(rendered, (x+(panel_w-rendered.width)//2,
                                top+(panel_h-rendered.height)//2))
    draw.text((gap+6, 14), "MODELO A  /  " + model_a, fill=(221, 236, 248))
    draw.text((panel_w+2*gap+6, 14), "MODELO B  /  " + model_b, fill=(124, 232, 185))
    draw.text((gap+6, top+panel_h+9),
              "MISMO CUADRO · " + surface + " · comparar detalles; no hay ganador automático",
              fill=(173, 188, 208))
    return canvas


def compare_models(source: str, model_a: str, model_b: str, quality_preset: str,
                   border: int, at: float, *, backend="auto", feather=0, dehalo=0,
                   temporal=1, spill=0, fade_in=False, fade_out=False,
                   fade_duration=0.6, fade_audio=False,
                   start_time=None, end_time=None, preview_fps=30,
                   report=print, stop=None, transition_in="fade", transition_out="fade") -> dict:
    """Dos inferencias secuenciales de un mismo cuadro, sin tocar fuente ni export.

    No descarga modelos automáticamente: se exige que el usuario los instale
    mediante el gestor. En GPU carga B solo después de liberar sesión A.
    """
    import math
    src = Path(source).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(str(src))
    validate_models(model_a, model_b)
    quality.validate_transition(fade_duration, fade_in, fade_out, fade_audio,
                                transition_in=transition_in, transition_out=transition_out)
    if not math.isfinite(float(at)):
        raise ValueError("Momento de comparación no válido.")
    w0, h0, duration = bg.video_details(src)
    w, h = bg.dimensions(w0, h0, quality_preset)
    start = 0.0 if start_time is None else max(0.0, float(start_time))
    end = duration if end_time is None else min(duration, float(end_time))
    if not 0 <= start < end <= duration or not math.isfinite(start) or not math.isfinite(end):
        raise ValueError("El rango IN/OUT no es válido.")
    second = min(max(start, float(at)), max(start, end - 0.001))
    rate = float(preview_fps)
    if not 1 <= rate <= 240 or not math.isfinite(rate):
        raise ValueError("FPS de previsualización fuera de rango.")
    if stop is not None and stop.is_set():
        raise InterruptedError("Comparación cancelada.")
    report(f"COMPARACION IA: cuadro único a {second:.3f}s, resolución {w}x{h}.")
    rgb = bg.grab_frame(src, w, h, second)
    bg.preview_sessions.clear()
    result = {}
    timings = {}
    for which, model in (("A", model_a), ("B", model_b)):
        if stop is not None and stop.is_set():
            raise InterruptedError("Comparación cancelada.")
        session = None
        try:
            report(f"COMPARACION IA: ejecutando {which} = {model}")
            session = bg.load_model(model, report, backend=backend)
            started = perf_counter()
            rgba = bg.process_frame(rgb, session, border=border, feather=feather,
                                    dehalo=dehalo, temporal=temporal, spill=spill)
            seconds = perf_counter() - started
            inner = getattr(session, "inner_session", None)
            providers = inner.get_providers() if inner is not None else ()
            del inner
            engine = {"CUDAExecutionProvider": "CUDA", "CPUExecutionProvider": "CPU"}.get(
                providers[0] if providers else None, "motor sin confirmar")
            timings[which] = {"seconds": seconds, "engine": engine}
            if rgba.shape != (h, w, 4) or rgba.dtype != np.uint8:
                raise RuntimeError("El modelo devolvió una máscara de forma o tipo incorrectos.")
            if fade_in or fade_out:
                total = max(1, round((end-start)*rate))
                position = min(total-1, max(0, round((second-start)*rate)))
                rgba = quality.apply_alpha_transition(
                    rgba, position, total, rate, duration=fade_duration,
                    fade_in=fade_in, fade_out=fade_out, transition_in=transition_in, transition_out=transition_out)
            result[which] = rgba.copy()
        finally:
            del session
            gc.collect()
    if stop is not None and stop.is_set():
        raise InterruptedError("Comparación cancelada.")
    diff = metrics(result["A"][:, :, 3], result["B"][:, :, 3])
    folder = unique_folder(src)
    folder.mkdir(parents=False, exist_ok=False)
    files = {}
    for which in ("A", "B"):
        name = folder / f"ALFA_MODELO_{which}.png"
        Image.fromarray(result[which], "RGBA").save(name)
        files[which] = name
    for surface in SURFACES:
        name = folder / (surface + ".png")
        side_by_side(result["A"], result["B"], model_a, model_b, surface).save(name)
        files[surface] = name
        report(f"COMPARACION A/B {surface}: {name}")
    report(f"METRICAS A/B: {diff['changed_pct']:.2f}% de píxeles alfa varían más de 25/255 "
           f"(A {diff['foreground_a_pct']:.1f}% vs B {diff['foreground_b_pct']:.1f}% cobertura). "
           "Es diferencia, no un indicador de calidad.")
    report(f"COMPARACION A/B LISTA: {folder}")
    times = " · ".join(f"{which} {data['seconds']:.2f} s ({data['engine']})" for which, data in timings.items())
    report(f"TIEMPOS A/B: {times} por fotograma, sin contar la carga del modelo.")
    return {"files": files, "models": (model_a, model_b), "metrics": diff, "timings": timings}
