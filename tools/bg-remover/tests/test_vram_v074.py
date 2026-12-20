import unittest
from unittest.mock import patch, Mock
import studio_vram


class VramTests(unittest.TestCase):
    def test_budget_scales_with_capacity(self):
        self.assertEqual(studio_vram.vram_budget(8192, 6000), (819, 5181))
        self.assertEqual(studio_vram.vram_budget(12288, 9000), (1228, 7772))
        self.assertEqual(studio_vram.vram_budget(8192, 500), (819, 0))

    @patch("studio_vram.shutil.which", return_value="nvidia-smi")
    @patch("studio_vram.subprocess.run")
    def test_query_parses_valid_telemetry(self, run, which):
        run.return_value = Mock(stdout="12288, 9000\n")
        self.assertEqual(studio_vram.query_vram(), (12288, 9000))
        run.return_value = Mock(stdout="N/A, N/A")
        self.assertIsNone(studio_vram.query_vram())
        run.return_value = Mock(stdout="8192, 9000")
        self.assertIsNone(studio_vram.query_vram())

    @patch("studio_vram.shutil.which", return_value="nvidia-smi")
    @patch("studio_vram.subprocess.run", side_effect=OSError("unavailable"))
    def test_query_failure_is_nonfatal(self, run, which):
        self.assertIsNone(studio_vram.query_vram())
