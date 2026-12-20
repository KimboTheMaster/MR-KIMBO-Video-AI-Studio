"""Métricas verificables para exportación e inferencia de Video AI Studio.

Mide la velocidad real del procesamiento de fotogramas, no los FPS del video
ni el tiempo total de codificación final. No requiere GPU ni archivos externos.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import time


def duration_text(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "calculando"
    n = round(seconds)
    hours, remainder = divmod(n, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


@dataclass
class ProcessingMeter:
    """FPS de flujo, porcentaje aproximado y ETA de cuadros, sin ocultar finalización."""

    total_frames: float
    started: float = field(default_factory=time.monotonic)

    _last_sample: tuple | None = field(default=None, init=False, repr=False)
    _recent_fps: float | None = field(default=None, init=False, repr=False)

    def reset_rate(self):
        """Discard historical rate after a backend transition."""
        self._last_sample = None
        self._recent_fps = None

    def snapshot(self, processed: int, now: float | None = None) -> dict:
        now = time.monotonic() if now is None else now
        elapsed = max(0.0, now - self.started)
        processed = max(0, int(processed))
        speed = (processed / elapsed) if elapsed > 0 else 0.0
        pct = min(99.9, 100.0 * processed / max(1, self.total_frames))
        left = max(0.0, self.total_frames - processed)
        if self._last_sample is None:
            self._last_sample = (processed, now)
        else:
            old_count, old_time = self._last_sample
            if processed > old_count and now > old_time:
                rate = (processed - old_count) / (now - old_time)
                self._recent_fps = rate if self._recent_fps is None else 0.5 * rate + 0.5 * self._recent_fps
                self._last_sample = (processed, now)
        recent = self._recent_fps if self._recent_fps is not None else speed
        eta = (left / recent) if processed > 0 and recent > 0 else None
        return {
            "frames": processed,
            "elapsed_s": elapsed,
            "fps": speed,
            "recent_fps": recent,
            "percent": pct,
            "remaining_s": eta,
        }

    def format(self, processed: int, now: float | None = None) -> str:
        data = self.snapshot(processed, now)
        return (
            f"PROGRESO {data['percent']:5.1f}% | cuadro {processed} "
            f"| {duration_text(data['elapsed_s'])} transcurrido "
            f"| {data['recent_fps']:.2f} cuadros/s recientes "
            f"| ETA fotogramas {duration_text(data['remaining_s'])}"
        )
