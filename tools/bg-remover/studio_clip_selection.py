"""v0.7.4: modelo no destructivo de selección temporal, independiente de Qt.

Los tiempos se almacenan en microsegundos enteros para evitar deriva al
editar, guardar y restaurar una selección. No modifica el archivo fuente.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
import math


def _microseconds(seconds: float) -> int:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds):
        raise ValueError("El tiempo debe ser un número finito.")
    return round(seconds * 1_000_000)


@dataclass(frozen=True)
class ClipSelection:
    source_path: str
    duration_us: int
    in_us: int
    out_us: int
    fps_num: int
    fps_den: int = 1

    def __post_init__(self):
        if not self.source_path or not self.source_path.strip():
            raise ValueError("Se requiere una ruta de origen.")
        if self.duration_us <= 0 or self.fps_num <= 0 or self.fps_den <= 0:
            raise ValueError("Duración o FPS inválidos.")
        if not 0 <= self.in_us < self.out_us <= self.duration_us:
            raise ValueError("El rango IN/OUT está fuera del video.")
        if Fraction(self.out_us - self.in_us, 1_000_000) < Fraction(self.fps_den, self.fps_num):
            raise ValueError("El rango debe contener al menos un fotograma.")

    @classmethod
    def from_seconds(cls, source_path: str, duration: float, fps_num: int,
                     fps_den: int = 1, start: float = 0.0,
                     end: float | None = None) -> "ClipSelection":
        duration_us = _microseconds(duration)
        return cls(source_path, duration_us, _microseconds(start),
                   duration_us if end is None else _microseconds(end),
                   fps_num, fps_den)

    @property
    def start_seconds(self) -> float:
        return self.in_us / 1_000_000

    @property
    def end_seconds(self) -> float:
        return self.out_us / 1_000_000

    @property
    def length_seconds(self) -> float:
        return (self.out_us - self.in_us) / 1_000_000

    def with_range(self, start: float, end: float) -> "ClipSelection":
        return replace(self, in_us=_microseconds(start), out_us=_microseconds(end))

    def clamp_playhead(self, seconds: float) -> float:
        return max(self.start_seconds, min(self.end_seconds, _microseconds(seconds) / 1_000_000))

    def to_dict(self) -> dict:
        return {
            "source_path": self.source_path, "duration_us": self.duration_us,
            "in_us": self.in_us, "out_us": self.out_us,
            "fps_num": self.fps_num, "fps_den": self.fps_den,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ClipSelection":
        fields = ("source_path", "duration_us", "in_us", "out_us", "fps_num", "fps_den")
        if not isinstance(data, dict) or any(k not in data for k in fields):
            raise ValueError("Selección guardada incompleta.")
        return cls(**{k: data[k] for k in fields})
