"""Experimental bounded matting for opt-in single-frame previews."""
import numpy as np

MAX_PIXELS = 262_144
SUBJECT_MARGIN = 12


def precision_matte(rgb, rgba, *, max_pixels=MAX_PIXELS, solver=None):
    """Return candidate RGBA or None when the input is unsuitable.

    No implicit resizing or model download. Keep known opaque/transparent
    pixels intact. The pixel cap bounds input size, not solver runtime.
    """
    if (rgb.dtype != np.uint8 or rgba.dtype != np.uint8
            or rgb.ndim != 3 or rgba.ndim != 3
            or rgb.shape[2] != 3 or rgba.shape[2] != 4
            or rgb.shape[:2] != rgba.shape[:2]):
        raise ValueError("RGB/RGBA uint8 required")
    alpha = rgba[:, :, 3]
    if alpha.size > max_pixels or min(alpha.shape) < 5:
        return None
    from scipy.ndimage import binary_erosion
    structure = np.ones((3, 3), bool)
    fg = binary_erosion(alpha >= 245, structure=structure, border_value=1)
    bg = binary_erosion(alpha <= 10, structure=structure, border_value=1)
    unknown = ~(fg | bg)
    if not fg.any() or not bg.any() or not unknown.any():
        return None
    trimap = np.full(alpha.shape, 0.5, dtype=np.float64)
    trimap[fg] = 1
    trimap[bg] = 0
    if solver is None:
        from pymatting import estimate_alpha_cf
        solver = estimate_alpha_cf
    result = np.asarray(solver(rgb.astype(np.float64) / 255, trimap))
    if result.shape != alpha.shape or not np.isfinite(result).all():
        raise ValueError("Invalid matting result")
    out = rgba.copy()
    out[:, :, 3][unknown] = np.rint(np.clip(result[unknown], 0, 1)*255).astype(np.uint8)
    return out


def _subject_region(alpha, max_pixels):
    foreground = alpha > 10
    rows = np.flatnonzero(foreground.any(axis=1))
    cols = np.flatnonzero(foreground.any(axis=0))
    if not rows.size:
        return None
    top = max(0, int(rows[0]) - SUBJECT_MARGIN)
    bottom = min(alpha.shape[0], int(rows[-1]) + SUBJECT_MARGIN + 1)
    left = max(0, int(cols[0]) - SUBJECT_MARGIN)
    right = min(alpha.shape[1], int(cols[-1]) + SUBJECT_MARGIN + 1)
    if (bottom - top) * (right - left) > max_pixels:
        return None
    return slice(top, bottom), slice(left, right)


def preview_matte(rgb, rgba, report=print, *, max_pixels=MAX_PIXELS, solver=None):
    """Keep the baseline on unsuitable input or solver failure."""
    try:
        region = None
        if rgba.shape[0] * rgba.shape[1] > max_pixels:
            region = _subject_region(rgba[:, :, 3], max_pixels)
            if region is None:
                report(f"Precision Matting omitido: región fuera del límite de {max_pixels} píxeles o sin sujeto.")
                return rgba
        candidate = precision_matte(
            rgb if region is None else rgb[region],
            rgba if region is None else rgba[region],
            max_pixels=max_pixels, solver=solver,
        )
    except Exception as exc:
        report(f"Precision Matting omitido: {type(exc).__name__}; máscara original conservada.")
        return rgba
    if candidate is None:
        report("Precision Matting omitido: máscara sin regiones suficientes.")
        return rgba
    if region is not None:
        result = rgba.copy()
        result[region] = candidate
        report(f"Precision Matting experimental aplicado en región de {candidate.shape[1]}×{candidate.shape[0]} px (solo vista previa).")
        return result
    report("Precision Matting experimental aplicado (solo vista previa).")
    return candidate
