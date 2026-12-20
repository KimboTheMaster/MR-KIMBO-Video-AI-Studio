import unittest
from unittest.mock import patch, Mock
from studio_webm_gate import verify_tail


class WebmGateTests(unittest.TestCase):
    @patch("studio_webm_gate.capture")
    def test_tail_decode_uses_expected_timestamp(self, run):
        run.return_value = Mock(returncode=0, stdout=bytes(64), stderr=b"")
        verify_tail("ffmpeg", "test.webm", 4, 4, 300, 30)
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("-ss") + 1], "9.850000")
        self.assertIn("libvpx-vp9", args)

    @patch("studio_webm_gate.capture")
    def test_missing_tail_rejected(self, run):
        run.return_value = Mock(returncode=0, stdout=b"", stderr=b"")
        with self.assertRaises(RuntimeError):
            verify_tail("ffmpeg", "test.webm", 4, 4, 300, 30)

    @patch("studio_webm_gate.capture")
    def test_short_clip_starts_at_zero(self, run):
        run.return_value = Mock(returncode=0, stdout=bytes(64), stderr=b"")
        verify_tail("ffmpeg", "test.webm", 4, 4, 1, 60)
        self.assertIn("0.000000", run.call_args.args[0])
