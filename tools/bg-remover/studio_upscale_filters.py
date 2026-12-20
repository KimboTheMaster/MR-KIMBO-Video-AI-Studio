"""Optional RGB filters for upscaling. Alpha never passes through these filters."""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageChops, ImageFilter


def clean_compression(rgb: Image.Image) -> Image.Image:
    """Smooth small discontinuities, protecting high-contrast lines and chroma edges."""
    blur = rgb.filter(ImageFilter.GaussianBlur(1.15))
    residual = ImageChops.difference(rgb, blur)
    r, g, b = residual.split()
    edge = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mask = edge.point(lambda x: max(0, 180 - x * 11)).filter(ImageFilter.MinFilter(3))
    return Image.composite(blur, rgb, mask)


def sharpen(rgb: Image.Image) -> Image.Image:
    """Limited luminance high pass, bounded by local extrema in each channel."""
    y = rgb.convert("L")
    detail = ImageChops.subtract(y, y.filter(ImageFilter.GaussianBlur(1.1)), offset=128)
    # Do not boost tiny fluctuations or lines already at high contrast.
    lut = []
    for i in range(-128, 128):
        gain = min(1, max(0, (abs(i) - 1) / 4), max(0, (48 - abs(i)) / 30))
        lut.append(128 + round(0.48 * i * gain))
    offset = np.asarray(detail.point(lut))
    source = np.asarray(rgb)
    result = np.empty_like(source)
    for start in range(0, rgb.height, 128):
        stop = min(start + 128, rgb.height)
        block = source[start:stop].astype(np.int16)
        lo, hi = block.copy(), block.copy()
        for delta in (-1, 1):
            first, last = max(start, -delta), min(stop, rgb.height - delta)
            pos = slice(first - start, last - start)
            neighbor = source[first + delta:last + delta]
            np.minimum(lo[pos], neighbor, out=lo[pos])
            np.maximum(hi[pos], neighbor, out=hi[pos])
        np.minimum(lo[:, 1:], block[:, :-1], out=lo[:, 1:])
        np.minimum(lo[:, :-1], block[:, 1:], out=lo[:, :-1])
        np.maximum(hi[:, 1:], block[:, :-1], out=hi[:, 1:])
        np.maximum(hi[:, :-1], block[:, 1:], out=hi[:, :-1])
        block += offset[start:stop, :, None].astype(np.int16) - 128
        result[start:stop] = np.clip(block, lo, hi)
    return Image.fromarray(result)


class TemporalDetail:
    """Blend only the reconstructed detail in unchanged regions, never accumulated history."""

    def __init__(self):
        self.previous = None

    def apply(self, reference: Image.Image, result: Image.Image, alpha=None):
        old = self.previous
        self.previous = (reference, result, alpha)
        if old is None or old[0].size != reference.size:
            return result
        prev_ref, prev_result, prev_alpha = old
        diff = ImageChops.difference(reference, prev_ref)
        r, g, b = diff.split()
        change = ImageChops.lighter(ImageChops.lighter(r, g), b)
        if alpha is not None and prev_alpha is not None:
            change = ImageChops.lighter(change, ImageChops.difference(alpha, prev_alpha))
        # A cut resets all weights, even in areas with a similar background.
        if np.mean(np.asarray(change)) >= 25:
            return result
        confidence = change.point(lambda v: max(0, 102 - v * 9)).filter(ImageFilter.MinFilter(3))
        weights = np.asarray(confidence)
        now, base = np.asarray(result), np.asarray(reference)
        then, prior = np.asarray(prev_result), np.asarray(prev_ref)
        out = np.empty_like(now)
        for i in range(0, result.height, 128):
            sl = slice(i, i + 128)
            detail = then[sl].astype(np.int16) - prior[sl]
            detail -= now[sl].astype(np.int16) - base[sl]
            # Cap the correction at about five levels and reject divergent detail.
            weight = np.where(np.max(np.abs(detail), axis=2) <= 24, weights[sl], 0)
            correction = (np.clip(detail, -12, 12) * weight[:, :, None] + 127) // 255
            out[sl] = np.clip(now[sl] + correction, 0, 255)
        return Image.fromarray(out)
