"""Calidad opcional de recortes Anime/MMD (v0.7.2).

Descontaminación conservadora de pantalla verde. Solo actúa donde hay
evidencia de un fondo verde REAL y de un borde semitransparente; no cambia
el canal alfa ni calcula de nuevo la máscara. Desactivado por defecto.
"""
from __future__ import annotations

import numpy as np

WEBM_QUALITIES = {26: "Equilibrada (v0.7.1)", 22: "Alta calidad", 18: "Máxima calidad"}


def validate_crf(value: int) -> int:
    """Evita valores externos inesperados y conserva el CRF 26 anterior."""
    if type(value) is not int or value not in WEBM_QUALITIES:
        raise ValueError("Calidad WebM: elige 26, 22 o 18.")
    return value


def clean_green_spill(rgba: np.ndarray, source_rgb: np.ndarray, strength: int = 0) -> np.ndarray:
    """Reduce contaminación VERDE únicamente en bordes con contexto de fondo.

    - El original nunca se modifica.
    - Alfa y píxeles totalmente opacos son idénticos.
    - No afecta pelo aislado sin un interior opaco cercano.
    - Solo aplica si predomina verde real entre las zonas transparentes.
    - Requiere la selección explícita de intensidad 1 o 2.
    """
    if type(strength) is not int or strength not in (0, 1, 2):
        raise ValueError("Limpieza verde: utiliza nivel 0, 1 o 2.")
    if (not isinstance(rgba, np.ndarray) or not isinstance(source_rgb, np.ndarray)
            or rgba.dtype != np.uint8 or source_rgb.dtype != np.uint8
            or rgba.ndim != 3 or source_rgb.ndim != 3
            or rgba.shape[-1] != 4 or source_rgb.shape[-1] != 3
            or rgba.shape[:2] != source_rgb.shape[:2]):
        raise ValueError("Limpieza verde requiere imágenes RGBA/RGB uint8 del mismo tamaño.")

    output = rgba.copy()
    if not strength:
        return output

    a = rgba[:, :, 3]
    transparent = a <= 8
    if np.count_nonzero(transparent) < max(8, int(a.size * 0.002)):
        return output

    # Comparaciones enteras: no contaminar el cálculo por desbordes uint8.
    src = source_rgb.astype(np.int16)
    bg_green = ((src[:, :, 1] >= 75)
                & (src[:, :, 1] >= src[:, :, 0] + 38)
                & (src[:, :, 1] >= src[:, :, 2] + 32))
    green_clear = bg_green & transparent
    if np.count_nonzero(green_clear) / np.count_nonzero(transparent) < 0.60:
        return output

    # Solo trabajar junto a verde transparente Y a interior sólido.
    from scipy.ndimage import uniform_filter
    near_green = uniform_filter(green_clear.astype(np.float32), size=5, mode="nearest")
    near_solid = uniform_filter((a >= 240).astype(np.float32), size=5, mode="nearest")
    out = output[:, :, :3].astype(np.int16)
    strongest_other = np.maximum(out[:, :, 0], out[:, :, 2])
    extra_green = out[:, :, 1] - strongest_other
    valid = ((a >= 15) & (a <= 230) & bg_green
             & (near_green >= (1 / 25 - 1e-5))
             & (near_solid >= (2 / 25 - 1e-5))
             & (extra_green > 14))

    if valid.any():
        # Reducir solo el EXCESO verde, sin inventar nuevos colores ni
        # tocar rojos/azules. Nivel 1 deja más verde que nivel 2.
        amount = 0.40 if strength == 1 else 0.68
        reduction = np.maximum(0, extra_green - 10) * amount
        g = out[:, :, 1]
        g[valid] = np.clip(np.rint(g[valid] - reduction[valid]), 0, 255).astype(np.int16)
        output[:, :, 1] = g.astype(np.uint8)
    return output

# Desvanecimiento para recortes transparentes. El control actúa SOLAMENTE
# sobre alfa (no hacia negro), sin modificar nunca los buffers de origen.
import math

TRANSITION_STYLES = {
    "fade": "Fundido",
    "wipe_x": "Barrido horizontal",
    "wipe_y": "Barrido vertical",
    "iris": "Iris circular",
}


def validate_transition(duration=0.6, fade_in=True, fade_out=True, fade_audio=True,
                        *, transition_in="fade", transition_out="fade"):
    if type(duration) not in (int, float) or not math.isfinite(duration) or not 0 <= duration <= 5:
        raise ValueError("La duración del desvanecimiento debe estar entre 0 y 5 segundos.")
    for key, value in (("Entrada", fade_in), ("Salida", fade_out), ("Audio", fade_audio)):
        if type(value) is not bool:
            raise ValueError(key + ": el ajuste debe ser activado o desactivado.")
    for style in (transition_in, transition_out):
        if not isinstance(style, str) or style not in TRANSITION_STYLES:
            raise ValueError("Estilo de transición no admitido.")
    return float(duration), fade_in, fade_out, fade_audio


def effective_fade(duration: float, clip_seconds: float) -> float:
    """Ajusta simétricamente a clips cortos, para evitar dos fades superpuestos."""
    if clip_seconds <= 0:
        raise ValueError("El fragmento debe tener duración positiva.")
    return min(float(duration), float(clip_seconds) / 2.0)


def transition_progress(second: float, clip_seconds: float, duration=0.6,
                        fade_in=True, fade_out=True) -> tuple[float, float]:
    """Visible fraction for each end, on the timeline relative to IN."""
    validate_transition(duration, fade_in, fade_out, True)
    d = effective_fade(duration, clip_seconds)
    if d <= 0:
        return 1.0, 1.0
    time = min(max(float(second), 0.0), float(clip_seconds))
    return (min(1.0, time / d) if fade_in else 1.0,
            min(1.0, (clip_seconds - time) / d) if fade_out else 1.0)


