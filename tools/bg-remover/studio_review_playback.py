"""Playback controls for inspecting a WebM export in Qt."""
from pathlib import Path
from tempfile import TemporaryDirectory
import threading

from PySide6.QtCore import QSignalBlocker, Qt, QThread, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout,
)

from studio_review import PLAYBACK_BACKGROUNDS, prepare_playback
from studio_timeline import timecode


class _PlaybackPreparation(QThread):
    def __init__(self, source: Path, output: Path, background: str, parent):
        super().__init__(parent)
        self.source = source
        self.output = output
        self.background = background
        self.stop = threading.Event()
        self.error = None

    def run(self):
        try:
            prepare_playback(self.source, self.output, self.background, self.stop)
        except Exception as exc:
            self.error = str(exc)


class WebMPlaybackDialog(QDialog):
    def __init__(self, source: Path, volume: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Reproducir WebM · {source.name}")
        self.resize(960, 630)
        self.source = source
        self._temporary = TemporaryDirectory(prefix="mr-kimbo-webm-", ignore_cleanup_errors=True)
        self._worker = None
        self._close_result = None
        self._ready = False
        self._resume_position = 0
        self._autoplay = True

        self.video = QVideoWidget(self)
        self.video.setMinimumSize(320, 180)
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(volume / 100)
        self.player.setVideoOutput(self.video)
        self.player.setAudioOutput(self.audio)

        layout = QVBoxLayout(self)
        layout.addWidget(self.video, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        seek_row = QHBoxLayout()
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.setAccessibleName("Posición del WebM")
        self.seek.setRange(0, 0)
        self.seek.valueChanged.connect(self._seek_changed)
        self.seek.sliderReleased.connect(lambda: self.player.setPosition(self.seek.value()))
        seek_row.addWidget(self.seek, 1)
        self.clock = QLabel()
        seek_row.addWidget(self.clock)
        layout.addLayout(seek_row)

        controls = QHBoxLayout()
        self.play = QPushButton("Reproducir")
        self.play.clicked.connect(self._toggle_play)
        controls.addWidget(self.play)
        self.loop = QCheckBox("Bucle")
        self.loop.setChecked(True)
        self.loop.toggled.connect(self._set_loop)
        self._set_loop(True)
        controls.addWidget(self.loop)
        controls.addWidget(QLabel("Fondo"))
        self.background = QComboBox()
        self.background.setAccessibleName("Fondo de revisión")
        self.background.addItems(list(PLAYBACK_BACKGROUNDS))
        self.background.currentTextChanged.connect(self._change_background)
        controls.addWidget(self.background)
        controls.addStretch()
        controls.addWidget(QLabel("Volumen"))
        volume_slider = QSlider(Qt.Orientation.Horizontal)
        volume_slider.setAccessibleName("Volumen de revisión")
        volume_slider.setMaximumWidth(105)
        volume_slider.setRange(0, 100)
        volume_slider.setValue(volume)
        volume_slider.valueChanged.connect(lambda value: self.audio.setVolume(value / 100))
        controls.addWidget(volume_slider)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.reject)
        controls.addWidget(close)
        layout.addLayout(controls)

        self.player.positionChanged.connect(self._sync_position)
        self.player.durationChanged.connect(self._duration_changed)
        self.player.mediaStatusChanged.connect(self._media_status)
        self.player.playbackStateChanged.connect(self._playback_state)
        self.player.errorOccurred.connect(self._media_error)
        self._sync_position(0)
        self._change_background(self.background.currentText())

    def _set_loop(self, enabled: bool):
        mode = QMediaPlayer.Loops.Infinite if enabled else QMediaPlayer.Loops.Once
        self.player.setLoops(mode.value)

    def _change_background(self, background: str):
        if self._ready:
            self._resume_position = self.player.position()
            self._autoplay = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self._ready = False
        self.player.stop()
        self.player.setSource(QUrl())
        self.background.setEnabled(False)
        self.play.setEnabled(False)
        self.seek.setEnabled(False)
        self.status.setText(f"Preparando reproducción sobre fondo {background.lower()}…")
        self.status.show()
        output = Path(self._temporary.name) / f"{background}.mp4"
        if output.is_file():
            self.player.setSource(QUrl.fromLocalFile(str(output)))
            return
        self._worker = _PlaybackPreparation(self.source, output, background, self)
        self._worker.finished.connect(self._prepared)
        self._worker.start()

    def _prepared(self):
        worker, self._worker = self._worker, None
        worker.deleteLater()
        if self._close_result is not None:
            self.done(self._close_result)
        elif worker.error:
            self.status.setText(worker.error)
            self.background.setEnabled(True)
        else:
            self.player.setSource(QUrl.fromLocalFile(str(worker.output)))

    def _media_status(self, state):
        if self._ready or state != QMediaPlayer.MediaStatus.LoadedMedia:
            return
        self._ready = True
        self.play.setEnabled(True)
        self.seek.setEnabled(self.player.isSeekable())
        self.background.setEnabled(True)
        self.status.hide()
        self.player.setPosition(min(self._resume_position, max(0, self.player.duration() - 1)))
        if self._autoplay:
            self.player.play()

    def _media_error(self, error, message):
        if error == QMediaPlayer.Error.NoError:
            return
        self._ready = False
        self.play.setEnabled(False)
        self.seek.setEnabled(False)
        self.background.setEnabled(True)
        self.status.setText(f"No se pudo reproducir el WebM. {message}")
        self.status.show()

    def _toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            if self.player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia:
                self.player.setPosition(0)
            self.player.play()

    def _playback_state(self, state):
        self.play.setText("Pausar" if state == QMediaPlayer.PlaybackState.PlayingState else "Reproducir")

    def _seek_changed(self, value):
        if not self.seek.isSliderDown():
            self.player.setPosition(value)

    def _duration_changed(self, duration):
        with QSignalBlocker(self.seek):
            self.seek.setMaximum(duration)
        self._sync_position(self.player.position())

    def _sync_position(self, position):
        if not self.seek.isSliderDown():
            with QSignalBlocker(self.seek):
                self.seek.setValue(position)
        self.clock.setText(f"{timecode(position / 1000)} / {timecode(self.player.duration() / 1000)}")

    def done(self, result):
        if self._worker is not None:
            self._close_result = result
            self._worker.stop.set()
            self.status.setText("Cancelando preparación…")
            return
        self.player.stop()
        self.player.setSource(QUrl())
        self._temporary.cleanup()
        super().done(result)
