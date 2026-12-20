"""Timeline real de Video AI Studio: rango IN/OUT, fotogramas y exportación.

No usa el reproductor predeterminado de Windows ni paquetes externos para dibujar.
Las miniaturas se decodifican con libvpx para WebM alfa; la exportación exacta
recodifica los cuadros seleccionados y sincroniza la pista de audio. El original
siempre se conserva y las ventanas CMD se ocultan en Windows.
"""
from __future__ import annotations

from collections import OrderedDict
import io
import math
import os
from pathlib import Path
import subprocess
import threading

from PySide6.QtCore import Qt, QPoint, QRect, QThread, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygon, QFont
from PySide6.QtWidgets import QWidget
from PIL import Image, ImageDraw

import studio_review as review
import studio_compare as compare
import upscale_video as video


STOP = threading.Event()


def interval(duration: float, start: float | None = None,
             end: float | None = None, *, fps: float = 30.0) -> tuple[float, float]:
    """Verifica IN/OUT en segundos y los devuelve sin mutar fuentes."""
    if not math.isfinite(float(duration)) or duration <= 0:
        raise ValueError("El video no tiene duración válida.")
    lo = 0.0 if start is None else float(start)
    hi = float(duration) if end is None else float(end)
    if not all(map(math.isfinite, (lo, hi))):
        raise ValueError("Los puntos de corte deben ser números finitos.")
    frame = 1.0 / max(1, min(240, float(fps)))
    if lo < -0.0001 or hi > duration + 0.0001 or hi - lo < frame - 1e-4:
        raise ValueError("Selecciona un intervalo válido de al menos un fotograma.")
    return max(0.0, lo), min(float(duration), hi)


def timecode(seconds: float) -> str:
    t = max(0, round(float(seconds) * 1000))
    return f"{t // 3600000:02d}:{t // 60000 % 60:02d}:{t // 1000 % 60:02d}.{t % 1000:03d}"


def output_path(source: Path, *, alpha: bool) -> Path:
    ext = ".webm" if alpha else ".mp4"
    candidate = source.with_name(source.stem + "_RECORTADO" + ext)
    for n in range(1, 10000):
        if not candidate.exists():
            return candidate
        candidate = source.with_name(source.stem + f"_RECORTADO ({n + 1})" + ext)
    raise RuntimeError("No quedan nombres de archivo libres.")