def transition_gain(second: float, clip_seconds: float, duration=0.6,
                    fade_in=True, fade_out=True) -> float:
    """Linear gain for audio and the original dissolve."""
    return min(transition_progress(second, clip_seconds, duration, fade_in, fade_out))


def transition_at(second: float, clip_seconds: float, duration=0.6, fade_in=True, fade_out=True,
                  *, transition_in="fade", transition_out="fade") -> tuple[str, float, bool]:
    entry, exit = transition_progress(second, clip_seconds, duration, fade_in, fade_out)
    return (transition_in, entry, False) if entry < exit else (transition_out, exit, True)


def transition_region(style: str, progress: float, width: float, height: float,
                      *, outgoing=False) -> tuple[float, float, float, float]:
    """Visible rectangle, or the bounding square of the visible iris."""
    if style == "wipe_x":
        return (width * (1 - progress) if outgoing else 0), 0, width * progress, height
    if style == "wipe_y":
        return 0, (height * (1 - progress) if outgoing else 0), width, height * progress
    if style == "iris":
        diameter = math.hypot(width, height) * progress
        return (width - diameter) / 2, (height - diameter) / 2, diameter, diameter
    raise ValueError("La transición no tiene una región espacial.")


def apply_alpha_transition(rgba: np.ndarray, frame_index: int, total_frames: int,
                           fps: float, *, duration=0.6, fade_in=True, fade_out=True,
                           transition_in="fade", transition_out="fade") -> np.ndarray:
    """Reveal the existing alpha mask while keeping RGB and the input untouched."""
    if not isinstance(rgba, np.ndarray) or rgba.ndim != 3 or rgba.shape[2] != 4 or rgba.dtype != np.uint8:
        raise ValueError("Se requiere un fotograma RGBA uint8.")
    if type(frame_index) is not int or type(total_frames) is not int or total_frames <= 0 or not 0 <= frame_index < total_frames:
        raise ValueError("Índice de fotograma fuera de rango.")
    if not math.isfinite(float(fps)) or float(fps) <= 0:
        raise ValueError("FPS no válidos.")
    validate_transition(duration, fade_in, fade_out,
                        transition_in=transition_in, transition_out=transition_out)
    output = rgba.copy()
    if total_frames == 1 or duration == 0 or not (fade_in or fade_out):
        return output
    # Para la muestra final de un video CFR, la referencia es (N-1)/FPS.
    # Asegura ganancia 0 en primer y último cuadro sin introducir cuadros negros.
    span = (total_frames - 1) / float(fps)
    style, progress, outgoing = transition_at(frame_index / float(fps), span, duration, fade_in, fade_out,
                                              transition_in=transition_in, transition_out=transition_out)
    alpha = output[..., 3]
    if progress <= 0:
        alpha.fill(0)
    elif progress < 1:
        if style == "fade":
            alpha[:] = np.rint(alpha.astype(np.float32) * progress)
        else:
            height, width = alpha.shape
            x, y, rw, rh = transition_region(style, progress, width, height, outgoing=outgoing)
            if style == "iris":
                rows, columns = np.ogrid[:height, :width]
                outside = (columns + .5 - (x + rw / 2)) ** 2 + (rows + .5 - (y + rh / 2)) ** 2 > (rw / 2) ** 2
                alpha[outside] = 0
            else:
                left, top = math.ceil(x - .5), math.ceil(y - .5)
                right, bottom = math.ceil(x + rw - .5), math.ceil(y + rh - .5)
                alpha[:top, :] = 0
                alpha[bottom:, :] = 0
                alpha[:, :left] = 0
                alpha[:, right:] = 0
    return output


# Preserve callers that only use the original dissolve.
apply_alpha_fade = apply_alpha_transition


def audio_fade_filter(clip_seconds: float, duration=0.6, fade_in=True,
                      fade_out=True, fade_audio=True) -> str | None:
    """Filtro AFade de FFmpeg sobre la pista recortada, conservando sincronía."""
    validate_transition(duration, fade_in, fade_out, fade_audio)
    if not fade_audio or not (fade_in or fade_out) or duration <= 0:
        return None
    d = effective_fade(duration, clip_seconds)
    if d <= 0:
        return None
    effects = ["asetpts=PTS-STARTPTS"]
    if fade_in:
        effects.append(f"afade=t=in:st=0:d={d:.6f}")
    if fade_out:
        effects.append(f"afade=t=out:st={max(0.0, clip_seconds-d):.6f}:d={d:.6f}")
    return ",".join(effects)


def export_audio_gain(manual_db: float, loudness_lufs: float, true_peak_dbtp: float) -> float:
    """Apply the stricter reduction while respecting the manual gain range."""
    return max(-24.0, min(manual_db, -12.0 - loudness_lufs, -2.5 - true_peak_dbtp))


def audio_delivery_filter(gain_db: float = 0, protect_peaks: bool = False) -> str | None:
    """Reduce audio gain and optionally leave headroom before Opus encoding."""
    if type(gain_db) not in (int, float) or not math.isfinite(gain_db) or not -24 <= gain_db <= 0:
        raise ValueError("La ganancia de audio debe estar entre −24 y 0 dB.")
    if type(protect_peaks) is not bool:
        raise ValueError("El control de picos debe estar activado o desactivado.")
    effects = [f"volume={gain_db:.3f}dB"] if gain_db else []
    if protect_peaks:
        # Oversample and leave 2.5 dB of headroom for Opus. Disable automatic makeup gain.
        effects.extend(("aresample=192000",
                        "alimiter=limit=0.749894:attack=5:release=50:level=0:latency=1",
                        "aresample=48000"))
    return ",".join(effects) if effects else None
