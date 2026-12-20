import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from studio_cuda_recovery import FrameRecovery


def gpu():
    return SimpleNamespace(inner_session=SimpleNamespace(get_providers=lambda: ["CUDAExecutionProvider"]))


class RecoveryTests(unittest.TestCase):
    def test_auto_retries_same_frame_once(self):
        cpu = object()
        factory = Mock(return_value=cpu)
        recovery = FrameRecovery(gpu(), "auto", factory, Mock(), threading.Event())
        process = Mock(side_effect=[RuntimeError("CUDA out of memory"), "frame", "next"])
        self.assertEqual(recovery.run(process), "frame")
        self.assertEqual(recovery.run(process), "next")
        factory.assert_called_once()
        self.assertIs(process.call_args_list[1].args[0], cpu)

    def test_explicit_gpu_and_unrelated_error_propagate(self):
        for backend, message in (("gpu", "CUDA out of memory"), ("auto", "invalid input")):
            factory = Mock()
            recovery = FrameRecovery(gpu(), backend, factory, Mock(), threading.Event())
            expected = "Automático" if backend == "gpu" else message
            with self.assertRaisesRegex(RuntimeError, expected):
                recovery.run(Mock(side_effect=RuntimeError(message)))
            factory.assert_not_called()

    def test_cancel_prevents_inference(self):
        stop = threading.Event()
        stop.set()
        process = Mock()
        recovery = FrameRecovery(gpu(), "auto", Mock(), Mock(), stop)
        with self.assertRaises(InterruptedError):
            recovery.run(process)
        process.assert_not_called()
