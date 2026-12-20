# -*- coding: utf-8 -*-
"""Interfaz Qt6 de Video AI Studio; módulo independiente del frontend Tkinter.

La operación sigue siendo local y usa exactamente los motores y opciones ya
probados. En esta rama se valida Qt por separado antes de empaquetarlo para Windows.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import sys
import threading
import traceback

from PySide6.QtCore import Qt, Signal, QThread, QUrl, QSettings, QPoint, QSizeF, QRectF, QSignalBlocker
from PySide6.QtGui import (QIcon, QPixmap, QDesktopServices, QFont, QKeySequence,
                           QShortcut, QPainter, QPainterPath, QColor, QPen, QPolygon)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QVideoFrame
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFormLayout, QFrame, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QSpinBox, QDoubleSpinBox, QTabWidget,
    QVBoxLayout, QWidget, QSplitter, QScrollArea, QInputDialog, QCheckBox, QSlider,
    QSizePolicy, QGraphicsScene, QGraphicsView, QGraphicsPathItem, QGraphicsItem, QStackedWidget
)

import app as bg
import gpu_backend as gpu
import model_manager as mm
import upscale_video as upscale
from studio_upscale_view import UpscaleView
import studio_review as review
import studio_alpha_restore as alpha
import studio_timeline as timeline
import studio_presets as presets
import studio_quality as transitions
import studio_precision as precision
from studio_review_playback import WebMPlaybackDialog
from studio_theme import STYLE

AUTO_MODEL_LABEL = "Automático · prioriza precisión"
STUDIO_VERSION = "0.7.9"
PRESET_MODELS = ("auto", *mm.MODELS)
ASSETS = Path(__file__).with_name("assets")


class ProComboBox(QComboBox):
    """A consistent visible chevron for dark-themed Qt6 combo boxes."""

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        color = QColor("#E6A1AE" if self.isEnabled() else "#77727C")
        pen = QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        x, y = self.width() - 14, self.height() // 2
        painter.drawPolyline(QPolygon([QPoint(x - 4, y - 2),
                                       QPoint(x, y + 2),
                                       QPoint(x + 4, y - 2)]))
        painter.end()


class PlaybackView(QGraphicsView):
    """Render decoded video in Qt and keep geometry updates off the frame path."""

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setBackgroundBrush(QColor("#0D0C10"))
        self.setScene(QGraphicsScene(self))
        self.clip_item = QGraphicsPathItem()
        self.clip_item.setPen(QPen(Qt.NoPen))
        self.scene().addItem(self.clip_item)
        self.video_item = QGraphicsVideoItem(self.clip_item)
        self._transition = "fade", 1.0, False
        self.video_item.nativeSizeChanged.connect(self._fit_video)
        self.set_zoom("Ajustar a ventana")

    def set_zoom(self, mode):
        self._zoom = {"100%": 1, "200%": 2, "400%": 4}.get(mode)
        policy = Qt.ScrollBarAsNeeded if self._zoom else Qt.ScrollBarAlwaysOff
        self.setHorizontalScrollBarPolicy(policy)
        self.setVerticalScrollBarPolicy(policy)
        self._fit_video()

    def _fit_video(self, *_):
        native = self.video_item.nativeSize()
        if native.isEmpty():
            return
        if self._zoom:
            size = native * self._zoom
        else:
            available = self.viewport().size()
            size = native.scaled(QSizeF(max(1, available.width() - 16),
                                        max(1, available.height() - 16)), Qt.KeepAspectRatio)
        if size != self.video_item.size():
            self.video_item.setSize(size)
        self._paint_transition()
        self.setSceneRect(self.video_item.boundingRect())

    def set_transition(self, style, progress, outgoing):
        if self._transition != (style, progress, outgoing):
            self._transition = style, progress, outgoing
            self._paint_transition()

    def _paint_transition(self):
        style, progress, outgoing = self._transition
        spatial = style != "fade" and 0 < progress < 1
        self.video_item.setOpacity(1.0 if spatial else progress)
        self.clip_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape, spatial)
        if spatial:
            image = self.video_item.boundingRect()
            x, y, width, height = transitions.transition_region(
                style, progress, image.width(), image.height(), outgoing=outgoing)
            shape = QRectF(image.x() + x, image.y() + y, width, height)
            path = QPainterPath()
            if style == "iris":
                path.addEllipse(shape)
            else:
                path.addRect(shape)
            self.clip_item.setPath(path)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "video_item"):
            self._fit_video()


class FileDrop(QFrame):
    dropped = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("Drop")
        self.setAcceptDrops(True)
        self.setMinimumHeight(58)
        row = QHBoxLayout(self)
        row.setContentsMargins(13, 7, 11, 7)
        row.setSpacing(10)
        symbol = QLabel("▣")
        symbol.setAlignment(Qt.AlignCenter)
        symbol.setObjectName("MediaIcon")
        row.addWidget(symbol)
        copy = QVBoxLayout()
        copy.setSpacing(2)
        self.hint = QLabel("Arrastra un video al estudio")
        self.hint.setObjectName("SelectedFile")
        self.hint.setTextFormat(Qt.PlainText)
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        copy.addWidget(self.hint)
        subtitle = QLabel("MP4 · MKV · MOV · WebM")
        subtitle.setObjectName("Hint")
        copy.addWidget(subtitle)
        row.addLayout(copy, 1)
        self.browse = QPushButton("Importar video")
        self.browse.setObjectName("Accent")
        self.browse.setToolTip("Elegir un archivo de video. Ctrl+O.")
        row.addWidget(self.browse)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.dropped.emit(url.toLocalFile())
                event.acceptProposedAction()
                return


class StudioWorker(QThread):
    report = Signal(str)
    completed = Signal(bool, str)
    upscale_ready = Signal(object, object, float)

    def __init__(self, task: str, params: dict, parent=None):
        super().__init__(parent)
        self.task = task
        self.params = params

    def run(self):
        try:
            if self.task == "preview_bg":
                bg.make_preview(report=self.report.emit, **self.params)
            elif self.task == "compare_models":
                precision.compare_models(report=self.report.emit, stop=bg.STOP, **self.params)
            elif self.task == "export_bg":
                result = bg.make_webm(report=self.report.emit, **self.params)
                self._review_export(result, bg.STOP)
            elif self.task == "preview_up":
                upscale.improve(report=self.report.emit, on_compare=self.upscale_ready.emit, **self.params)
            elif self.task == "export_up":
                result = upscale.improve(report=self.report.emit, **self.params)
                self._review_export(result, upscale.STOP)
            elif self.task == "preview_alpha":
                alpha.preview(report=self.report.emit, **self.params)
            elif self.task == "export_alpha":
                result = alpha.export(report=self.report.emit, **self.params)
                self._review_export(result, alpha.STOP)
            elif self.task == "export_clip":
                result = timeline.export_clip(report=self.report.emit, **self.params)
                self._review_export(result, timeline.STOP)
            elif self.task == "probe_gpu":
                session = bg.load_model(self.params["model"], report=self.report.emit, backend="gpu")
                active = session.inner_session.get_providers()
                self.report.emit("CUDA ACTIVO" if "CUDAExecutionProvider" in active else "CUDA NO DISPONIBLE: CPU")
            elif self.task == "download_model":
                mm.download_model(self.params["name"], progress=self.report.emit,
                                  cancel_event=self.params["cancel_event"])
            elif self.task == "import_model":
                mm.import_model(self.params["name"], self.params["path"], progress=self.report.emit)
            else:
                raise ValueError("Operación desconocida: " + self.task)
            self.completed.emit(True, "Operación terminada correctamente")
        except InterruptedError:
            self.completed.emit(False, "Operación cancelada; archivo original intacto")
        except Exception as exc:
            message = bg.DISK_FULL_MESSAGE if isinstance(exc, OSError) and bg.is_disk_full(exc) else str(exc)
            self.report.emit("ERROR: " + message)
            self.report.emit(traceback.format_exc()[-1000:])
            self.completed.emit(False, message)

    def _review_export(self, output: Path, stop):
        # Una revisión fallida no convierte una exportación válida en error.
        self.report.emit("RESULTADO DEL VIDEO: " + str(output))
        self.report.emit("Revisando transparencia de 3 fotogramas y generando comparación...")
        try:
            review.review_export(self.params["source"], output,
                                 report=self.report.emit, stop=stop,
                                 source_offset=float(self.params.get("start_time") or 0))
            if self.task == "export_alpha":
                alpha.save_alpha_mask(output, report=self.report.emit)
        except InterruptedError:
            self.report.emit("AVISO: revisión posterior cancelada; video exportado intacto.")
        except Exception as exc:
            self.report.emit("AVISO: el video se exportó, pero no se pudo mostrar la revisión: " + str(exc))


class StudioWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"MR. KIMBO / VIDEO AI STUDIO v{STUDIO_VERSION} — Crimson Wolf")
        self.setWindowIcon(QIcon(str(ASSETS / "crimson-wolf.ico")))
        self.resize(1500, 990)
        self.setMinimumSize(1080, 780)
        self.worker = None
        self.model_cancel = threading.Event()
        self.last_image = None
        self.last_output = None
        self.last_mask_image = None
        self.last_comparison = None
        self.ab_previews = {}
        self.ab_models = None
        self.timeline_ready = False
        self.thumbnail_workers = []
        self.active_timeline_loader = None
        self.preview_workers = []
        self.settings = QSettings("MR_KIMBO", "Video_AI_Studio")
        self.custom_presets = presets.load_custom(self.settings, PRESET_MODELS)
        self._preset_loading = False
        self._build()
        self._init_playback()
        self.refresh_models()

    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 11, 14, 11)
        outer.setSpacing(9)

        header = QFrame()
        header.setObjectName("Header")
        header_row = QHBoxLayout(header)
        header_row.setContentsMargins(16, 9, 16, 10)
        header_row.setSpacing(12)
        mark = QLabel("MK")
        mark.setObjectName("HeroMonogram")
        mark.setAlignment(Qt.AlignCenter)
        crest = QPixmap(str(ASSETS / "crimson-wolf.png"))
        if not crest.isNull():
            mark.setPixmap(crest.scaled(47, 51, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        header_row.addWidget(mark)
        brand_stack = QVBoxLayout()
        brand_stack.setSpacing(1)
        eyebrow = QLabel("CRIMSON WOLF")
        eyebrow.setObjectName("Eyebrow")
        brand_stack.addWidget(eyebrow)
        brand = QLabel("MR. KIMBO / VIDEO AI STUDIO")
        brand.setObjectName("Brand")
        brand_stack.addWidget(brand)
        header_row.addLayout(brand_stack, 1)
        badges = QHBoxLayout()
        badges.setSpacing(6)
        self.version_badge = QLabel(f"v{STUDIO_VERSION}")
        self.version_badge.setObjectName("Version")
        self.version_badge.setAlignment(Qt.AlignCenter)
        badges.addWidget(self.version_badge, 0, Qt.AlignVCenter)
        self.cuda_badge = QLabel("RTX  ·  SIN COMPROBAR")
        self.cuda_badge.setObjectName("Chip")
        self.cuda_badge.setAlignment(Qt.AlignCenter)
        badges.addWidget(self.cuda_badge, 0, Qt.AlignVCenter)
        self.alpha_badge = QLabel()
        self._set_transparency("SIN VIDEO", "Importa un video para empezar.")
        self.alpha_badge.setAlignment(Qt.AlignCenter)
        badges.addWidget(self.alpha_badge, 0, Qt.AlignVCenter)
        header_row.addLayout(badges)
        outer.addWidget(header)

        self.drop = FileDrop()
        self.drop.dropped.connect(self.use_video)
        self.drop.browse.clicked.connect(self.browse)
        outer.addWidget(self.drop)
        self.file_label = self.drop.hint

        splitter = QSplitter(Qt.Horizontal)
        outer.addWidget(splitter, 1)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("MainTabs")
        splitter.addWidget(self.tabs)
        self.tabs.addTab(self._background_tab(), "Quitar fondo")
        self.tabs.addTab(self._alpha_tab(), "Restaurar alfa")
        self.tabs.addTab(self._upscale_tab(), "Upscaling")
        self.tabs.addTab(self._models_tab(), "Modelos IA")
        splitter.setStretchFactor(0, 0)

        self.preview_box = QFrame()
        self.preview_box.setObjectName("Preview")
        self.preview_layout = QVBoxLayout(self.preview_box)
        self.preview_layout.setContentsMargins(11, 10, 11, 10)
        self.preview_layout.setSpacing(8)
        self.preview_title = QLabel("Visor de recorte")
        self.preview_title.setObjectName("PageTitle")
        self.preview_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.preview_title.setMinimumWidth(116)
        zoom_bar = QHBoxLayout()
        zoom_bar.addWidget(self.preview_title, 1)
        self.preview_zoom = ProComboBox()
        self.preview_zoom.addItems(["Ajustar a ventana", "100%", "200%", "400%"])
        self.preview_zoom.setToolTip("200% y 400% permiten revisar cabello y halos con desplazamiento.")
        self.preview_zoom.currentTextChanged.connect(self._change_preview_zoom)
        zoom_bar.addWidget(self.preview_zoom)
        self.view_mode = ProComboBox()
        self.view_mode.addItems(["Antes / Después", "Máscara alfa"])
        self.view_mode.setToolTip("Visualiza la comparación o la máscara alfa en escala de grises.")
        self.view_mode.currentTextChanged.connect(self._choose_preview_mode)
        zoom_bar.addWidget(self.view_mode)
        self.ab_surface = ProComboBox()
        for label, key in (("A/B · Tablero", "TABLERO"), ("A/B · Blanco", "BLANCO"),
                           ("A/B · Negro", "NEGRO"), ("A/B · Máscaras", "ALFA"),
                           ("A/B · Diferencias", "DIFERENCIAS")):
            self.ab_surface.addItem(label, key)
        self.ab_surface.setEnabled(False)
        self.ab_surface.setToolTip("Cambia el fondo y compara ambas máscaras sin ejecutar la IA otra vez.")
        self.ab_surface.currentIndexChanged.connect(self._select_ab_surface)
        zoom_bar.addWidget(self.ab_surface)
        self.preview_layout.addLayout(zoom_bar)
        self.preview = QLabel("Importa un video para empezar\n\n"
                              "Usa Vista previa para revisar el recorte y su máscara.")
        self.preview.setObjectName("PreviewHint")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(320, 200)
        self.preview.setWordWrap(True)
        self.preview_area = QScrollArea()
        self.preview_area.setObjectName("PreviewCanvas")
        self.preview_area.setWidgetResizable(False)
        self.preview_area.setFrameShape(QFrame.NoFrame)
        self.preview_area.setAlignment(Qt.AlignCenter)
        self.preview_area.setWidget(self.preview)
        self.playback_view = PlaybackView()
        self.preview_stack = QStackedWidget()
        self.preview_stack.addWidget(self.preview_area)
        self.preview_stack.addWidget(self.playback_view)
        self.up_view = UpscaleView()
        self.up_view.zoom_step.connect(self._up_zoom)
        self.preview_stack.addWidget(self.up_view)
        self.preview_stack.currentChanged.connect(self._preview_changed)
        self.preview_layout.addWidget(self.preview_stack, 1)
        review_footer = QHBoxLayout()
        self.audit = QLabel("La revisión comprueba el alfa de tres fotogramas del WebM.")
        self.audit.setObjectName("Hint")
        self.audit.setWordWrap(True)
        review_footer.addWidget(self.audit, 1)
        self.play_export = QPushButton("Reproducir WebM")
        self.play_export.setObjectName("Ghost")
        self.play_export.setToolTip("Revisa el WebM con audio y fondo blanco o negro.")
        self.play_export.setEnabled(False)
        self.play_export.clicked.connect(self.play_webm_result)
        review_footer.addWidget(self.play_export)
        self.open_output = QPushButton("Abrir exportación")
        self.open_output.setObjectName("Ghost")
        self.open_output.setEnabled(False)
        self.open_output.clicked.connect(self.open_last_output)
        review_footer.addWidget(self.open_output)
        self.preview_layout.addLayout(review_footer)
        splitter.addWidget(self.preview_box)
        splitter.setSizes([420, 1040])
        splitter.setStretchFactor(1, 1)

        # Editor visual compartido por quitar fondo, restaurar alfa y upscaling.
        strip = QFrame()
        strip.setObjectName("TimelinePanel")
        strip_layout = QVBoxLayout(strip)
        strip_layout.setContentsMargins(13, 9, 13, 9)
        strip_layout.setSpacing(5)
        strip_header = QHBoxLayout()
        heading = QLabel("Línea de tiempo")
        heading.setObjectName("Eyebrow")
        strip_header.addWidget(heading)
        self.timeline_message = QLabel("Importa un video para generar miniaturas.")
        self.timeline_message.setObjectName("Hint")
        strip_header.addWidget(self.timeline_message, 1)
        self.timeline_info = QLabel("00:00:00.000 / 00:00:00.000")
        self.timeline_info.setObjectName("Chip")
        strip_header.addWidget(self.timeline_info)
        strip_layout.addLayout(strip_header)
        self.timeline = timeline.FilmstripTimeline()
        self.timeline.setEnabled(False)
        self.timeline.rangeChanged.connect(self._timeline_range_changed)
        self.timeline.positionChanged.connect(self._timeline_scrubbed)
        self.timeline.seekCommitted.connect(self._timeline_exact_preview)
        strip_layout.addWidget(self.timeline)
        # Transportes independientes de los motores IA: el original se reproduce
        # en el visor existente, con audio y sin exportar ni alterar fotogramas.
        transport = QHBoxLayout()
        transport.setSpacing(8)
        self.step_back = QPushButton("◀ 1 cuadro")
        self.step_back.setObjectName("Ghost")
        self.step_back.setToolTip("Fotograma anterior. Atajo: Alt+←.")
        self.step_back.setEnabled(False)
        self.step_back.clicked.connect(lambda: self._step_frame(-1))
        transport.addWidget(self.step_back)
        self.play_button = QPushButton("▶ Reproducir")
        self.play_button.setObjectName("Accent")
        self.play_button.setMinimumWidth(118)
        self.play_button.setEnabled(False)
        self.play_button.setToolTip("Reproducir o pausar. Atajo: espacio.")
        self.play_button.clicked.connect(self._toggle_playback)
        transport.addWidget(self.play_button)
        self.step_forward = QPushButton("1 cuadro ▶")
        self.step_forward.setObjectName("Ghost")
        self.step_forward.setToolTip("Fotograma siguiente. Atajo: Alt+→.")
        self.step_forward.setEnabled(False)
        self.step_forward.clicked.connect(lambda: self._step_frame(1))
        transport.addWidget(self.step_forward)
        self.play_selection = QCheckBox("Reproducir solo IN → OUT")
        self.play_selection.setChecked(True)
        self.play_selection.setToolTip("Al llegar a OUT se pausa; desmárcalo para ver todo el video.")
        transport.addWidget(self.play_selection)
        self.loop_selection = QCheckBox("Repetir tramo")
        self.loop_selection.setChecked(False)
        self.loop_selection.setToolTip("Repite IN → OUT al terminar, sin afectar la exportación.")
        self.loop_selection.setEnabled(self.play_selection.isChecked())
        self.play_selection.toggled.connect(self.loop_selection.setEnabled)
        transport.addWidget(self.loop_selection)
        self.play_clock = QLabel("00:00:00.000")
        self.play_clock.setObjectName("Chip")
        transport.addWidget(self.play_clock)
        transport.addStretch(1)
        transport.addWidget(QLabel("Audio"))
        self.play_volume = QSlider(Qt.Horizontal)
        self.play_volume.setRange(0, 100)
        self.play_volume.setValue(70)
        self.play_volume.setMaximumWidth(110)
        self.play_volume.setToolTip("Volumen de la previsualización; no afecta el archivo exportado.")
        transport.addWidget(self.play_volume)
        strip_layout.addLayout(transport)
        controls = QHBoxLayout()
        controls.setSpacing(7)
        for name in ("IN", "OUT"):
            controls.addWidget(QLabel(name))
            value = QDoubleSpinBox()
            value.setDecimals(3)
            value.setRange(0, 999999)
            value.setSingleStep(1/30)
            value.setSuffix(" s")
            value.setMaximumWidth(125)
            value.setEnabled(False)
            if name == "IN":
                self.trim_in = value
            else:
                self.trim_out = value
            controls.addWidget(value)
        controls.addStretch(1)
        self.trim_in.valueChanged.connect(self._timeline_spin_changed)
        self.trim_out.valueChanged.connect(self._timeline_spin_changed)
        self.reset_trim = QPushButton("Todo el video")
        self.reset_trim.setObjectName("Ghost")
        self.reset_trim.setEnabled(False)
        self.reset_trim.clicked.connect(self._timeline_reset)
        controls.addWidget(self.reset_trim)
        self.mark_in = QPushButton("Marcar IN")
        self.mark_in.setObjectName("Ghost")
        self.mark_in.setEnabled(False)
        self.mark_in.clicked.connect(lambda: self.timeline.set_range(
            min(self.timeline.position, self.timeline.end - 1/self.timeline.fps),
            self.timeline.end))
        controls.addWidget(self.mark_in)
        self.mark_out = QPushButton("Marcar OUT")
        self.mark_out.setObjectName("Ghost")
        self.mark_out.setEnabled(False)
        self.mark_out.clicked.connect(lambda: self.timeline.set_range(
            self.timeline.start,
            max(self.timeline.position, self.timeline.start + 1/self.timeline.fps)))
        controls.addWidget(self.mark_out)
        self.export_trim = QPushButton("Exportar fragmento")
        self.export_trim.setObjectName("Primary")
        self.export_trim.setEnabled(False)
        self.export_trim.setToolTip("Recorta el intervalo seleccionado con música y alfa, sin modificar el original.")
        self.export_trim.clicked.connect(lambda: self.run_job("export_clip"))
        controls.addWidget(self.export_trim)
        strip_layout.addLayout(controls)
        outer.addWidget(strip)

        footer = QFrame()
        footer.setObjectName("Panel")
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(13, 9, 13, 11)
        footer_layout.setSpacing(7)
        status_line = QHBoxLayout()
        self.state = QLabel("Estudio listo")
        self.state.setObjectName("State")
        status_line.addWidget(self.state, 1)
        self.log_toggle = QPushButton("Mostrar actividad")
        self.log_toggle.setObjectName("Ghost")
        self.log_toggle.setCheckable(True)
        self.log_toggle.toggled.connect(self._toggle_logs)
        status_line.addWidget(self.log_toggle)
        self.cancel = QPushButton("Cancelar tarea")
        self.cancel.setObjectName("Danger")
        self.cancel.setEnabled(False)
        self.cancel.clicked.connect(self.cancel_job)
        status_line.addWidget(self.cancel)
        footer_layout.addLayout(status_line)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("Progreso de la tarea")
        self.progress.setFixedHeight(5)
        footer_layout.addWidget(self.progress)
        self.logs = QPlainTextEdit()
        self.logs.setReadOnly(True)
        self.logs.document().setMaximumBlockCount(280)
        self.logs.setFixedHeight(114)
        self.logs.setVisible(False)
        footer_layout.addWidget(self.logs)
        outer.addWidget(footer)

        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.browse)
        QShortcut(QKeySequence("Ctrl+1"), self, activated=lambda: self.tabs.setCurrentIndex(0))
        QShortcut(QKeySequence("Ctrl+2"), self, activated=lambda: self.tabs.setCurrentIndex(1))
        QShortcut(QKeySequence("Ctrl+3"), self, activated=lambda: self.tabs.setCurrentIndex(2))
        QShortcut(QKeySequence("Ctrl+4"), self, activated=lambda: self.tabs.setCurrentIndex(3))
        QShortcut(QKeySequence("I"), self, activated=lambda: self.mark_in.click() if self.mark_in.isEnabled() else None)
        QShortcut(QKeySequence("O"), self, activated=lambda: self.mark_out.click() if self.mark_out.isEnabled() else None)
        QShortcut(QKeySequence("Space"), self, activated=lambda: self.play_button.click()
                  if self.play_button.isEnabled() else None)
        QShortcut(QKeySequence("Alt+Left"), self, activated=lambda: self.step_back.click()
                  if self.step_back.isEnabled() else None)
        QShortcut(QKeySequence("Alt+Right"), self, activated=lambda: self.step_forward.click()
                  if self.step_forward.isEnabled() else None)

    def _init_playback(self):
        """Reproducción QtMultimedia local. Preview y exportación siguen independientes."""
        self.player = QMediaPlayer(self)
        self.player_audio = QAudioOutput(self)
        self.player_audio.setVolume(self.play_volume.value() / 100)
        self.play_volume.valueChanged.connect(lambda value: self.player_audio.setVolume(value / 100))
        self.player.setAudioOutput(self.player_audio)
        self.video_sink = self.playback_view.video_item.videoSink()
        self._last_playback_frame = None
        self.player.setVideoSink(self.video_sink)
        self.video_sink.videoFrameChanged.connect(self._remember_playback_frame)
        self.player.positionChanged.connect(self._playback_position)
        self.player.playbackStateChanged.connect(self._playback_state_changed)
        self.player.mediaStatusChanged.connect(self._playback_media_status)
        self.player.errorOccurred.connect(self._playback_error)

    def _pause_playback(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()

    def _toggle_playback(self):
        if not self.timeline_ready or not getattr(self, "filepath", None):
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            return
        source = QUrl.fromLocalFile(self.filepath)
        if self.player.source() != source:
            self.player.setSource(source)
        second = self.timeline.position
        if self.play_selection.isChecked():
            if second < self.timeline.start or second >= self.timeline.end - .5/self.timeline.fps:
                second = self.timeline.start
        elif second >= self.timeline.duration - .5/self.timeline.fps:
            second = 0.0
        self.player.setPosition(round(second * 1000))
        self.player.play()

    def _step_frame(self, direction: int):
        if not self.timeline_ready:
            return
        self._pause_playback()
        lo, hi = ((self.timeline.start, self.timeline.end)
                  if self.play_selection.isChecked() else (0., self.timeline.duration))
        second = max(lo, min(hi, self.timeline.position + direction / self.timeline.fps))
        self.timeline.position = second
        self.timeline.update()
        self._timeline_scrubbed(second)
        self._timeline_exact_preview(second)

    def _playback_position(self, position_ms: int):
        if not self.timeline_ready:
            return
        second = min(self.timeline.duration, max(0., position_ms / 1000))
        if (self.play_selection.isChecked()
                and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
                and second >= self.timeline.end - .5 / self.timeline.fps):
            if self.loop_selection.isChecked():
                second = self.timeline.start
                self.player.setPosition(round(second * 1000))
            else:
                # La pausa del monitor es visual; el recorte final usa tiempos exactos FFmpeg.
                self.player.pause()
                second = self.timeline.end
        self.timeline.position = second
        self.timeline.update()
        clock = timeline.timecode(second)
        if self.play_clock.text() != clock:
            self.play_clock.setText(clock)
        style, gain, outgoing = self._playback_transition(second)
        if self.preview_stack.currentWidget() is self.playback_view:
            self.playback_view.set_transition(style, gain, outgoing)
        volume = self.play_volume.value() / 100.0 * (gain if self.fade_audio.isChecked() else 1.0)
        if abs(self.player_audio.volume() - volume) > 0.0001:
            self.player_audio.setVolume(volume)

    def _playback_state_changed(self, state):
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_button.setText("⏸ Pausar" if playing else "▶ Reproducir")
        if playing:
            with QSignalBlocker(self.view_mode):
                self.view_mode.setCurrentIndex(0)
            self.playback_view.set_zoom(self.preview_zoom.currentText())
            self.playback_view.set_transition(*self._playback_transition(self.timeline.position))
            self.preview_stack.setCurrentWidget(self.playback_view)
            self.preview_title.setText("REPRODUCCIÓN ORIGINAL")

    def _playback_transition(self, second):
        if self.timeline_ready and self.tabs.currentIndex() == 0 and self.play_selection.isChecked():
            return transitions.transition_at(
                second - self.timeline.start, self.timeline.end - self.timeline.start,
                duration=self.fade_duration.value(), fade_in=self.fade_in.isChecked(),
                fade_out=self.fade_out.isChecked(), transition_in=self.fade_in_type.currentData(),
                transition_out=self.fade_out_type.currentData())
        return "fade", 1.0, False

    def _remember_playback_frame(self, frame):
        if self.preview_stack.currentWidget() is not self.playback_view:
            return
        if frame.isValid():
            # The frame shares Qt's buffer. No image conversion or scaling here.
            self._last_playback_frame = QVideoFrame(frame)
        else:
            self._playback_media_status(self.player.mediaStatus())

    def _playback_media_status(self, status):
        if (status == QMediaPlayer.MediaStatus.EndOfMedia
                and self.preview_stack.currentWidget() is self.playback_view
                and self._last_playback_frame is not None
                and not self.video_sink.videoFrame().isValid()):
            self.video_sink.setVideoFrame(self._last_playback_frame)

    def _preview_transition(self, which):
        """Inspecciona la transición sobre el recorte de IA."""
        if not self.timeline_ready or (self.worker and self.worker.isRunning()):
            return
        start, end = self.timeline.start, self.timeline.end
        if end <= start:
            return
        span = transitions.effective_fade(self.fade_duration.value(), end-start)
        if which == "in":
            moment = start + max(0.5 / self.timeline.fps, span * 0.5)
        else:
            moment = end - max(1.5 / self.timeline.fps, span * 0.5)
        moment = min(max(start, moment), max(start, end-1/self.timeline.fps))
        self.bg_time.setValue(moment)
        self.tabs.setCurrentIndex(0)
        self.run_job("preview_bg")

    def _playback_error(self, error, message):
        if error == QMediaPlayer.Error.NoError:
            return
        self._pause_playback()
        self.logs.appendPlainText("REPRODUCTOR: " + (message or self.player.errorString()))
        self.timeline_message.setText(
            "Este video no pudo reproducirse con Qt; aún puedes mover el cursor y exportar el recorte.")


    def _toggle_logs(self, visible):
        self.logs.setVisible(visible)
        self.log_toggle.setText("Ocultar actividad" if visible else "Mostrar actividad")

    def _background_tab(self):
        # Las acciones y los presets quedan siempre visibles; solamente
        # los campos avanzados pueden desplazarse verticalmente.
        container = QWidget()
        frame_layout = QVBoxLayout(container)
        frame_layout.setContentsMargins(0, 9, 3, 0)
        frame_layout.setSpacing(9)

        preset_card = QFrame()
        preset_card.setObjectName("Panel")
        preset_card.setMinimumHeight(85)
        preset_layout = QVBoxLayout(preset_card)
        preset_layout.setContentsMargins(12, 9, 12, 9)
        preset_layout.setSpacing(6)
        header = QLabel("Perfil de recorte")
        header.setObjectName("SectionTitle")
        preset_layout.addWidget(header)
        choose = QHBoxLayout()
        self.preset_choice = ProComboBox()
        self.preset_choice.setMinimumWidth(150)
        self.preset_choice.setToolTip("Un preset solo cambia parámetros cuando lo seleccionas.")
        choose.addWidget(self.preset_choice, 1)
        self.save_preset = QPushButton("Guardar")
        self.save_preset.setObjectName("Ghost")
        self.save_preset.setToolTip("Guardar los ajustes actuales como preset personal.")
        self.save_preset.clicked.connect(self._save_preset)
        choose.addWidget(self.save_preset)
        self.delete_preset = QPushButton("Borrar")
        self.delete_preset.setObjectName("Ghost")
        self.delete_preset.setToolTip("Solo permite borrar presets personales.")
        self.delete_preset.clicked.connect(self._delete_preset)
        choose.addWidget(self.delete_preset)
        preset_layout.addLayout(choose)
        self.preset_note = QLabel("Elige un perfil para aplicar sus ajustes.")
        self.preset_note.setObjectName("HintSoft")
        self.preset_note.setWordWrap(True)
        preset_layout.addWidget(self.preset_note)
        frame_layout.addWidget(preset_card)

        scroll = QScrollArea()
        scroll.setObjectName("SettingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        area = QVBoxLayout(inner)
        area.setContentsMargins(4, 4, 8, 9)
        area.setSpacing(12)
        base = QGroupBox("Modelo y motor")
        form = QFormLayout(base)
        form.setSpacing(9)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.bg_model = ProComboBox()
        self.bg_model.addItem(AUTO_MODEL_LABEL, "auto")
        for name in mm.MODELS:
            self.bg_model.addItem(name, name)
        self.bg_model.setToolTip("En automático, prioriza BiRefNet General si está instalado. "
                                 "Usa un solo modelo por trabajo y no descarga archivos.")
        self.bg_resolution = ProComboBox()
        self.bg_resolution.addItems(["1080", "1440", "Original"])
        self.bg_resolution.setCurrentText("1080")
        self.bg_fps = ProComboBox()
        self.bg_fps.addItems(["30", "60"])
        self.bg_border = ProComboBox()
        self.bg_border.addItems(["-1", "0", "1"])
        self.bg_border.setCurrentText("0")
        self.bg_crf = ProComboBox()
        for label, crf in (("Equilibrada (v0.7.1)", 26), ("Alta calidad", 22), ("Máxima calidad", 18)):
            self.bg_crf.addItem(label, crf)
        self.bg_crf.setToolTip("VP9 transparente: menor CRF preserva más detalles, pero aumenta el tamaño y tiempo.")
        self.bg_backend = ProComboBox()
        self.bg_backend.addItems(gpu.BACKENDS)
        form.addRow("Modelo IA", self.bg_model)
        form.addRow("Motor", self.bg_backend)
        self.bg_preview_mode = ProComboBox()
        self.bg_preview_mode.addItem("Adaptativa (rápida)", "auto")
        self.bg_preview_mode.addItem("Borrador", "fast")
        self.bg_preview_mode.addItem("Resolución completa", "full")
        self.bg_preview_mode.setToolTip("Solo afecta Vista previa IA. Exportación y comparación A/B conservan su resolución.")
        form.addRow("Calidad vista previa", self.bg_preview_mode)
        self.bg_experimental_matte = QCheckBox("Precision Matting experimental · solo vista previa")
        self.bg_experimental_matte.setChecked(False)
        self.bg_experimental_matte.setToolTip(
            "Refina el alfa del sujeto en CPU con un límite de 262.144 píxeles por región. "
            "Conserva la máscara base si la región es demasiado grande o el refinado falla.")
        area.addWidget(base)
        delivery_box = QGroupBox("Salida WebM")
        delivery_form = QFormLayout(delivery_box)
        delivery_form.setSpacing(7)
        delivery_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        delivery_form.addRow("Altura", self.bg_resolution)
        delivery_form.addRow("FPS", self.bg_fps)
        delivery_form.addRow("Calidad VP9", self.bg_crf)
        self.bg_audio_gain = QDoubleSpinBox()
        self.bg_audio_gain.setRange(-24.0, 0.0)
        self.bg_audio_gain.setDecimals(1)
        self.bg_audio_gain.setSingleStep(1.0)
        self.bg_audio_gain.setSuffix(" dB")
        self.bg_audio_gain.setToolTip("Reduce el audio del archivo exportado. El volumen del visor es independiente.")
        delivery_form.addRow("Ganancia de audio", self.bg_audio_gain)
        self.bg_protect_audio = QCheckBox("Corregir volumen y picos")
        self.bg_protect_audio.setChecked(True)
        self.bg_protect_audio.setToolTip("Mide la pista del fragmento y atenúa si supera −12 LUFS "
                                         "o −2,5 dBTP antes de codificar Opus. Conserva las pistas más suaves.")
        delivery_form.addRow(self.bg_protect_audio)
        compare_box = QGroupBox("Comparar modelos")
        compare_form = QFormLayout(compare_box)
        compare_form.setSpacing(9)
        self.compare_model_b = ProComboBox()
        self.compare_model_b.addItem("Automático · otro modelo", "auto")
        for name in mm.MODELS:
            self.compare_model_b.addItem(name, name)
        self.compare_model_b.setToolTip("Elige un segundo modelo instalado, distinto del modelo A.")
        compare_form.addRow("Modelo B", self.compare_model_b)
        compare_actions = QHBoxLayout()
        self.choose_model_a = QPushButton("Usar modelo A")
        self.choose_model_b = QPushButton("Usar modelo B")
        for button in (self.choose_model_a, self.choose_model_b):
            button.setObjectName("Ghost")
            button.setEnabled(False)
            compare_actions.addWidget(button)
        self.choose_model_a.clicked.connect(lambda: self._choose_compared_model(0))
        self.choose_model_b.clicked.connect(lambda: self._choose_compared_model(1))
        compare_form.addRow("Elegir resultado", compare_actions)
        self.compare_hint = QLabel(
            "Modelo A = selección principal. Compara A y B sobre el mismo fotograma, "
            "con iguales filtros y sin cambiar la exportación hasta elegir.")
        self.compare_hint.setObjectName("HintSoft")
        self.compare_hint.setWordWrap(True)
        compare_form.addRow(self.compare_hint)
        refine = QGroupBox("Bordes y estabilidad")
        options = QFormLayout(refine)
        options.setSpacing(9)
        options.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.bg_feather = ProComboBox()
        for label, level in (("Original, sin filtro", 0), ("Suave", 1), ("Más suave", 2)):
            self.bg_feather.addItem(label, level)
        self.bg_feather.setToolTip("Suaviza el canal alfa; comienza en Original para proteger cabello fino.")
        self.bg_dehalo = ProComboBox()
        for label, level in (("Desactivado", 0), ("Antihalos suave", 1), ("Antihalos mayor", 2)):
            self.bg_dehalo.addItem(label, level)
        self.bg_dehalo.setToolTip("Refina el color de contornos junto a regiones sólidas.")
        self.bg_temporal = ProComboBox()
        for label, level in (("Desactivada", 0), ("Suave (como v0.3)", 1), ("Mayor en zonas quietas", 2)):
            self.bg_temporal.addItem(label, level)
        self.bg_temporal.setCurrentIndex(1)
        self.bg_temporal.setToolTip("Solo ayuda con parpadeo de partes casi estáticas.")
        self.bg_spill = ProComboBox()
        for label, level in (("Desactivado (recomendado)", 0),
                             ("Pantalla verde · suave", 1), ("Pantalla verde · fuerte", 2)):
            self.bg_spill.addItem(label, level)
        self.bg_spill.setToolTip("Reduce verde de bordes solo al detectar fondo verde real. No cambia alfa. Cuidado con prendas verdes.")
        self.bg_time = QDoubleSpinBox()
        self.bg_time.setRange(0, 999999)
        self.bg_time.setDecimals(2)
        self.bg_time.setValue(4.5)
        options.addRow("Suavidad", self.bg_feather)
        options.addRow("Antihalos", self.bg_dehalo)
        options.addRow("Antiparpadeo", self.bg_temporal)
        options.addRow("Limpieza verde", self.bg_spill)
        options.addRow("Borde ±1 px", self.bg_border)
        options.addRow("Segundo previo", self.bg_time)
        options.addRow(self.bg_experimental_matte)
        area.addWidget(refine)
        area.addWidget(delivery_box)
        area.addWidget(compare_box)
        fades = QGroupBox("Transiciones")
        fade_form = QFormLayout(fades)
        fade_form.setSpacing(8)
        self.fade_in = QCheckBox("Entrada")
        self.fade_in.setChecked(True)
        self.fade_out = QCheckBox("Salida")
        self.fade_out.setChecked(True)
        self.fade_in_type = ProComboBox()
        self.fade_out_type = ProComboBox()
        for style, label in transitions.TRANSITION_STYLES.items():
            self.fade_in_type.addItem(label, style)
            self.fade_out_type.addItem(label, style)
        self.fade_in.toggled.connect(self.fade_in_type.setEnabled)
        self.fade_out.toggled.connect(self.fade_out_type.setEnabled)
        self.fade_audio = QCheckBox("Desvanecer también el audio")
        self.fade_audio.setChecked(True)
        self.fade_duration = QDoubleSpinBox()
        self.fade_duration.setRange(0.0, 5.0)
        self.fade_duration.setSingleStep(0.1)
        self.fade_duration.setDecimals(1)
        self.fade_duration.setSuffix(" s")
        self.fade_duration.setValue(0.6)
        self.fade_duration.setToolTip("Duración por extremo; se adapta a videos cortos.")
        fade_form.addRow(self.fade_in, self.fade_in_type)
        fade_form.addRow(self.fade_out, self.fade_out_type)
        fade_form.addRow("Duración", self.fade_duration)
        fade_form.addRow(self.fade_audio)
        previews = QHBoxLayout()
        self.fade_preview_in = QPushButton("Ver entrada")
        self.fade_preview_in.setObjectName("Ghost")
        self.fade_preview_in.setEnabled(False)
        self.fade_preview_in.clicked.connect(lambda: self._preview_transition("in"))
        previews.addWidget(self.fade_preview_in)
        self.fade_preview_out = QPushButton("Ver salida")
        self.fade_preview_out.setObjectName("Ghost")
        self.fade_preview_out.setEnabled(False)
        self.fade_preview_out.clicked.connect(lambda: self._preview_transition("out"))
        previews.addWidget(self.fade_preview_out)
        fade_form.addRow("Vista IA", previews)
        hint = QLabel("Reproduce el tramo IN–OUT para ver el efecto sobre el video original. "
                      "Ver entrada y Ver salida muestran la transición sobre el recorte con alfa.")
        hint.setWordWrap(True)
        hint.setObjectName("HintSoft")
        fade_form.addRow(hint)
        area.addWidget(fades)
        area.addStretch(1)
        scroll.setWidget(inner)
        frame_layout.addWidget(scroll, 1)

        dock = QFrame()
        dock.setObjectName("ActionDock")
        dock.setMinimumHeight(83)
        dock_layout = QVBoxLayout(dock)
        dock_layout.setContentsMargins(9, 9, 9, 9)
        dock_layout.setSpacing(6)
        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.bg_preview = QPushButton("Vista previa")
        self.bg_preview.setObjectName("Accent")
        self.bg_preview.setToolTip("Generar imagen original/recorte y abrir el comparador.")
        self.bg_preview.clicked.connect(lambda: self.run_job("preview_bg"))
        action_row.addWidget(self.bg_preview)
        self.bg_export = QPushButton("Exportar WebM")
        self.bg_export.setObjectName("Primary")
        self.bg_export.setToolTip("Exportar video VP9 transparente y conservar audio; no pisa el original.")
        self.bg_export.clicked.connect(lambda: self.run_job("export_bg"))
        action_row.addWidget(self.bg_export)
        dock_layout.addLayout(action_row)
        tools_row = QHBoxLayout()
        tools_row.setSpacing(6)
        self.bg_compare = QPushButton("Comparar A/B")
        self.bg_compare.setObjectName("Ghost")
        self.bg_compare.setToolTip("Procesa un cuadro con dos modelos y muestra tablero, blanco, negro, alfa y diferencias. Nunca modifica el original.")
        self.bg_compare.clicked.connect(lambda: self.run_job("compare_models"))
        tools_row.addWidget(self.bg_compare)
        self.probe = QPushButton("Comprobar RTX / CUDA")
        self.probe.setObjectName("Ghost")
        self.probe.clicked.connect(lambda: self.run_job("probe_gpu"))
        tools_row.addWidget(self.probe)
        dock_layout.addLayout(tools_row)
        frame_layout.addWidget(dock)

        self.preset_choice.currentIndexChanged.connect(self._apply_selected_preset)
        for widget in (self.bg_model, self.bg_resolution, self.bg_fps, self.bg_border,
                       self.bg_feather, self.bg_dehalo, self.bg_temporal, self.bg_spill, self.bg_crf,
                       self.fade_in_type, self.fade_out_type):
            widget.currentIndexChanged.connect(self._mark_manual)
        for option in (self.fade_in, self.fade_out, self.fade_audio):
            option.toggled.connect(self._mark_manual)
        self.fade_duration.valueChanged.connect(self._mark_manual)
        self._refresh_preset_options()
        return container

    def _transition_values(self) -> dict:
        return dict(fade_in=self.fade_in.isChecked(), fade_out=self.fade_out.isChecked(),
                    fade_audio=self.fade_audio.isChecked(), fade_duration=self.fade_duration.value(),
                    transition_in=self.fade_in_type.currentData(), transition_out=self.fade_out_type.currentData())

    def _preset_values(self) -> dict:
        return {
            "model": self.bg_model.currentData(),
            "resolution": self.bg_resolution.currentText(),
            "fps": self.bg_fps.currentText(),
            "border": int(self.bg_border.currentText()),
            "feather": int(self.bg_feather.currentData()),
            "dehalo": int(self.bg_dehalo.currentData()),
            "temporal": int(self.bg_temporal.currentData()),
            "spill": int(self.bg_spill.currentData()),
            "crf": int(self.bg_crf.currentData()),
            "transitions": self._transition_values(),
        }

    def _refresh_preset_options(self, selected=None):
        self._preset_loading = True
        self.preset_choice.clear()
        self.preset_choice.addItem("Ajustes manuales", "")
        for name in presets.PRESETS:
            self.preset_choice.addItem(name, "built|" + name)
        for name in sorted(self.custom_presets, key=str.casefold):
            self.preset_choice.addItem("★ " + name, "custom|" + name)
        index = self.preset_choice.findData(selected) if selected else 0
        self.preset_choice.setCurrentIndex(index if index >= 0 else 0)
        self._preset_loading = False
        self.delete_preset.setEnabled(bool(selected and selected.startswith("custom|")))

    def _mark_manual(self, *_):
        if self._preset_loading:
            return
        if self.preset_choice.currentData():
            self._preset_loading = True
            self.preset_choice.setCurrentIndex(0)
            self._preset_loading = False
        self.delete_preset.setEnabled(False)
        self.preset_note.setText("Configuración personalizada · Guarda tus ajustes si quieres reutilizarlos.")

    def _apply_selected_preset(self, *_):
        if self._preset_loading:
            return
        selected = self.preset_choice.currentData()
        if not selected:
            self.delete_preset.setEnabled(False)
            return
        category, name = selected.split("|", 1)
        data = presets.PRESETS[name] if category == "built" else self.custom_presets[name]
        self._preset_loading = True
        try:
            self.bg_model.setCurrentIndex(self.bg_model.findData(data["model"]))
            self.bg_resolution.setCurrentText(data["resolution"])
            self.bg_fps.setCurrentText(data["fps"])
            self.bg_border.setCurrentText(str(data["border"]))
            for widget, key in ((self.bg_feather, "feather"), (self.bg_dehalo, "dehalo"),
                                (self.bg_temporal, "temporal"), (self.bg_spill, "spill"),
                                (self.bg_crf, "crf")):
                idx = widget.findData(data[key])
                if idx >= 0:
                    widget.setCurrentIndex(idx)
            effects = data.get("transitions")
            if effects is not None:
                self.fade_in.setChecked(effects["fade_in"])
                self.fade_out.setChecked(effects["fade_out"])
                self.fade_audio.setChecked(effects["fade_audio"])
                self.fade_duration.setValue(effects["fade_duration"])
                self.fade_in_type.setCurrentIndex(self.fade_in_type.findData(effects["transition_in"]))
                self.fade_out_type.setCurrentIndex(self.fade_out_type.findData(effects["transition_out"]))
        finally:
            self._preset_loading = False
        self.delete_preset.setEnabled(category == "custom")
        self.preset_note.setText("Preset aplicado: " + name + ". Puedes ajustar cualquier control sin modificar el guardado.")

    def _save_preset(self):
        name, accepted = QInputDialog.getText(self, "Guardar preset",
                                              "Nombre de la configuración personal:")
        if not accepted:
            return
        try:
            name = presets.validate_name(name)
            updated = dict(self.custom_presets)
            if name in updated:
                answer = QMessageBox.question(
                    self, "Reemplazar preset",
                    f"¿Actualizar el preset personal «{name}»?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if answer != QMessageBox.Yes:
                    return
            updated[name] = presets.validate(self._preset_values(), PRESET_MODELS)
            presets.save_custom(self.settings, updated, PRESET_MODELS)
            self.custom_presets = updated
        except ValueError as exc:
            QMessageBox.warning(self, "No se pudo guardar", str(exc))
            return
        self._refresh_preset_options("custom|" + name)
        self.preset_note.setText("Preset guardado localmente: " + name)

    def _delete_preset(self):
        selected = self.preset_choice.currentData() or ""
        if not selected.startswith("custom|"):
            return
        name = selected.split("|", 1)[1]
        response = QMessageBox.question(
            self, "Eliminar preset personal",
            f"¿Eliminar «{name}»? No afecta tus videos ni los presets incluidos.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if response != QMessageBox.Yes:
            return
        updated = dict(self.custom_presets)
        updated.pop(name, None)
        presets.save_custom(self.settings, updated, PRESET_MODELS)
        self.custom_presets = updated
        self._refresh_preset_options()
        self.preset_note.setText("Preset eliminado. Los ajustes del panel se conservaron.")

    def _alpha_tab(self):
        """Alpha Restoration: flujo aislado de quitar fondo y upscaling."""
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 9, 3, 0)
        layout.setSpacing(9)

        hero = QFrame()
        hero.setObjectName("AlphaHero")
        hero.setMinimumHeight(104)
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(15, 13, 15, 12)
        hero_layout.setSpacing(6)
        eyebrow = QLabel("RESTORATION LAB   /   ALPHA CHANNEL")
        eyebrow.setObjectName("Eyebrow")
        hero_layout.addWidget(eyebrow)
        title = QLabel("REFINAR TRANSPARENCIA")
        title.setObjectName("PageTitle")
        hero_layout.addWidget(title)
        caption = QLabel("Para WebM que ya tiene alfa. No vuelve a eliminar el fondo "
                         "ni crea partes de cabello que faltan.")
        caption.setObjectName("Hint")
        caption.setWordWrap(True)
        hero_layout.addWidget(caption)
        layout.addWidget(hero)

        preset_card = QFrame()
        preset_card.setObjectName("Panel")
        preset_layout = QVBoxLayout(preset_card)
        preset_layout.setContentsMargins(14, 10, 14, 12)
        preset_layout.setSpacing(6)
        name = QLabel("PERFIL DE RESTAURACIÓN")
        name.setObjectName("SectionTitle")
        preset_layout.addWidget(name)
        self.alpha_preset = ProComboBox()
        self.alpha_preset.addItem("Ajustes manuales", None)
        for label, values in alpha.PRESETS.items():
            self.alpha_preset.addItem(label, dict(values))
        preset_layout.addWidget(self.alpha_preset)
        preset_layout.addWidget(QLabel("El preset Filmora preserva el alfa y corrige halos en color."))
        layout.addWidget(preset_card)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        settings = QVBoxLayout(inner)
        settings.setContentsMargins(4, 5, 8, 8)
        settings.setSpacing(10)
        base = QGroupBox("PRESERVACIÓN DEL CANAL ALFA")
        body = QVBoxLayout(base)
        body.setSpacing(7)
        self.alpha_preserve = QCheckBox("Conservar máscara alfa original")
        self.alpha_preserve.setChecked(True)
        self.alpha_preserve.setToolTip(
            "Activado: los píxeles de alfa no se modifican; solo se refinan colores en el borde.")
        body.addWidget(self.alpha_preserve)
        caution = QLabel(
            "Modo seguro: no modifica la máscara aprobada por Filmora. "
            "Desactívalo para habilitar suavidad, residuos y estabilización.")
        caution.setObjectName("HintSoft")
        caution.setWordWrap(True)
        body.addWidget(caution)
        settings.addWidget(base)

        refine = QGroupBox("RETOQUE DE BORDES Y ESTABILIDAD")
        form = QFormLayout(refine)
        form.setSpacing(9)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.alpha_dehalo = ProComboBox()
        for label, value in (("Sin corrección", 0), ("Suave", 1), ("Mayor", 2)):
            self.alpha_dehalo.addItem(label, value)
        self.alpha_dehalo.setCurrentIndex(1)
        self.alpha_feather = ProComboBox()
        for label, value in (("Sin suavidad", 0), ("Suave", 1), ("Mayor", 2)):
            self.alpha_feather.addItem(label, value)
        self.alpha_temporal = ProComboBox()
        for label, value in (("Desactivada", 0), ("Suave", 1), ("Alta · zonas quietas", 2)):
            self.alpha_temporal.addItem(label, value)
        self.alpha_specks = ProComboBox()
        for label, value in (("Desactivado", 0), ("Partículas pequeñas", 1), ("Limpieza mayor", 2)):
            self.alpha_specks.addItem(label, value)
        self.alpha_specks.setToolTip(
            "Puede eliminar accesorios o mechones aislados muy pequeños. Desactivado por defecto.")
        self.alpha_fps = ProComboBox()
        self.alpha_fps.addItems(["Original", "30", "60"])
        self.alpha_time = QDoubleSpinBox()
        self.alpha_time.setRange(0, 999999)
        self.alpha_time.setDecimals(2)
        self.alpha_time.setValue(4.5)
        form.addRow("Corregir halos", self.alpha_dehalo)
        form.addRow("Suavidad alfa", self.alpha_feather)
        form.addRow("Estabilidad", self.alpha_temporal)
        form.addRow("Quitar residuos", self.alpha_specks)
        form.addRow("FPS salida", self.alpha_fps)
        form.addRow("Segundo previo", self.alpha_time)
        settings.addWidget(refine)
        details = QLabel(
            "Transparencia real decodificada con libvpx; conserva la pista de música. "
            "El modo intensivo puede eliminar detalles finos: siempre revisa la vista previa.")
        details.setObjectName("HintSoft")
        details.setWordWrap(True)
        settings.addWidget(details)
        settings.addStretch(1)
        scroll.setWidget(inner)
        layout.addWidget(scroll, 1)

        dock = QFrame()
        dock.setObjectName("ActionDock")
        dock_layout = QVBoxLayout(dock)
        dock_layout.setContentsMargins(12, 11, 12, 11)
        dock_layout.setSpacing(7)
        heading = QLabel("ACCIONES  /  ALPHA RESTORATION")
        heading.setObjectName("Eyebrow")
        dock_layout.addWidget(heading)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.alpha_preview = QPushButton("Comparar máscara")
        self.alpha_preview.setObjectName("Accent")
        self.alpha_preview.setToolTip("Generar comparación y máscara de transparencia sin modificar el video.")
        self.alpha_preview.clicked.connect(lambda: self.run_job("preview_alpha"))
        row.addWidget(self.alpha_preview)
        self.alpha_export = QPushButton("Exportar WebM refinado")
        self.alpha_export.setObjectName("Primary")
        self.alpha_export.setToolTip("Crear nuevo WebM VP9 con audio y transparencia; nunca modifica el original.")
        self.alpha_export.clicked.connect(lambda: self.run_job("export_alpha"))
        row.addWidget(self.alpha_export)
        dock_layout.addLayout(row)
        layout.addWidget(dock)

        self.alpha_preset.currentIndexChanged.connect(self._apply_alpha_preset)
        self.alpha_preserve.toggled.connect(self._refresh_alpha_controls)
        self.alpha_preserve.toggled.connect(self._mark_alpha_manual)
        for item in (self.alpha_dehalo, self.alpha_feather,
                     self.alpha_temporal, self.alpha_specks):
            item.currentIndexChanged.connect(self._mark_alpha_manual)
        self._refresh_alpha_controls()
        self.alpha_preset.setCurrentIndex(1)  # preset seguro Filmora, sin alterar máscara
        return container

    def _refresh_alpha_controls(self, *_):
        locked = self.alpha_preserve.isChecked()
        for widget in (self.alpha_feather, self.alpha_temporal, self.alpha_specks):
            widget.setEnabled(not locked)

    def _mark_alpha_manual(self, *_):
        if getattr(self, "_alpha_loading", False):
            return
        if self.alpha_preset.currentIndex() != 0:
            self._alpha_loading = True
            self.alpha_preset.setCurrentIndex(0)
            self._alpha_loading = False

    def _apply_alpha_preset(self, *_):
        if getattr(self, "_alpha_loading", False):
            return
        preset = self.alpha_preset.currentData()
        if not isinstance(preset, dict):
            return
        self._alpha_loading = True
        try:
            self.alpha_preserve.setChecked(preset["preserve"])
            for widget, key in ((self.alpha_dehalo, "dehalo"),
                                (self.alpha_feather, "feather"),
                                (self.alpha_temporal, "temporal"),
                                (self.alpha_specks, "specks")):
                idx = widget.findData(preset[key])
                if idx >= 0:
                    widget.setCurrentIndex(idx)
        finally:
            self._alpha_loading = False
        self._refresh_alpha_controls()

    def _upscale_tab(self):
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(1, 8, 3, 8)
        layout.setSpacing(8)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        inner = QWidget()
        area = QVBoxLayout(inner)
        area.setContentsMargins(3, 4, 7, 4)
        area.setSpacing(12)
        controls = QGroupBox("Modelo e intensidad")
        form = QFormLayout(controls)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.up_method = ProComboBox()
        for mode, (label, strength) in upscale.MODES.items():
            self.up_method.addItem(f"{label} · {strength:.0%}", mode)
        self.up_method.addItem("Personalizado", "custom")
        self.up_model = ProComboBox()
        self.up_model.addItems(upscale.PRESETS)
        self.up_amount = QSlider(Qt.Horizontal)
        self.up_amount.setRange(0, 100)
        self.up_amount.setAccessibleName("Intensidad de IA")
        self.up_percent = QSpinBox()
        self.up_percent.setRange(0, 100)
        self.up_percent.setSuffix(" %")
        self.up_percent.setAccessibleName("Porcentaje de IA")
        self.up_amount.valueChanged.connect(self.up_percent.setValue)
        self.up_percent.valueChanged.connect(self.up_amount.setValue)
        self.up_amount.valueChanged.connect(self._sync_intensity)
        self.up_method.currentIndexChanged.connect(self._apply_up_profile)
        self.up_model.currentIndexChanged.connect(self._sync_up_model)
        intensity = QHBoxLayout()
        intensity.addWidget(self.up_amount, 1)
        intensity.addWidget(self.up_percent)
        form.addRow("Perfil", self.up_method)
        form.addRow("Modelo IA", self.up_model)
        form.addRow("Intensidad", intensity)
        self.up_hint = QLabel()
        self.up_hint.setObjectName("Hint")
        self.up_hint.setWordWrap(True)
        form.addRow(self.up_hint)
        area.addWidget(controls)

        filters = QGroupBox("Restauración opcional")
        choices = QVBoxLayout(filters)
        self.up_clean = QCheckBox("Limpiar artefactos de compresión")
        self.up_clean.setToolTip("Suaviza bloques y ruido antes de ampliar. Puede borrar textura fina.")
        self.up_sharp = QCheckBox("Nitidez adaptativa")
        self.up_sharp.setToolTip("Realza líneas dentro del contraste local.")
        self.up_temporal = QCheckBox("Estabilizar detalles entre cuadros")
        self.up_temporal.setToolTip("Usa el cuadro anterior en zonas estables y descarta cambios bruscos.")
        for item in (self.up_clean, self.up_sharp, self.up_temporal):
            choices.addWidget(item)
        area.addWidget(filters)

        output = QGroupBox("Resolución y exportación")
        form = QFormLayout(output)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.up_scale = ProComboBox()
        for factor in upscale.SCALES:
            self.up_scale.addItem(f"{factor}× el original", factor)
        for target in upscale.TARGETS:
            self.up_scale.addItem("4K UHD · 2160p" if target == 2160 else f"{target}p", target)
        self.up_scale.setToolTip("Conserva las proporciones. En video vertical los píxeles indican el ancho.")
        self.up_fps = ProComboBox()
        self.up_fps.addItems(["Original", "30", "60"])
        self.up_quality = ProComboBox()
        for label, (mp4, webm) in upscale.QUALITY.items():
            self.up_quality.addItem(f"{label} · CRF {mp4} / {webm}", label)
        self.up_quality.setToolTip("CRF de MP4 / WebM. Un valor menor conserva más detalle y suele ocupar más.")
        self.up_time = QDoubleSpinBox()
        self.up_time.setRange(0, 999999)
        self.up_time.setDecimals(3)
        self.up_time.setSuffix(" s")
        self.up_time.setValue(4.5)
        form.addRow("Salida", self.up_scale)
        form.addRow("FPS", self.up_fps)
        form.addRow("Calidad", self.up_quality)
        form.addRow("Comparar en", self.up_time)
        note = QLabel("MP4 · H.264   /   WebM con alfa · VP9\nColor BT.709 y primera pista de audio.")
        note.setObjectName("Hint")
        note.setWordWrap(True)
        form.addRow(note)
        area.addWidget(output)
        area.addStretch(1)
        scroll.setWidget(inner)
        layout.addWidget(scroll, 1)
        self.up_method.setCurrentIndex(self.up_method.findData(upscale.DEFAULT_MODE))
        self._apply_up_profile()

        dock = QFrame()
        dock.setObjectName("ActionDock")
        row = QHBoxLayout(dock)
        row.setContentsMargins(10, 10, 10, 10)
        row.setSpacing(8)
        self.up_preview = QPushButton("Comparar detalle")
        self.up_preview.setObjectName("Accent")
        self.up_preview.clicked.connect(lambda: self.run_job("preview_up"))
        row.addWidget(self.up_preview, 1)
        self.up_export = QPushButton("Mejorar video")
        self.up_export.setObjectName("Primary")
        self.up_export.clicked.connect(lambda: self.run_job("export_up"))
        row.addWidget(self.up_export, 1)
        layout.addWidget(dock)
        return container

    def _apply_up_profile(self):
        mode = self.up_method.currentData()
        if mode == "custom":
            return
        if mode == "mmd":
            with QSignalBlocker(self.up_model):
                self.up_model.setCurrentIndex(0)
        self.up_amount.setValue(round(upscale.strength_for(mode) * 100))
        self._sync_intensity(self.up_amount.value())

    def _sync_up_model(self):
        if not self.up_model.currentIndex():
            self.up_method.setCurrentIndex(self.up_method.findData("mmd"))
        elif self.up_method.currentData() == "mmd":
            self.up_method.setCurrentIndex(self.up_method.findData("custom"))

    def _sync_intensity(self, value):
        mode = self.up_method.currentData()
        if mode != "custom" and value != round(upscale.strength_for(mode) * 100):
            self.up_method.setCurrentIndex(self.up_method.findData("custom"))
        self.up_model.setEnabled(value > 0)
        self.up_temporal.setEnabled(value > 0)
        self.up_hint.setText(f"{value} % de IA y {100 - value} % de Lanczos." if value
                             else "Solo Lanczos. No requiere Vulkan.")

    def _up_compare(self, before, after, strength):
        self._pause_playback()
        self.up_view.set_pair(before, after, strength)
        self.up_view.set_zoom(self.preview_zoom.currentText())
        self.preview_stack.setCurrentWidget(self.up_view)
        self.preview_title.setText(f"Detalle  /  {after.width} × {after.height}")
        self.audit.setText("Arrastra el divisor para comparar. Usa la rueda para ampliar y arrastra la imagen para moverla.")

    def _up_zoom(self, step):
        index = self.preview_zoom.currentIndex() + step
        self.preview_zoom.setCurrentIndex(max(0, min(index, self.preview_zoom.count() - 1)))

    def _models_tab(self):
        container = QWidget()
        area = QVBoxLayout(container)
        area.setContentsMargins(5, 13, 8, 11)
        area.setSpacing(12)
        title = QLabel("BIBLIOTECA DE MODELOS IA")
        title.setObjectName("PageTitle")
        area.addWidget(title)
        intro = QLabel("Gestiona modelos oficiales para fondos y retratos. "
                       "Solo se descargan cuando lo solicitas; el modelo anime ya viene incluido.")
        intro.setObjectName("Hint")
        intro.setWordWrap(True)
        area.addWidget(intro)
        group = QGroupBox("MODELO SELECCIONADO")
        form = QVBoxLayout(group)
        form.setContentsMargins(13, 25, 13, 13)
        form.setSpacing(10)
        self.model_picker = ProComboBox()
        self.model_picker.addItems(mm.MODELS)
        self.model_picker.currentTextChanged.connect(self.refresh_models)
        form.addWidget(self.model_picker)
        self.model_state = QLabel()
        self.model_state.setObjectName("Hint")
        self.model_state.setWordWrap(True)
        self.model_state.setMinimumHeight(73)
        form.addWidget(self.model_state)
        area.addWidget(group)
        availability = QGroupBox("DISPONIBILIDAD LOCAL")
        availability_layout = QVBoxLayout(availability)
        self.model_status_labels = {}
        for model_name in mm.MODELS:
            indicator = QLabel()
            indicator.setWordWrap(True)
            availability_layout.addWidget(indicator)
            self.model_status_labels[model_name] = indicator
        area.addWidget(availability)
        area.addStretch()
        dock = QFrame()
        dock.setObjectName("ActionDock")
        actions = QVBoxLayout(dock)
        actions.setContentsMargins(12, 12, 12, 12)
        self.install = QPushButton("Descargar modelo oficial")
        self.install.setObjectName("Accent")
        self.install.clicked.connect(lambda: self.run_job("download_model"))
        actions.addWidget(self.install)
        self.import_btn = QPushButton("Importar archivo ONNX verificado")
        self.import_btn.setObjectName("Ghost")
        self.import_btn.clicked.connect(lambda: self.run_job("import_model"))
        actions.addWidget(self.import_btn)
        area.addWidget(dock)
        return container

    def _preview_changed(self, *_):
        comparing = self.preview_stack.currentWidget() is self.up_view
        self.view_mode.setVisible(not comparing)
        self.ab_surface.setVisible(not comparing)
        if not comparing:
            self.up_view.clear()

    def refresh_models(self, *_):
        if not hasattr(self, "model_picker"):
            return
        for model_name, indicator in getattr(self, "model_status_labels", {}).items():
            ready = mm.is_ready(model_name)
            indicator.setText(("● " if ready else "○ ") + model_name + " · " + mm.status(model_name))
            indicator.setStyleSheet("color: #65d6b4;" if ready else "color: #a6b8ca;")
        name = self.model_picker.currentText()
        meta = mm.MODELS[name]
        self.model_state.setText(meta["description"] + "\nEstado: " + mm.status(name))
        self.install.setEnabled(name != "isnet-anime" and not mm.is_ready(name))
        self.import_btn.setEnabled(name != "isnet-anime" and not mm.is_ready(name))

    def browse(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "Seleccionar video", str(Path.home()),
            "Videos (*.mp4 *.mkv *.mov *.webm *.avi);;Todos (*.*)"
        )
        if filename:
            self.use_video(filename)

    def _timeline_range_changed(self, start: float, end: float):
        self.trim_in.blockSignals(True)
        self.trim_out.blockSignals(True)
        self.trim_in.setValue(start)
        self.trim_out.setValue(end)
        self.trim_in.blockSignals(False)
        self.trim_out.blockSignals(False)
        self.timeline_info.setText(
            timeline.timecode(start) + " → " + timeline.timecode(end) +
            " · " + timeline.timecode(end-start))
        self.timeline_message.setText("Arrastra los extremos del tramo para ajustar IN y OUT.")

    def _timeline_spin_changed(self, *_):
        if not self.timeline_ready:
            return
        try:
            self.timeline.set_range(self.trim_in.value(), self.trim_out.value())
        except ValueError:
            # Evita rangos inválidos sin bloquear Qt o borrar los datos.
            self._timeline_range_changed(self.timeline.start, self.timeline.end)

    def _timeline_scrubbed(self, second: float):
        self._pause_playback()
        self.play_clock.setText(timeline.timecode(second))
        self.timeline_info.setText(
            timeline.timecode(second) + "  /  " + timeline.timecode(self.timeline.duration))
        for field in (self.bg_time, self.up_time, self.alpha_time):
            field.setValue(second)
        if self.timeline.frames and not (self.worker and self.worker.isRunning()):
            index = min(len(self.timeline.frames)-1, max(0,
                        int(second/self.timeline.duration*len(self.timeline.frames))))
            self.last_image = self.timeline.frames[index]
            self.last_comparison = self.last_image
            self.view_mode.setCurrentIndex(0)
            self._fit_preview()
            self.preview_title.setText("FOTOGRAMA ORIGINAL  /  MINIATURA DE REFERENCIA")
            self.timeline_message.setText("Cursor " + timeline.timecode(second) +
                                          " · vista aproximada de miniatura")

    def _timeline_exact_preview(self, second):
        path = getattr(self, "filepath", None)
        if not path or (self.worker and self.worker.isRunning()):
            return
        self._pause_playback()
        self.player.setPosition(round(second * 1000))
        for old in self.preview_workers:
            old.requestInterruption()
        worker = timeline.FramePreviewWorker(path, second, self)
        self.preview_workers.append(worker)
        worker.ready.connect(self._timeline_exact_frame)
        worker.failed.connect(self._timeline_preview_failed)
        worker.finished.connect(lambda thread=worker: self._preview_worker_finished(thread))
        worker.start()

    def _timeline_exact_frame(self, path, second, frame):
        if path != getattr(self, "filepath", None):
            return
        if abs(self.timeline.position - second) > 1.1 / self.timeline.fps:
            return
        if (self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
                or (self.worker and self.worker.isRunning())):
            return
        self.last_image = QPixmap.fromImage(frame)
        self.last_comparison = self.last_image
        self.view_mode.setCurrentIndex(0)
        self.preview_title.setText("EDITOR DE CLIPS  /  " + timeline.timecode(second))
        self._fit_preview()
        self.timeline_message.setText("Fotograma real cargado en " + timeline.timecode(second))

    def _timeline_preview_failed(self, message):
        self.logs.appendPlainText("VISTA TIMELINE: " + message)

    def _preview_worker_finished(self, worker):
        if worker in self.preview_workers:
            self.preview_workers.remove(worker)
        worker.deleteLater()

    def _timeline_reset(self):
        if self.timeline_ready:
            self.timeline.set_range(0.0, self.timeline.duration)

    def _timeline_loaded(self, path, duration, fps, images):
        if self.sender() is not self.active_timeline_loader or path != getattr(self, "filepath", None):
            return
        self.timeline_ready = True
        self.timeline.setEnabled(True)
        self.timeline.setup(duration, fps, images)
        self.up_time.setMaximum(max(0, duration - 1 / fps))
        if self.timeline.frames:
            self.last_comparison = self.last_image = self.timeline.frames[0]
            self._fit_preview()
        for widget in (self.trim_in, self.trim_out):
            widget.setEnabled(True)
            widget.blockSignals(True)
            widget.setRange(0, duration)
            widget.setSingleStep(1/fps)
            widget.blockSignals(False)
        self._timeline_range_changed(0, duration)
        for button in (self.reset_trim, self.mark_in, self.mark_out, self.export_trim,
                       self.play_button, self.step_back, self.step_forward,
                       self.fade_preview_in, self.fade_preview_out):
            button.setEnabled(True)
        self.player.setSource(QUrl.fromLocalFile(path))
        self.timeline_message.setText("Miniaturas listas · Play reproduce el tramo IN–OUT con audio.")
        if self.worker is not None and self.worker.isRunning():
            self._enable_actions(False)

    def _timeline_failed(self, path, message):
        if self.sender() is self.active_timeline_loader and path == getattr(self, "filepath", None):
            self.timeline_message.setText("No se pudo generar la línea de tiempo.")
            self.logs.appendPlainText("TIMELINE: " + message)

    def _load_timeline(self, video: Path):
        # Invalidate even a previous import of the very same file.
        self.active_timeline_loader = None
        for old in self.thumbnail_workers:
            old.requestInterruption()
        self._last_playback_frame = None
        self._pause_playback()
        self.player.stop()
        self.player.setSource(QUrl())
        self.play_clock.setText(timeline.timecode(0))
        self.timeline_ready = False
        self.up_time.setMaximum(999999)
        self.up_time.setValue(4.5)
        self.timeline.frames = []
        self.timeline.ready = False
        self.timeline.update()
        self.timeline.setEnabled(False)
        self.timeline_message.setText("Generando miniaturas sin bloquear la interfaz...")
        for worker in self.preview_workers:
            worker.requestInterruption()
        for widget in (self.trim_in, self.trim_out,
                       self.reset_trim, self.mark_in, self.mark_out, self.export_trim,
                       self.play_button, self.step_back, self.step_forward,
                       self.fade_preview_in, self.fade_preview_out):
            widget.setEnabled(False)
        if video.stat().st_size < 1024:
            self.timeline_message.setText("Archivo demasiado pequeño para generar miniaturas.")
            return
        loader = timeline.TimelineLoader(str(video), self)
        self.active_timeline_loader = loader
        self.thumbnail_workers.append(loader)
        loader.ready.connect(self._timeline_loaded)
        loader.failed.connect(self._timeline_failed)
        loader.finished.connect(lambda thread=loader: self._timeline_worker_finished(thread))
        loader.start()

    def _timeline_worker_finished(self, worker):
        if worker in self.thumbnail_workers:
            self.thumbnail_workers.remove(worker)
        if self.active_timeline_loader is worker:
            self.active_timeline_loader = None
        worker.deleteLater()

    def use_video(self, path: str):
        video = Path(path)
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Tarea activa", "Finaliza el proceso antes de cambiar de video.")
            return
        if not video.is_file():
            QMessageBox.warning(self, "Archivo no encontrado", path)
            return
        self.file_label.setText(video.name)
        self.file_label.setToolTip(str(video))
        self.filepath = str(video)
        self.last_output = None
        self.open_output.setEnabled(False)
        self.play_export.setEnabled(self._webm_for_review() is not None)
        self.last_mask_image = None
        self.last_comparison = None
        self.last_image = None
        self.preview_stack.setCurrentWidget(self.preview_area)
        self.preview.setText("Preparando el video…")
        self.preview.adjustSize()
        self.preview_title.setText("Video de origen")
        self._clear_ab_comparison()
        self._set_transparency("SIN REVISAR", "Exporta un video para comprobar su transparencia.")
        self.state.setText("Archivo preparado: " + video.name)
        self._load_timeline(video)

    def _clear_ab_comparison(self):
        self.ab_previews = {}
        self.ab_models = None
        self.ab_surface.setCurrentIndex(0)
        self.ab_surface.setEnabled(False)
        self.choose_model_a.setEnabled(False)
        self.choose_model_b.setEnabled(False)
        self.compare_hint.setText(
            "Compara dos modelos con los mismos parámetros. El resultado no cambia "
            "el modelo de exportación hasta que pulses Usar modelo A/B.")

    def _select_ab_surface(self, *_):
        file = self.ab_previews.get(self.ab_surface.currentData())
        if file and file.is_file():
            self.view_mode.setCurrentIndex(0)
            self.last_mask_image = None
            self.load_comparison(file)
            self.preview_title.setText(
                "PRECISION EDITION  /  MODELOS A/B  /  " + self.ab_surface.currentData())

    def _choose_compared_model(self, index):
        if index not in (0, 1) or not self.ab_models or not self.ab_previews:
            return
        model = self.ab_models[index]
        self.bg_model.setCurrentText(model)
        self.compare_hint.setText("Modelo " + ("A" if index == 0 else "B") +
                                  " seleccionado para las próximas vistas previas y exportaciones: " +
                                  model + ". El otro resultado se conserva para comparar.")

    def run_job(self, operation: str):
        if self.worker is not None and self.worker.isRunning():
            QMessageBox.information(self, "Proceso activo", "Cancela o termina el proceso anterior.")
            return
        bg.STOP.clear()
        upscale.STOP.clear()
        alpha.STOP.clear()
        timeline.STOP.clear()
        self.model_cancel.clear()
        try:
            if operation in ("preview_bg", "export_bg", "compare_models", "preview_up", "export_up",
                             "preview_alpha", "export_alpha", "export_clip"):
                source = getattr(self, "filepath", None)
                if not source or not Path(source).is_file():
                    raise ValueError("Primero selecciona un video.")
            if operation in ("preview_bg", "export_bg", "compare_models", "probe_gpu"):
                selected_model = self.bg_model.currentData()
                model = mm.preferred_local_model() if selected_model == "auto" else selected_model
                if model is None or (selected_model != "auto" and not mm.is_ready(model)):
                    raise ValueError("El modelo no está instalado. Consulta Modelos IA.")
            if operation in ("preview_bg", "export_bg", "compare_models"):
                params = dict(source=source, model=model,
                              quality=self.bg_resolution.currentText(),
                              border=int(self.bg_border.currentText()),
                              backend=gpu.BACKENDS[self.bg_backend.currentText()],
                              feather=self.bg_feather.currentData(),
                              dehalo=self.bg_dehalo.currentData(),
                              temporal=self.bg_temporal.currentData(),
                              spill=self.bg_spill.currentData(),
                              **self._transition_values())
                if operation in ("preview_bg", "compare_models"):
                    params["at"] = self.bg_time.value()
                    params["preview_fps"] = int(self.bg_fps.currentText())
                    if self.timeline_ready:
                        params["start_time"] = self.timeline.start
                        params["end_time"] = self.timeline.end
                    if operation == "preview_bg":
                        params["preview_mode"] = self.bg_preview_mode.currentData()
                        params["experimental_matte"] = self.bg_experimental_matte.isChecked()
                    if operation == "compare_models":
                        alternative = self.compare_model_b.currentData()
                        if alternative == "auto":
                            alternative = mm.preferred_local_model(exclude=model)
                            if alternative is None:
                                raise ValueError("Instala un segundo modelo en Modelos IA para hacer la comparación.")
                        precision.validate_models(model, alternative)
                        params["model_a"] = params.pop("model")
                        params["model_b"] = alternative
                        params["quality_preset"] = params.pop("quality")
                        self.ab_models = (model, alternative)
                else:
                    params["fps"] = int(self.bg_fps.currentText())
                    params["crf"] = int(self.bg_crf.currentData())
                    params["audio_gain_db"] = self.bg_audio_gain.value()
                    params["protect_audio_peaks"] = self.bg_protect_audio.isChecked()
            elif operation in ("preview_up", "export_up"):
                selected = upscale.PRESETS[self.up_model.currentText()]
                resolution = self.up_scale.currentData()
                mode = self.up_method.currentData()
                params = dict(source=source, model=selected, mode="mmd" if mode == "custom" else mode,
                              scale=resolution if resolution in upscale.SCALES else 2,
                              target=resolution if resolution in upscale.TARGETS else None,
                              intensity=self.up_amount.value(), cleanup=self.up_clean.isChecked(),
                              sharpness=self.up_sharp.isChecked(), temporal=self.up_temporal.isChecked(),
                              quality=self.up_quality.currentData())
                if self.up_fps.currentText() != "Original":
                    params["fps"] = float(self.up_fps.currentText())
                if operation == "preview_up":
                    params["preview_at"] = self.up_time.value()
            elif operation in ("preview_alpha", "export_alpha"):
                # La validación FFmpeg ocurre en StudioWorker, sin congelar Qt.
                params = {
                    "source": source, "preserve": self.alpha_preserve.isChecked(),
                    "feather": int(self.alpha_feather.currentData()),
                    "dehalo": int(self.alpha_dehalo.currentData()),
                    "temporal": int(self.alpha_temporal.currentData()),
                    "specks": int(self.alpha_specks.currentData())
                }
                if operation == "preview_alpha":
                    params["at"] = self.alpha_time.value()
                else:
                    params["fps"] = (None if self.alpha_fps.currentText() == "Original"
                                     else float(self.alpha_fps.currentText()))
            elif operation == "export_clip":
                if not self.timeline_ready:
                    raise ValueError("La línea de tiempo aún no está lista.")
                params = {"source": source, "start_time": self.timeline.start,
                          "end_time": self.timeline.end}
            elif operation == "probe_gpu":
                params = {"model": model}
            elif operation == "download_model":
                name = self.model_picker.currentText()
                if mm.is_ready(name) or name == "isnet-anime":
                    raise ValueError("El modelo ya está disponible.")
                params = {"name": name, "cancel_event": self.model_cancel}
            elif operation == "import_model":
                name = self.model_picker.currentText()
                filename, _ = QFileDialog.getOpenFileName(
                    self, "Importar ONNX oficial", str(Path.home()), "Modelo ONNX (*.onnx)"
                )
                if not filename:
                    return
                params = {"name": name, "path": Path(filename)}
            else:
                raise ValueError("Operación desconocida.")
        except Exception as ex:
            QMessageBox.warning(self, "Configuración", str(ex))
            return

        if operation in ("export_bg", "export_alpha", "export_up") and self.timeline_ready:
            if (self.timeline.start > 0.0001 or
                    self.timeline.end < self.timeline.duration - 0.0001):
                params["start_time"] = self.timeline.start
                params["end_time"] = self.timeline.end
        if operation in ("preview_bg", "export_bg", "compare_models", "preview_up", "export_up",
                         "preview_alpha", "export_alpha", "export_clip"):
            self.last_image = None
            self.last_comparison = None
            self.last_mask_image = None
            self._last_playback_frame = None
            if operation != "compare_models":
                self._clear_ab_comparison()
            else:
                self.ab_previews = {}
                self.ab_surface.setEnabled(False)
                self.choose_model_a.setEnabled(False)
                self.choose_model_b.setEnabled(False)
            self.view_mode.setCurrentIndex(0)
            self.preview_stack.setCurrentWidget(self.preview_area)
            self.preview.clear()
            self.preview.setMinimumSize(350, 250)
            self.preview.resize(350, 250)
            self.preview.setText("Procesando... Aquí aparecerá el resultado.")
            self.audit.setText("Comprobación visual pendiente.")
        self._pause_playback()
        if operation not in ("preview_bg", "export_bg", "compare_models"):
            bg.preview_sessions.clear()
        self.worker = StudioWorker(operation, params, self)
        if operation == "preview_up":
            self.worker.upscale_ready.connect(self._up_compare)
        self.worker.report.connect(self._on_log)
        self.worker.completed.connect(self._complete)
        self.worker.start()
        self.state.setText("Procesando: " + operation.replace("_", " "))
        self.progress.setRange(0, 0)
        self.cancel.setEnabled(True)
        self._enable_actions(False)
        self.logs.appendPlainText("▶ " + operation)
        if (operation in ("preview_bg", "export_bg", "compare_models", "probe_gpu")
                and selected_model == "auto"):
            self.logs.appendPlainText("Modelo seleccionado automáticamente: " + model)

    def _enable_actions(self, ready: bool):
        self.open_output.setEnabled(ready and self.last_output is not None and self.last_output.is_file())
        self.play_export.setEnabled(ready and self._webm_for_review() is not None)
        for button in (self.bg_preview, self.bg_export, self.bg_compare, self.up_preview, self.up_export,
                       self.alpha_preview, self.alpha_export,
                       self.probe, self.install, self.import_btn, self.save_preset,
                       self.reset_trim, self.mark_in, self.mark_out, self.export_trim,
                        self.play_button, self.step_back, self.step_forward,
                        self.fade_preview_in, self.fade_preview_out):
            button.setEnabled(ready)
        if hasattr(self, "timeline"):
            self.timeline.setEnabled(ready and self.timeline_ready)
            self.trim_in.setEnabled(ready and self.timeline_ready)
            self.trim_out.setEnabled(ready and self.timeline_ready)
            for button in (self.reset_trim, self.mark_in, self.mark_out, self.export_trim,
                           self.play_button, self.step_back, self.step_forward,
                           self.fade_preview_in, self.fade_preview_out):
                button.setEnabled(ready and self.timeline_ready)
        if hasattr(self, "ab_surface"):
            self.ab_surface.setEnabled(ready and bool(self.ab_previews))
            self.choose_model_a.setEnabled(ready and bool(self.ab_previews))
            self.choose_model_b.setEnabled(ready and bool(self.ab_previews))
            self.compare_model_b.setEnabled(ready)
        if hasattr(self, "alpha_preset"):
            self.alpha_preset.setEnabled(ready)
            self.alpha_preserve.setEnabled(ready)
        if hasattr(self, "preset_choice"):
            self.preset_choice.setEnabled(ready)
            self.delete_preset.setEnabled(
                ready and bool((self.preset_choice.currentData() or "").startswith("custom|")))
        if ready:
            self.refresh_models()

    def _set_transparency(self, status: str, detail: str, detected=False):
        self.transparency_status = status
        self.alpha_badge.setText("TRANSPARENCIA  ·  " + status)
        self.alpha_badge.setToolTip(detail)
        self.alpha_badge.setObjectName("ChipActive" if detected else "Chip")
        self.alpha_badge.style().unpolish(self.alpha_badge)
        self.alpha_badge.style().polish(self.alpha_badge)

    def _on_log(self, message: str):
        self.logs.appendPlainText(message)
        if message.startswith("CUDA ACTIVO"):
            self.cuda_badge.setText("RTX  ·  CUDA ACTIVO")
            self.cuda_badge.setObjectName("ChipActive")
            self.cuda_badge.style().unpolish(self.cuda_badge)
            self.cuda_badge.style().polish(self.cuda_badge)
            self.state.setText("Aceleración CUDA confirmada con una prueba de inferencia.")
        elif message.startswith(("CUDA NO DISPONIBLE", "CUDA no", "Memoria CUDA insuficiente:")):
            self.cuda_badge.setText("RTX  ·  CPU DISPONIBLE")
            self.cuda_badge.setObjectName("Chip")
            self.cuda_badge.style().unpolish(self.cuda_badge)
            self.cuda_badge.style().polish(self.cuda_badge)
        if message.startswith("ALPHA RESTORATION:") and self.last_output is None:
            self._set_transparency("ORIGEN CON ALFA", "El archivo de origen declara un canal alfa.")
        if message.startswith("COMPARACION A/B "):
            key, separator, filename = message.partition(":")
            surface = key.removeprefix("COMPARACION A/B ").strip()
            if separator and surface in precision.SURFACES:
                file = Path(filename.strip())
                if file.is_file():
                    self.ab_previews[surface] = file
                    self.ab_surface.setEnabled(True)
                    if self.ab_surface.currentData() == surface:
                        self._select_ab_surface()
        if message.startswith("COMPARACION A/B LISTA:"):
            if self.ab_previews and self.ab_models:
                self.choose_model_a.setEnabled(True)
                self.choose_model_b.setEnabled(True)
                self.compare_hint.setText(
                    "Comparación guardada. Examina tablero/blanco/negro/alfa/diferencias. "
                    "Después elige A o B para exportar. La diferencia de alfa no indica un ganador.")
        if message.startswith("TIEMPOS A/B: ") and self.ab_previews and self.ab_models:
            self.compare_hint.setText(message.removeprefix("TIEMPOS A/B: ") + " Elige A o B para exportar.")
        if message.startswith("MÁSCARA ALFA:"):
            mask = Path(message.split(":", 1)[1].strip())
            if mask.is_file():
                self.last_mask_image = mask
                if self.view_mode.currentIndex() == 1:
                    self._choose_preview_mode()
        if message.startswith("RESULTADO DEL VIDEO:"):
            candidate = Path(message.split(":", 1)[1].strip())
            if candidate.is_file():
                self.last_output = candidate
                self._set_transparency("EN REVISIÓN", "Comprobando fotogramas de " + candidate.name)
                self.open_output.setEnabled(True)
        if message.startswith("ALFA REAL EN VIDEO:"):
            samples = re.match(r"ALFA REAL EN VIDEO: (\d+)/(\d+) muestras", message)
            if samples and int(samples[2]):
                detected = int(samples[1]) > 0
                self._set_transparency("DETECTADA" if detected else "NO DETECTADA", message, detected)
            self.audit.setText(message)
        elif message.startswith("ADVERTENCIA:"):
            self.audit.setText(message)
        elif message.startswith("SALIDA OPACA:"):
            self._set_transparency("SALIDA OPACA", message)
            self.audit.setText(message)
        elif message.startswith(("AVISO: el video se exportó", "AVISO: revisión posterior cancelada")):
            if self.transparency_status == "EN REVISIÓN":
                self._set_transparency("SIN REVISAR", message)
            self.audit.setText(message)
        elif message.startswith(("Precision Matting experimental aplicado", "Precision Matting omitido")):
            self.audit.setText(message)
        if message.startswith("COMPARACIÓN ANTES/DESPUÉS:"):
            file = Path(message.split(":", 1)[1].strip())
            self.load_comparison(file)
        match = re.search(r"PROGRESO\s+([\d.]+)%", message)
        if match:
            self.progress.setRange(0, 100)
            self.progress.setValue(min(100, round(float(match.group(1)))))
            self.state.setText(message)
        if "Componiendo transparencia:" in message:
            self.state.setText("Upscaling: " + message)
        if message.startswith("ERROR"):
            self.state.setText("Error: revisa el registro")

    def open_last_output(self):
        if self.last_output and self.last_output.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_output)))

    def _webm_for_review(self):
        for value in (self.last_output, getattr(self, "filepath", None)):
            if value:
                path = Path(value)
                if path.suffix.lower() == ".webm" and path.is_file():
                    return path
        return None

    def play_webm_result(self):
        source = self._webm_for_review()
        if source is None or (self.worker and self.worker.isRunning()):
            return
        self._pause_playback()
        dialog = WebMPlaybackDialog(source, self.play_volume.value(), self)
        dialog.exec()
        dialog.deleteLater()

    def load_comparison(self, file: Path):
        if not file.is_file():
            return
        pixmap = QPixmap(str(file))
        if pixmap.isNull():
            return
        self._pause_playback()
        self.last_comparison = pixmap
        self.last_image = pixmap
        self.preview_title.setText("VISTA PREVIA  /  RESULTADO REAL")
        self._choose_preview_mode()

    def _choose_preview_mode(self, *_):
        if (self.preview_stack.currentWidget() is self.playback_view
                and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState):
            with QSignalBlocker(self.view_mode):
                self.view_mode.setCurrentIndex(0)
            return
        if self.view_mode.currentIndex() == 1 and self.last_mask_image:
            mask = QPixmap(str(self.last_mask_image))
            if not mask.isNull():
                self.last_image = mask
            else:
                self.last_image = self.last_comparison
        else:
            self.last_image = self.last_comparison
        self._fit_preview()

    def _change_preview_zoom(self, mode):
        if self.preview_stack.currentWidget() is self.up_view:
            self.up_view.set_zoom(mode)
        elif self.preview_stack.currentWidget() is self.playback_view:
            self.playback_view.set_zoom(mode)
        else:
            self._fit_preview()

    def _fit_preview(self, *_):
        if self.last_image is None:
            return
        self._last_playback_frame = None
        self.preview_stack.setCurrentWidget(self.preview_area)
        mode = self.preview_zoom.currentText()
        if mode == "Ajustar a ventana":
            available = self.preview_area.viewport().size()
            width = max(160, available.width() - 16)
            height = max(120, available.height() - 16)
            scaled = self.last_image.scaled(
                width, height, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            factor = {"100%": 1, "200%": 2, "400%": 4}.get(mode, 1)
            scaled = self.last_image.scaled(
                self.last_image.width() * factor,
                self.last_image.height() * factor,
                Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setMinimumSize(0, 0)
        self.preview.setPixmap(scaled)
        self.preview.resize(scaled.size())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "preview_stack") and self.preview_stack.currentWidget() is self.preview_area:
            self._fit_preview()

    def cancel_job(self):
        bg.STOP.set()
        upscale.STOP.set()
        alpha.STOP.set()
        timeline.STOP.set()
        self.model_cancel.set()
        self.state.setText("Cancelación solicitada (el archivo original no se modifica)")

    def _complete(self, success: bool, message: str):
        self._enable_actions(True)
        self.cancel.setEnabled(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(100 if success else 0)
        self.state.setText(message)
        self.logs.appendPlainText(("✓ " if success else "! ") + message)
        if success and self.last_output is not None:
            self.audit.setToolTip(str(self.last_output))
        self.refresh_models()

    def closeEvent(self, event):
        active_thumbnails = [job for job in self.thumbnail_workers + self.preview_workers
                             if job.isRunning()]
        if active_thumbnails:
            for loader in active_thumbnails:
                loader.requestInterruption()
            self.timeline_message.setText("Cerrando: finalizando lectura de miniaturas...")
            event.ignore()
            return
        if self.worker is not None and self.worker.isRunning():
            QMessageBox.information(self, "Trabajo activo",
                                    "Pulsa Cancelar y termina el procesamiento antes de cerrar.")
            event.ignore()
        else:
            self._last_playback_frame = None
            self.player.stop()
            self.player.setSource(QUrl())
            bg.preview_sessions.clear()
            super().closeEvent(event)


def main():
    parser = argparse.ArgumentParser(description="MR. KIMBO Video AI Studio — interfaz Qt6")
    parser.add_argument("--smoke-test", action="store_true", help="Probar ventana sin ejecutar IA")
    parser.add_argument("--feature-check", action="store_true", help="Verificar motores y modelo offline empaquetados")
    parser.add_argument("--screenshot", default="", help="Guardar PNG de la interfaz al probar")
    parser.add_argument("--version", action="version", version=STUDIO_VERSION)
    args = parser.parse_args()
    if args.feature_check:
        import onnxruntime as ort
        capabilities = gpu.capabilities()
        if "CUDAExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("Falta proveedor ONNX CUDA en el portable Qt6.")
        if not capabilities["cuda_included"]:
            raise RuntimeError("Falta carpeta cuda_lib del portable Qt6.")
        if not upscale.engine_exe().is_file():
            raise RuntimeError("Falta Real-ESRGAN Vulkan del portable Qt6.")
        upscale.cugan_exe()
        if not mm.is_ready("isnet-anime"):
            raise RuntimeError("Falta modelo anime offline del portable Qt6.")
        bg.load_model("isnet-anime", backend="cpu")
        print("QT6 PORTABLE FEATURES OK: CUDA, Vulkan, isnet-anime offline y CPU fallback.")
        return 0
    application = QApplication(sys.argv[:1])
    application.setStyle("Fusion")
    application.setFont(QFont("Segoe UI", 10))
    application.setStyleSheet(STYLE)
    window = StudioWindow()
    window.show()
    if args.smoke_test:
        application.processEvents()
        assert window.tabs.count() == 4
        assert not window.windowIcon().pixmap(16, 16).isNull()
        assert window.timeline is not None
        assert window.export_trim.text() == "Exportar fragmento"
        assert window.play_button.text() == "▶ Reproducir"
        assert not window.play_button.isEnabled()
        assert window.play_selection.isChecked()
        assert not window.loop_selection.isChecked()
        assert window.loop_selection.isEnabled()
        assert window.player is not None and window.video_sink is not None
        assert window.player.videoSink() is window.playback_view.video_item.videoSink()
        assert window.preview_stack.currentWidget() is window.preview_area
        assert window.bg_model.currentData() == "auto"
        assert window.bg_protect_audio.isChecked()
        assert window.bg_backend.currentText() in gpu.BACKENDS
        assert window.up_model.currentText() in upscale.PRESETS
        assert window.up_method.currentData() == upscale.DEFAULT_MODE
        assert window.up_amount.value() == 80 and window.up_scale.currentData() == 2
        assert window.bg_export.isEnabled() and window.bg_compare.isEnabled() and window.up_export.isEnabled()
        assert window.alpha_export.isEnabled() and window.alpha_preview.isEnabled()
        assert window.alpha_preserve.isChecked()
        assert window.view_mode.count() == 2
        assert window.bg_feather.currentData() == 0
        assert window.bg_dehalo.currentData() == 0
        assert window.bg_temporal.currentData() == 1
        assert not window.bg_experimental_matte.isChecked()
        assert window.bg_spill.currentData() == 0
        assert window.bg_crf.currentData() == 26
        assert window.fade_in.isChecked() and window.fade_out.isChecked()
        assert window.fade_in_type.currentData() == window.fade_out_type.currentData() == "fade"
        assert window.fade_audio.isChecked() and window.fade_duration.value() == 0.6
        assert window.fade_preview_in is not None and window.fade_preview_out is not None
        assert window.preview_zoom.count() == 4
        assert window.ab_surface.count() == 5 and not window.ab_surface.isEnabled()
        assert window.compare_model_b.currentData() == "auto"
        assert window.preset_choice.count() >= 5
        assert window.bg_preview.isVisible() and window.bg_export.isVisible()
        assert window.probe.isVisible()
        assert not window.open_output.isEnabled()
        assert not window.play_export.isEnabled()
        assert window.audit.text()
        if args.screenshot:
            window.tabs.setCurrentIndex(1)  # mostrar Alpha Restoration Premium en la captura
            application.processEvents()
            output = Path(args.screenshot)
            output.parent.mkdir(parents=True, exist_ok=True)
            assert window.grab().save(str(output), "PNG")
        print("QT6 UI SMOKE TEST OK: 4 módulos, controles de alfa y acciones conectadas")
        window.close()
        return 0
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
