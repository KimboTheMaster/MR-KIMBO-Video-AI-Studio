"""Conservative one-way recovery from GPU allocation failures during export."""
import gc


def is_cuda_memory_error(exc):
    message = str(exc).lower()
    gpu = any(token in message for token in ("cuda", "cudnn", "cublas", "gpu"))
    memory = any(token in message for token in (
        "out of memory", "cuda_error_out_of_memory", "cudaerrormemoryallocation",
        "failed to allocate", "alloc_failed", "memory allocation"
    ))
    return gpu and memory


class FrameRecovery:
    def __init__(self, session, backend, cpu_factory, report, stop):
        self.session = session
        self.backend = backend
        self.cpu_factory = cpu_factory
        self.report = report
        self.stop = stop
        self.recovered = False

    def uses_cuda(self):
        inner = getattr(self.session, "inner_session", None)
        return inner is not None and "CUDAExecutionProvider" in inner.get_providers()

    def run(self, process):
        if self.stop.is_set():
            raise InterruptedError("Operación cancelada.")
        try:
            return process(self.session)
        except Exception as exc:
            if (self.recovered or not self.uses_cuda()
                    or not is_cuda_memory_error(exc)):
                raise
            if self.backend == "gpu":
                raise RuntimeError(
                    "Memoria gráfica insuficiente durante el recorte. "
                    "Libera VRAM o vuelve a intentar con Automático (RTX / CPU)."
                ) from exc
            if self.backend != "auto":
                raise
        # Leave the exception scope before dropping the failed session:
        # traceback frames may otherwise retain references to it.
        if self.stop.is_set():
            raise InterruptedError("Operación cancelada.")
        self.session = None
        gc.collect()
        self.report("Memoria CUDA insuficiente: modo automático continúa en CPU. La exportación puede tardar más.")
        self.recovered = True
        self.session = self.cpu_factory()
        if self.stop.is_set():
            raise InterruptedError("Operación cancelada.")
        return process(self.session)
