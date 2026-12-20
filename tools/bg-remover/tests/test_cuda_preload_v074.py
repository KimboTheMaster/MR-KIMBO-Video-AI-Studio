"""CUDA preload lifecycle tests; no physical GPU or model downloads."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import gpu_backend as gpu


class CudaPreloadTests(unittest.TestCase):
    def test_success_is_reused(self):
        runtime = SimpleNamespace(preload_dlls=Mock())
        with tempfile.TemporaryDirectory() as d, patch.object(gpu.mm, "app_dir", return_value=Path(d)), patch.dict(sys.modules, {"onnxruntime": runtime}), patch.object(gpu, "_PRELOADED", set()):
            gpu.preload_cuda(lambda _: None)
            gpu.preload_cuda(lambda _: None)
            runtime.preload_dlls.assert_called_once()

    def test_failure_can_retry(self):
        runtime = SimpleNamespace(preload_dlls=Mock(side_effect=[RuntimeError("temporary"), None]))
        with tempfile.TemporaryDirectory() as d, patch.object(gpu.mm, "app_dir", return_value=Path(d)), patch.dict(sys.modules, {"onnxruntime": runtime}), patch.object(gpu, "_PRELOADED", set()):
            with self.assertRaises(RuntimeError):
                gpu.preload_cuda(lambda _: None)
            gpu.preload_cuda(lambda _: None)
            gpu.preload_cuda(lambda _: None)
            self.assertEqual(runtime.preload_dlls.call_count, 2)
