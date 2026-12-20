"""Decode RGB frames, optionally look ahead on CUDA, and write RGBA frames."""
from concurrent.futures import ThreadPoolExecutor

import numpy as np


def read_rgb_frames(stream, width, height, check):
    frame_bytes = width * height * 3
    while True:
        check()
        block = stream.read(frame_bytes)
        check()
        if not block:
            return
        if len(block) != frame_bytes:
            raise RuntimeError("Fotograma incompleto en la decodificación.")
        yield np.frombuffer(block, dtype=np.uint8).reshape((height, width, 3))


class _PredictedMasks:
    """Adapter that lets rembg compose an already inferred mask as usual."""

    def __init__(self, masks):
        self.masks = masks

    def predict(self, image, *args, **kwargs):
        return self.masks


def prefetch_cuda_frames(frames, recovery):
    """Keep at most one inference ahead of the ordered CPU refinement."""
    from PIL import Image

    def predict(rgb):
        image = Image.fromarray(rgb, "RGB")
        masks = recovery.run(lambda session: session.predict(image))
        return _PredictedMasks(masks), recovery.recovered

    frame = next(frames, None)
    if frame is None:
        return
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="cuda-cutout") as worker:
        pending = worker.submit(predict, frame)
        try:
            while pending is not None:
                predicted, recovered = pending.result()
                if recovered:
                    yield frame, predicted, True
                    yield from ((rgb, None, True) for rgb in frames)
                    return
                following = next(frames, None)
                pending = worker.submit(predict, following) if following is not None else None
                yield frame, predicted, False
                frame = following
        finally:
            if pending is not None:
                pending.cancel()


def write_rgba(stream, rgba):
    frame = np.ascontiguousarray(rgba)
    data = memoryview(frame).cast("B")
    while len(data):
        written = stream.write(data)
        if written is None or written <= 0 or written > len(data):
            raise BrokenPipeError("Incomplete RGBA frame write")
        data = data[written:]
