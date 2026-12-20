import unittest
from unittest.mock import patch
from pathlib import Path
import model_manager as mm


class HighPrecisionModelTests(unittest.TestCase):
    def test_official_metadata(self):
        m = mm.MODELS["birefnet-general"]
        self.assertEqual(m["checksum"], "7a35a0141cbbc80de11d9c9a28f52697")
        self.assertEqual(m["url"], mm.RELEASE + "BiRefNet-general-epoch_244.onnx")
        self.assertEqual(mm.model_filename("birefnet-general"), "birefnet-general.onnx")

    def test_optional_model_path(self):
        self.assertEqual(mm.file_in_home(Path("cache"), "birefnet-general"),
                         Path("cache/models/birefnet-general/birefnet-general.onnx"))

    def test_missing_model_does_not_start_session(self):
        with patch.object(mm, "ready_path", return_value=None):
            with self.assertRaises(FileNotFoundError):
                mm.select_home("birefnet-general")