def export_clip(source: str, start_time: float, end_time: float,
                report=print, stop=STOP) -> Path:
    """Corta con precisión de fotograma transcodificando, nunca copia GOPs a ciegas."""
    path = Path(source).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(str(path))
    info = video.media_info(path)
    start, end = interval(info["duration"], start_time, end_time, fps=info["fps"])
    duration = end - start
    alpha = bool(info["alpha"])
    if alpha and info["codec"] not in ("vp8", "vp9"):
        raise ValueError("Solo se admiten WebM transparentes VP8/VP9.")
    result = output_path(path, alpha=alpha)
    part = result.with_name(result.stem + ".incompleto" + result.suffix)
    if part.exists():
        raise FileExistsError("Hay una exportación incompleta pendiente: " + str(part))
    ff = video.ffmpeg()
    command = [ff, "-hide_banner", "-y", "-loglevel", "warning"]
    if alpha:
        command += ["-c:v", "libvpx-vp9" if info["codec"] == "vp9" else "libvpx"]
    # Decodificar cuadro exacto desde IN, no cortar por keyframe aproximado.
    command += ["-ss", f"{start:.6f}", "-i", str(path), "-t", f"{duration:.6f}",
                "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1",
                "-avoid_negative_ts", "make_zero"]
    if alpha:
        command += ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "25",
                    "-deadline", "good", "-cpu-used", "5", "-row-mt", "1",
                    "-pix_fmt", "yuva420p", "-auto-alt-ref", "0",
                    "-metadata:s:v:0", "alpha_mode=1",
                    "-c:a", "libopus", "-b:a", "160k"]
    else:
        command += ["-c:v", "libx264", "-preset", "medium", "-crf", "18",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart"]
    command += [str(part)]
    report(f"RECORTE: {timecode(start)} → {timecode(end)} ({timecode(duration)}).")
    report("La exportación recodifica para respetar el fotograma IN exacto.")
    try:
        video._run(command, stop=stop)
        if not part.is_file() or part.stat().st_size < 1000:
            raise RuntimeError("No se generó un clip válido.")
        validated = video.media_info(part)
        if validated["alpha"] != alpha:
            raise RuntimeError("La salida perdió la transparencia esperada.")
        if validated["audio"] != info["audio"]:
            raise RuntimeError("La salida no conserva correctamente la pista de audio.")
        if abs(validated["duration"] - duration) > max(0.26, 2 / info["fps"]):
            raise RuntimeError("La duración del clip está fuera de tolerancia.")
        if result.exists():
            result = output_path(path, alpha=alpha)
        os.replace(part, result)
        report("LISTO: " + str(result))
        return result
    finally:
        part.unlink(missing_ok=True)


def _thumbnail(picture: Image.Image, width=176, height=94) -> QImage:
    thumb = picture.convert("RGBA")
    board = compare.checkerboard(width, height, 15).convert("RGBA")
    thumb.thumbnail((width, height), Image.Resampling.LANCZOS)
    board.alpha_composite(thumb, ((width - thumb.width)//2, (height - thumb.height)//2))
    image = board.convert("RGB")
    return QImage(image.tobytes(), width, height, 3 * width, QImage.Format_RGB888).copy()


def seek_thumbnail(source: Path, info: dict, second: float, width=320) -> Image.Image:
    """Buscar por tiempo de entrada; evita decodificar minutos de video por miniatura."""
    cmd = [video.ffmpeg(), "-hide_banner", "-loglevel", "error"]
    if info["alpha"]:
        dec = {"vp8": "libvpx", "vp9": "libvpx-vp9"}.get(info["codec"])
        if not dec:
            raise ValueError("Códec transparente no compatible con miniaturas.")
        cmd += ["-c:v", dec]
    cmd += ["-ss", f"{max(0,second):.4f}", "-i", str(source),
            "-map", "0:v:0", "-frames:v", "1", "-an", "-sn",
            "-vf", f"scale={int(width)}:-2:flags=bicubic",
            "-pix_fmt", "rgba" if info["alpha"] else "rgb24",
            "-f", "image2pipe", "-c:v", "png", "pipe:1"]
    proc = subprocess.run(cmd, capture_output=True, timeout=45, **video.hidden())
    if proc.returncode or not proc.stdout:
        raise RuntimeError("No se pudo extraer la miniatura: " +
                           proc.stderr.decode("utf-8", "replace")[-280:])
    with Image.open(io.BytesIO(proc.stdout)) as im:
        return im.convert("RGBA")


class ThumbnailCache:
    """Thread-safe, memory-only LRU of decoded QImages, bounded by actual bytes."""

    def __init__(self, max_bytes=32 * 1024 * 1024, max_entries=256):
        self.max_bytes = max(0, int(max_bytes))
        self.max_entries = max(0, int(max_entries))
        self._items = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    @staticmethod
    def source_key(source: Path):
        path = source.resolve()
        stat = path.stat()
        return (str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)

    def get(self, key):
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            self._items.move_to_end(key)
            return QImage(item[0])

    def put(self, key, image):
        size = image.sizeInBytes()
        if image.isNull() or size > self.max_bytes or not self.max_entries:
            return
        with self._lock:
            old = self._items.pop(key, None)
            if old is not None:
                self._bytes -= old[1]
            self._items[key] = (QImage(image), size)
            self._bytes += size
            while self._bytes > self.max_bytes or len(self._items) > self.max_entries:
                _, (_, removed) = self._items.popitem(last=False)
                self._bytes -= removed

    @property
    def bytes_used(self):
        with self._lock:
            return self._bytes

    def clear(self):
        with self._lock:
            self._items.clear()
            self._bytes = 0


THUMBNAILS = ThumbnailCache()


class TimelineLoader(QThread):
    ready = Signal(str, float, float, object)
    failed = Signal(str, str)

    def __init__(self, path: str, parent=None, count=11):
        super().__init__(parent)
        self.path = path
        self.count = count

    def run(self):
        try:
            source = Path(self.path)
            identity = THUMBNAILS.source_key(source)
            info = video.media_info(source)
            frames = []
            for index in range(self.count):
                if self.isInterruptionRequested():
                    return
                sec = max(0, min(info["duration"] - .05,
                                 info["duration"] * (index+.5) / self.count))
                key = (identity, "filmstrip", f"{sec:.4f}", 176, 94)
                image = THUMBNAILS.get(key)
                if image is None:
                    frame = seek_thumbnail(source, info, sec)
                    if self.isInterruptionRequested():
                        return
                    image = _thumbnail(frame)
                    THUMBNAILS.put(key, image)
                frames.append(image)
            if not self.isInterruptionRequested():
                if THUMBNAILS.source_key(source) != identity:
                    raise RuntimeError("El video cambió mientras se generaban las miniaturas. Vuelve a importarlo.")
                self.ready.emit(self.path, info["duration"], info["fps"], frames)
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(self.path, str(exc))


class FramePreviewWorker(QThread):
    """Carga el fotograma de la posición elegida, sin bloquear Qt6."""
    ready = Signal(str, float, object)
    failed = Signal(str)

    def __init__(self, path: str, second: float, parent=None):
        super().__init__(parent)
        self.path, self.second = path, second

    def run(self):
        try:
            source = Path(self.path)
            info = video.media_info(source)
            frame = seek_thumbnail(source, info, self.second, width=960)
            rgb = frame.convert("RGBA")
            data = rgb.tobytes()
            image = QImage(data, rgb.width, rgb.height,
                           4*rgb.width, QImage.Format_RGBA8888).copy()
            if not self.isInterruptionRequested():
                self.ready.emit(self.path, self.second, image)
        except Exception as exc:
            self.failed.emit(str(exc))


class FilmstripTimeline(QWidget):
    """Dos manijas arrastrables y cursor de reproducción sobre miniaturas reales."""
    rangeChanged = Signal(float, float)
    positionChanged = Signal(float)
    seekCommitted = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duration = 1.0
        self.ready = False
        self.fps = 30.0
        self.start = 0.0
        self.end = 1.0
        self.position = 0.0
        self.frames = []
        self._drag = ""
        self.zoom = 1.0
        self.view_start = 0.0
        self.setMinimumHeight(79)
        self.setMaximumHeight(88)
        self.setMouseTracking(True)
        self.setToolTip("Arrastra las manijas menta IN/OUT. Haz clic en la pista para mover el cursor. Ctrl+rueda: zoom; rueda: desplazar; doble clic: restablecer.")

    def setup(self, duration: float, fps: float, frames):
        self.duration = float(duration)
        self.ready = True
        self.fps = float(fps)
        self.start, self.end = 0.0, self.duration
        self.position = 0.0
        self.zoom = 1.0
        self.view_start = 0.0
        self._drag = ""
        self.frames = [QPixmap.fromImage(frame) for frame in frames]
        self.update()
        self.rangeChanged.emit(self.start, self.end)

    def set_range(self, start: float, end: float):
        self.start, self.end = interval(self.duration, start, end, fps=self.fps)
        self.position = max(self.start, min(self.position, self.end))
        self.update()
        self.rangeChanged.emit(self.start, self.end)

    @property
    def visible_span(self) -> float:
        return self.duration / self.zoom

    def _clamp_view(self, start: float) -> float:
        return max(0.0, min(max(0.0, self.duration - self.visible_span), start))

    def set_zoom(self, value: float, anchor: float | None = None):
        if not math.isfinite(value):
            raise ValueError("Zoom inválido.")
        anchor = self.position if anchor is None else float(anchor)
        fraction = max(0.0, min(1.0, (anchor - self.view_start) / self.visible_span))
        anchor = self.view_start + fraction * self.visible_span
        self.zoom = max(1.0, min(16.0, value))
        self.view_start = self._clamp_view(anchor - fraction * self.visible_span)
        self.update()

    def pan(self, seconds: float):
        self.view_start = self._clamp_view(self.view_start + seconds)
        self.update()

    def reset_view(self):
        self.zoom = 1.0
        self.view_start = 0.0
        self.update()

    def _x(self, time: float) -> float:
        return 17 + (time - self.view_start) / self.visible_span * max(1, self.width() - 34)

    def _raw_time(self, x: float) -> float:
        ratio = max(0, min(1, (x-17)/max(1, self.width()-34)))
        return self.view_start + ratio * self.visible_span

    def _time(self, x: float) -> float:
        return max(0.0, min(self.duration, round(self._raw_time(x) * self.fps)/self.fps))

    def wheelEvent(self, event):
        if not self.ready or self._drag or not event.angleDelta().y():
            event.ignore()
            return
        steps = event.angleDelta().y() / 120.0
        if event.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * 1.25 ** max(-10.0, min(10.0, steps)),
                          self._raw_time(event.position().x()))
        elif self.zoom > 1.0:
            self.pan(-steps * self.visible_span * 0.15)
        else:
            event.ignore()
            return
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if self.ready and event.button() == Qt.LeftButton:
            self._drag = ""
            self.reset_view()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#100E13"))
        width = max(1, self.width() - 34)
        top, bottom = 12, self.height() - 17
        p.fillRect(QRect(17, top, width, bottom-top), QColor("#281E29"))
        if not self.ready:
            p.setPen(QColor("#C8AEBC"))
            p.drawText(QRect(17, top, width, bottom-top), Qt.AlignCenter,
                       "Las miniaturas aparecen al importar un video")
            p.end()
            return
        p.save()
        p.setClipRect(QRect(17, 0, width + 1, bottom + 7))
        if self.frames:
            each = self.duration / len(self.frames)
            for idx, pix in enumerate(self.frames):
                left, right = self._x(idx * each), self._x((idx + 1) * each)
                if right < 17 or left > 17 + width:
                    continue
                p.drawPixmap(QRect(round(left), top, max(1, round(right)-round(left)),
                                   bottom - top), pix)
        a, b = round(self._x(self.start)), round(self._x(self.end))
        left, right = 17, 17 + width
        shade = QColor(14, 11, 16, 190)
        p.fillRect(QRect(left, top, max(0, min(a, right)-left), bottom-top), shade)
        shade_start = max(left, min(b, right))
        p.fillRect(QRect(shade_start, top, right-shade_start, bottom-top), shade)
        p.setPen(QPen(QColor("#E64869"), 3))
        if b >= left and a <= right:
            p.drawRect(QRect(a, top, max(1,b-a), bottom-top))
        for x in (a, b):
            p.fillRect(QRect(x-6, top-4, 12, bottom-top+8), QColor("#E97088"))
            p.setPen(QColor("#281019"))
            p.drawText(QRect(x-6, top+6, 12, 18), Qt.AlignCenter, "Ⅱ")
        p.setPen(QPen(QColor("#FFD1DC"), 2))
        x = round(self._x(self.position))
        p.drawLine(x, 3, x, bottom+6)
        p.setBrush(QColor("#FFD1DC"))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygon([QPoint(x-5, 3), QPoint(x+5, 3), QPoint(x, 11)]))
        p.restore()
        p.setPen(QColor("#CDBBC9"))
        p.setFont(QFont("Segoe UI", 8))
        p.drawText(QRect(16, bottom+2, 130, 16), Qt.AlignLeft, timecode(self.view_start))
        p.drawText(QRect(0, bottom+2, self.width(), 16), Qt.AlignCenter, f"{self.zoom:.1f}x")
        p.drawText(QRect(self.width()-155, bottom+2, 135, 16), Qt.AlignRight,
                   timecode(min(self.duration, self.view_start + self.visible_span)))
        p.end()

    def mousePressEvent(self, event):
        if not self.ready or event.button() != Qt.LeftButton:
            return
        x = event.position().x()
        ds, de = abs(x-self._x(self.start)), abs(x-self._x(self.end))
        if min(ds, de) <= 13:
            self._drag = "start" if ds <= de else "end"
        else:
            self._drag = "playhead"
        self._move(x)

    def mouseMoveEvent(self, event):
        if self._drag:
            self._move(event.position().x())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._drag:
            was_playhead = self._drag == "playhead"
            self._move(event.position().x())
            self._drag = ""
            if was_playhead:
                self.seekCommitted.emit(self.position)

    def _move(self, x):
        target = self._time(x)
        min_frame = 1.0 / self.fps
        if self._drag == "start":
            self.start = min(target, self.end-min_frame)
            self.position = max(self.start, self.position)
            self.rangeChanged.emit(self.start, self.end)
        elif self._drag == "end":
            self.end = max(target, self.start+min_frame)
            self.position = min(self.end, self.position)
            self.rangeChanged.emit(self.start, self.end)
        else:
            self.position = max(self.start, min(self.end, target))
            self.positionChanged.emit(self.position)
        self.update()
