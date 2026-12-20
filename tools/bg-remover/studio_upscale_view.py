"""Interactive comparison of two full-resolution frames, in the studio canvas."""
from PySide6.QtCore import Qt, Signal, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QImage
from PySide6.QtWidgets import QWidget


def qt_image(pic):
    data = pic.convert("RGBA").tobytes()
    return QImage(data, pic.width, pic.height, pic.width * 4, QImage.Format_RGBA8888).copy()


class UpscaleView(QWidget):
    zoom_step = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(280, 180)
        self.setAccessibleName("Comparador de resolución. Flechas para mover el divisor.")
        self.before = self.after = None
        self.zoom = None
        self.offset = QPointF()
        self.split = .5
        self.drag = None
        tile = QPixmap(32, 32)
        tile.fill(QColor("#39333f"))
        p = QPainter(tile)
        for n in (0, 16):
            p.fillRect(n, n, 16, 16, QColor("#2a2631"))
        p.end()
        self.tile = tile

    def clear(self):
        self.before = self.after = None
        self.drag = None
        self.offset = QPointF()

    def set_pair(self, before, after, strength):
        self.before, self.after = qt_image(before), qt_image(after)
        self.left = "Lanczos" if strength else "Original"
        self.right = f"Resultado · {strength:.0%} IA"
        self.split = .5
        self.offset = QPointF()
        self.update()

    def set_zoom(self, mode):
        previous = self.zoom
        self.zoom = {"100%": 1, "200%": 2, "400%": 4}.get(mode)
        if self.zoom and previous:
            self.offset *= self.zoom / previous
        else:
            self.offset = QPointF()
        self.update()

    def _target(self):
        fit = min(self.width() / self.before.width(), self.height() / self.before.height())
        scale = self.zoom / self.devicePixelRatioF() if self.zoom else fit
        w, h = self.before.width() * scale, self.before.height() * scale
        dx, dy = max(0, (w-self.width())/2), max(0, (h-self.height())/2)
        self.offset.setX(max(-dx, min(dx, self.offset.x())))
        self.offset.setY(max(-dy, min(dy, self.offset.y())))
        return QRectF((self.width()-w)/2 + self.offset.x(),
                      (self.height()-h)/2 + self.offset.y(), w, h)

    def paintEvent(self, event):
        if self.before is None:
            return
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0d0c10"))
        rect = self._target()
        x = round(self.width() * self.split)
        p.drawTiledPixmap(rect.toRect(), self.tile)
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom is None)
        # Clip both sides separately so that transparent pixels do not reveal the other frame.
        for frame, start, width in ((self.before, 0, x), (self.after, x, self.width()-x)):
            p.setClipRect(start, 0, width, self.height())
            p.drawImage(rect, frame)
        p.setClipping(False)
        for text, right in ((self.left, False), (self.right, True)):
            width = p.fontMetrics().horizontalAdvance(text) + 22
            left = self.width()-width-10 if right else 10
            if (right and left < x) or (not right and left + width > x):
                continue
            p.fillRect(left, 10, width, 28, QColor(16, 13, 19, 218))
            p.setPen(QColor("#fff2f5"))
            p.drawText(left, 10, width, 28, Qt.AlignCenter, text)
        p.setPen(QPen(QColor("#ff6584"), 2))
        p.drawLine(x, 0, x, self.height())
        center = self.height()//2
        p.setBrush(QColor("#9e193b"))
        p.drawRoundedRect(x-14, center-14, 28, 28, 10, 10)
        p.setPen(Qt.white)
        p.drawText(x-14, center-14, 28, 28, Qt.AlignCenter, "↔")
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.position()
            self.drag = "split" if abs(pos.x()-self.width()*self.split) <= 16 else "pan"
            self.origin = pos - self.offset

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self.drag == "split":
            self.split = max(0., min(1., pos.x() / self.width()))
        elif self.drag == "pan":
            self.offset = pos - self.origin
        near = abs(pos.x()-self.width()*self.split) <= 16
        self.setCursor(Qt.SplitHCursor if near else Qt.OpenHandCursor if self.zoom else Qt.ArrowCursor)
        self.update()

    def mouseReleaseEvent(self, event):
        self.drag = None

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            self.split = min(1., max(0., self.split + (.05 if event.key() == Qt.Key_Right else -.05)))
            self.update()
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        if event.angleDelta().y():
            self.zoom_step.emit(1 if event.angleDelta().y() > 0 else -1)
            event.accept()

    def mouseDoubleClickEvent(self, event):
        self.split = .5
        self.offset = QPointF()
        self.update()
