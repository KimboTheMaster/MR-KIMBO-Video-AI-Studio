"""Refinamiento opcional de alfa para anime/MMD.

Sin modelos externos ni instalación adicional. Los controles '0' preservan los
resultados anteriores. La corrección de halos utiliza solo píxeles sólidos
cercanos: conserva mechones aislados que carecen de un interior opaco.
El filtrado temporal se aplica solo en áreas casi estáticas y se suspende
ante cambios grandes de escena. No implementa flujo óptico ni inventa cabello.
"""
from __future__ import annotations

import numpy as np

LEVELS = (0, 1, 2)


def refine_rgba(
    rgba: np.ndarray,
    rgb: np.ndarray,
    previous_alpha: np.ndarray | None = None,
    previous_rgb: np.ndarray | None = None,
    *,
    feather: int = 0,
    dehalo: int = 0,
    temporal: int = 1,
    spill: int = 0,
) -> np.ndarray:
    """Devuelve RGBA nuevo (uint8), sin modificar los buffers del llamador.

    feather: 0 sin cambios, 1 suavizado leve, 2 suavizado mayor de alfa parcial.
    dehalo: 0 sin cambios, 1/2 corrección moderada del color cerca del contorno.
    temporal: 0 sin mezcla, 1 mezcla existente (12%) en zonas estáticas,
              2 mezcla 22% con detección de cambios de escena y saltos de alfa.
    """
    for key, level in (("Suavidad", feather), ("Antihalos", dehalo), ("Temporal", temporal),
                       ("Pantalla verde", spill)):
        if type(level) is not int or level not in LEVELS:
            raise ValueError(f"{key}: selecciona un nivel 0, 1 o 2.")
    if (
        rgba.dtype != np.uint8 or rgb.dtype != np.uint8 or rgba.ndim != 3
        or rgb.ndim != 3 or rgba.shape[:2] != rgb.shape[:2]
        or rgba.shape[2] != 4 or rgb.shape[2] != 3
    ):
        raise ValueError("Se requieren imágenes RGB y RGBA uint8 de dimensiones iguales.")
    if (previous_alpha is None) != (previous_rgb is None):
        raise ValueError("El histórico temporal debe incluir RGB y alfa, o ninguno.")
    if previous_alpha is not None and (
        previous_alpha.shape != rgba.shape[:2]
        or previous_alpha.dtype != np.uint8
        or previous_rgb.shape != rgb.shape
        or previous_rgb.dtype != np.uint8
    ):
        raise ValueError("El histórico temporal no coincide con las dimensiones.")

    output = rgba.copy()
    alpha = output[:, :, 3]

    # Temporal: solo píxeles estáticos para no dejar siluetas fantasma.
    # El nivel 1 preserva exactamente el blend 0.88/0.12 de la beta anterior.
    if temporal and previous_alpha is not None:
        # Accumulate channel differences in a single float32 plane instead
        # of allocating full RGB int16 and float64 intermediate arrays.
        diff = np.zeros(alpha.shape, dtype=np.float32)
        for channel in range(3):
            delta = rgb[:, :, channel].astype(np.int16)
            delta -= previous_rgb[:, :, channel]
            np.abs(delta, out=delta)
            diff += delta
        diff /= 3.0
        if not (temporal == 2 and float(diff.mean(dtype=np.float64)) > 36.0):
            still = diff < (14 if temporal == 1 else 10)
            weight = 0.12 if temporal == 1 else 0.22
            if temporal == 2:
                # Do not blend extreme opacity reversals: these can be moving
                # silhouettes even when foreground and background look alike.
                # Reject only transitions between nearly transparent and
                # nearly opaque pixels. Partial-alpha flicker must still
                # benefit from smoothing even when its amplitude is large.
                extreme = ((alpha <= 16) & (previous_alpha >= 239)) | (
                    (alpha >= 239) & (previous_alpha <= 16)
                )
                still &= ~extreme
            alpha[still] = np.clip(
                (1.0 - weight) * alpha[still] + weight * previous_alpha[still],
                0, 255,
            ).astype(np.uint8)

    if not feather and not dehalo:
        if spill:
            from studio_quality import clean_green_spill
            return clean_green_spill(output, rgb, spill)
        return output

    # Importación diferida: el recorte predeterminado sin retoque no hace filtros
    # adicionales ni crea grandes matrices temporales en CPU.
    from scipy.ndimage import gaussian_filter, uniform_filter

    # La referencia es el interior sólido. Los mechones aislados,
    # sin vecino opaco, se dejan completamente intactos.
    solid = alpha >= 235
    neighborhood = uniform_filter(solid.astype(np.float32),
                                  size=3, mode="nearest")
    if feather:
        mask = ((alpha >= 6) & (alpha <= 249)
                & (neighborhood >= (1 / 9 - 1e-5)))
        if mask.any():
            softened = gaussian_filter(alpha.astype(np.float32),
                                       sigma=0.55 if feather == 1 else 0.85,
                                       mode="nearest")
            amount = 0.28 if feather == 1 else 0.50
            if feather == 2:
                # Protect high-contrast source edges from alpha blur. Use one
                # float32 plane per channel, not a full RGB float tensor.
                from scipy.ndimage import maximum_filter, minimum_filter
                contrast = np.zeros(alpha.shape, dtype=np.float32)
                for channel in range(3):
                    plane = rgb[:, :, channel]
                    span = maximum_filter(plane, size=3, mode="nearest")
                    span -= minimum_filter(plane, size=3, mode="nearest")
                    np.maximum(contrast, span, out=contrast)
                # Smooth low-contrast regions normally; retain at least 90%
                # of the original alpha at strong source edges.
                amount = 0.50 - 0.40 * np.clip(contrast[mask] / 64.0, 0, 1)
            alpha[mask] = np.clip(
                (1 - amount) * alpha[mask] + amount * softened[mask],
                0, 255,
            ).astype(np.uint8)

    if dehalo:
        # Solo corregir RGB del contorno junto a al menos dos píxeles sólidos.
        # No encoger la máscara ni repintar pelo aislado o translúcido.
        edge = (alpha >= 16) & (alpha <= 225) & (neighborhood >= (2 / 9 - 1e-5))
        if edge.any():
            opacity = 0.28 if dehalo == 1 else 0.52
            if dehalo == 2:
                # Preserve color in nearly opaque fine details. Stronger
                # correction is reserved for lower-opacity boundary pixels.
                opacity = 0.52 * np.clip((235.0 - alpha[edge]) / 160.0, 0.15, 1.0)
            for channel in range(3):
                values = output[:, :, channel]
                center_rgb = uniform_filter(
                    values.astype(np.float32) * solid, size=3, mode="nearest"
                ) / np.maximum(neighborhood, 1e-5)
                values[edge] = np.clip(
                    (1 - opacity) * values[edge] + opacity * center_rgb[edge],
                    0, 255,
                ).astype(np.uint8)
    if spill:
        from studio_quality import clean_green_spill
        return clean_green_spill(output, rgb, spill)
    return output
