"""Control del transporte v0.7.1 sin decodificadores, hardware ni archivos externos."""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

try:
    from PySide6.QtCore import QSizeF, QUrl
    from PySide6.QtGui import QImage, QPixmap
    from PySide6.QtWidgets import QApplication
    from PySide6.QtMultimedia import QMediaPlayer, QVideoFrame
    import studio_qt
    import studio_timeline as timeline
except ImportError:
    QApplication = None


class FakePlayer:
    """Transporte observable sin abrir la salida de audio de la CI."""
    def __init__(self):
        self.state = QMediaPlayer.PlaybackState.StoppedState
        self.status = QMediaPlayer.MediaStatus.LoadedMedia
        self.current_source = QUrl()
        self.position = -1
        self.pauses = 0
        self.plays = 0

    def playbackState(self):
        return self.state

    def mediaStatus(self):
        return self.status

    def source(self):
        return self.current_source

    def setSource(self, value):
        self.current_source = value

    def setPosition(self, value):
        self.position = value

    def play(self):
        self.plays += 1
        self.state = QMediaPlayer.PlaybackState.PlayingState

    def pause(self):
        self.pauses += 1
        self.state = QMediaPlayer.PlaybackState.PausedState

    def stop(self):
        self.state = QMediaPlayer.PlaybackState.StoppedState


@unittest.skipUnless(QApplication is not None and
                     os.environ.get("QT_QPA_PLATFORM") == "offscreen",
                     "Solo Qt6 offscreen")
class PlaybackQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.win = studio_qt.StudioWindow()
        self.win.filepath = "video_de_prueba.mp4"
        imgs = [QImage(32, 24, QImage.Format_RGB32) for _ in range(6)]
        self.win.timeline.setup(10., 25., imgs)
        self.win.timeline_ready = True
        self.fake = FakePlayer()
        self.win.player.stop()
        self.win.player = self.fake

    def tearDown(self):
        self.win.close()
        self.app.processEvents()

    def test_controls_disabled_before_video_and_default_to_selection(self):
        self.assertTrue(self.win.play_selection.isChecked())
        self.assertEqual(self.win.play_volume.value(), 70)
        self.assertEqual(self.win.play_button.text(), "▶ Reproducir")

    def test_play_starts_at_in_and_pauses(self):
        self.win.timeline.set_range(2., 5.)
        self.win.timeline.position = 5.
        self.win._toggle_playback()
        self.assertEqual(self.fake.position, 2000)
        self.assertEqual(self.fake.plays, 1)
        self.assertEqual(self.fake.current_source, QUrl.fromLocalFile(self.win.filepath))
        self.win._toggle_playback()
        self.assertEqual(self.fake.pauses, 1)

    def test_play_entire_video_resets_at_end(self):
        self.win.play_selection.setChecked(False)
        self.win.timeline.position = self.win.timeline.duration
        self.win._toggle_playback()
        self.assertEqual(self.fake.position, 0)

    def test_pauses_at_out_and_updates_timecode(self):
        self.win.timeline.set_range(2., 5.)
        self.fake.state = QMediaPlayer.PlaybackState.PlayingState
        self.win._playback_position(5100)
        self.assertEqual(self.fake.pauses, 1)
        self.assertAlmostEqual(self.win.timeline.position, 5.)
        self.assertEqual(self.win.play_clock.text(), timeline.timecode(5.))

    def test_loop_selection_seeks_to_in_without_pausing(self):
        self.win.timeline.set_range(2., 5.)
        self.assertFalse(self.win.loop_selection.isChecked())
        self.win.loop_selection.setChecked(True)
        self.fake.state = QMediaPlayer.PlaybackState.PlayingState
        self.win._playback_position(5100)
        self.assertEqual(self.fake.position, 2000)
        self.assertEqual(self.fake.pauses, 0)
        self.assertAlmostEqual(self.win.timeline.position, 2.)
        self.assertEqual(self.win.play_clock.text(), timeline.timecode(2.))

    def test_loop_disabled_for_full_video(self):
        self.win.loop_selection.setChecked(True)
        self.win.play_selection.setChecked(False)
        self.assertFalse(self.win.loop_selection.isEnabled())
        self.fake.state = QMediaPlayer.PlaybackState.PlayingState
        self.win._playback_position(9900)
        self.assertEqual(self.fake.position, -1)
        self.assertEqual(self.fake.pauses, 0)

    def test_step_one_frame_and_clamp_to_selection(self):
        self.win.timeline.set_range(2., 4.)
        self.win.timeline.position = 2.
        with patch.object(self.win, "_timeline_exact_preview") as preview:
            self.win._step_frame(-1)
            self.assertEqual(self.win.timeline.position, 2.)
            self.win._step_frame(+1)
            self.assertAlmostEqual(self.win.timeline.position, 2.04)
            preview.assert_called()

    def test_play_button_state(self):
        self.win._playback_state_changed(QMediaPlayer.PlaybackState.PlayingState)
        self.assertEqual(self.win.play_button.text(), "⏸ Pausar")
        self.win._playback_state_changed(QMediaPlayer.PlaybackState.PausedState)
        self.assertEqual(self.win.play_button.text(), "▶ Reproducir")

    def test_native_video_retains_the_still_and_respects_zoom_and_fade(self):
        image = QImage(320, 240, QImage.Format_RGB32)
        image.fill(0xffbb2255)
        self.win.last_image = QPixmap.fromImage(image)
        self.win.last_comparison = self.win.last_image
        still_key = self.win.last_image.cacheKey()
        self.win._fit_preview()
        self.fake.state = QMediaPlayer.PlaybackState.PlayingState
        self.win._playback_state_changed(self.fake.state)
        self.win.video_sink.setVideoFrame(QVideoFrame(image))
        self.assertIs(self.win.preview_stack.currentWidget(), self.win.playback_view)
        self.assertEqual(self.win.last_image.cacheKey(), still_key)

        self.win.preview_zoom.setCurrentText("200%")
        item = self.win.playback_view.video_item
        self.assertEqual(item.size(), QSizeF(640, 480))
        self.win._playback_position(300)
        self.assertAlmostEqual(item.opacity(), 0.5)
        self.win._timeline_exact_frame(self.win.filepath, 0.3, image)
        self.assertIs(self.win.preview_stack.currentWidget(), self.win.playback_view)

        self.win._timeline_scrubbed(0.3)
        self.assertIs(self.win.preview_stack.currentWidget(), self.win.preview_area)
        self.assertEqual(self.fake.pauses, 1)

    def test_end_of_media_keeps_the_last_valid_video_frame(self):
        self.win._playback_state_changed(QMediaPlayer.PlaybackState.PlayingState)
        frame = QVideoFrame(QImage(320, 240, QImage.Format_RGB32))
        frame.setStartTime(123456)
        self.win.video_sink.setVideoFrame(frame)
        self.win.video_sink.setVideoFrame(QVideoFrame())
        self.assertFalse(self.win.video_sink.videoFrame().isValid())

        self.fake.status = QMediaPlayer.MediaStatus.EndOfMedia
        self.win._playback_media_status(self.fake.status)
        self.assertEqual(self.win.video_sink.videoFrame().startTime(), 123456)
        self.win.video_sink.setVideoFrame(QVideoFrame())
        self.assertEqual(self.win.video_sink.videoFrame().startTime(), 123456)

    def test_native_playback_clips_to_the_selected_transition(self):
        self.win.fade_in_type.setCurrentIndex(self.win.fade_in_type.findData("wipe_x"))
        self.win.fade_out_type.setCurrentIndex(self.win.fade_out_type.findData("iris"))
        self.fake.state = QMediaPlayer.PlaybackState.PlayingState
        self.win._playback_state_changed(self.fake.state)
        self.win.video_sink.setVideoFrame(QVideoFrame(QImage(320, 240, QImage.Format_RGB32)))
        self.win.preview_zoom.setCurrentText("100%")
        self.win._playback_position(300)
        view = self.win.playback_view
        self.assertEqual(view.clip_item.path().boundingRect().size(), QSizeF(160, 240))
        self.assertEqual(view.video_item.opacity(), 1)
        self.win._playback_position(9700)
        iris = view.clip_item.path().boundingRect()
        self.assertAlmostEqual(iris.width(), 200)
        self.assertAlmostEqual(iris.center().x(), 160)


if __name__ == "__main__":
    unittest.main()
