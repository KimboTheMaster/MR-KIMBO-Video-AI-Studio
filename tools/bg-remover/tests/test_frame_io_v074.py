import io
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from studio_cuda_recovery import FrameRecovery
from studio_frame_io import prefetch_cuda_frames, read_rgb_frames, write_rgba


class FrameIOTests(unittest.TestCase):
    def test_read_rgb_frames_preserves_order_and_rejects_truncated_frame(self):
        stream = io.BytesIO(bytes(range(7)))
        check = Mock()
        frames = read_rgb_frames(stream, 2, 1, check)
        first = next(frames)
        np.testing.assert_array_equal(first, [[[0, 1, 2], [3, 4, 5]]])
        self.assertFalse(first.flags.writeable)
        with self.assertRaisesRegex(RuntimeError, "Fotograma incompleto"):
            next(frames)
        self.assertEqual(check.call_count, 4)

    def test_prefetch_reuses_mask_and_returns_to_serial_after_cuda_recovery(self):
        def mask(image):
            return [image.getpixel((0, 0))[0]]

        def cuda_predict(image):
            if image.getpixel((0, 0))[0] == 2:
                raise RuntimeError("CUDA out of memory")
            return mask(image)

        cuda = SimpleNamespace(
            inner_session=SimpleNamespace(get_providers=lambda: ["CUDAExecutionProvider"]),
            predict=Mock(side_effect=cuda_predict),
        )
        cpu = SimpleNamespace(predict=Mock(side_effect=mask))
        factory = Mock(return_value=cpu)
        recovery = FrameRecovery(cuda, "auto", factory, Mock(), threading.Event())
        frames = iter(np.full((2, 2, 3), number, dtype=np.uint8) for number in (1, 2, 3))
        results = list(prefetch_cuda_frames(frames, recovery))

        self.assertEqual([int(rgb[0, 0, 0]) for rgb, _, _ in results], [1, 2, 3])
        self.assertEqual([recovered for _, _, recovered in results], [False, True, True])
        self.assertEqual([adapter.predict(None) if adapter else None
                          for _, adapter, _ in results], [[1], [2], None])
        self.assertEqual(cuda.predict.call_count, 2)
        cpu.predict.assert_called_once()
        factory.assert_called_once()

    def test_contiguous_and_strided_frames_match_bytes(self):
        frame = np.arange(96, dtype=np.uint8).reshape(4, 6, 4)
        for image in (frame, frame[:, ::2, :]):
            output = io.BytesIO()
            write_rgba(output, image)
            self.assertEqual(output.getvalue(), image.tobytes())

    def test_partial_writes(self):
        class ShortWriter(io.BytesIO):
            def write(self, data):
                return super().write(data[:7])
        frame = np.arange(32, dtype=np.uint8).reshape(2, 4, 4)
        output = ShortWriter()
        write_rgba(output, frame)
        self.assertEqual(output.getvalue(), frame.tobytes())

    def test_zero_write_fails(self):
        class Closed:
            def write(self, data):
                return 0
        with self.assertRaises(BrokenPipeError):
            write_rgba(Closed(), np.zeros((2, 2, 4), dtype=np.uint8))
