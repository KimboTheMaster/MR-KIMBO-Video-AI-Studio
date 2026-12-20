"""Single idle inference session, with expiry and exclusive checkout."""
from contextlib import contextmanager
import threading

from studio_vram import query_vram, vram_budget


def _has_export_headroom():
    info = query_vram()
    return info is not None and vram_budget(*info)[1] >= 512


def _uses_cuda(session):
    inner = getattr(session, "inner_session", None)
    return inner is not None and "CUDAExecutionProvider" in inner.get_providers()


class PreviewSessionCache:
    def __init__(self, ready_path, ttl=30):
        self.ready_path = ready_path
        self.ttl = ttl
        self.lock = threading.RLock()
        self.entry = None
        self.timer = None
        self.generation = 0

    def _key(self, model, backend):
        try:
            path = self.ready_path(model)
            if path is None:
                return None
            stat = path.stat()
            return model, backend, str(path.resolve()), stat.st_size, stat.st_mtime_ns
        except OSError:
            return None

    def _clear(self):
        self.generation += 1
        if self.timer is not None:
            self.timer.cancel()
        self.timer = None
        self.entry = None

    def _expire(self, generation):
        with self.lock:
            if generation == self.generation:
                self._clear()

    def clear(self):
        with self.lock:
            self._clear()

    def _remember(self, key, session, from_export=False):
        self.entry = (key, session, from_export)
        self.timer = threading.Timer(self.ttl, self._expire, args=(self.generation,))
        self.timer.daemon = True
        self.timer.start()

    def _take(self, key, factory, report=None):
        session, from_export = None, False
        if key is not None and self.entry is not None and self.entry[0] == key:
            _, session, from_export = self.entry
        self._clear()
        if from_export and not _has_export_headroom():
            session = None
        if from_export and session is not None and report is not None:
            report("CUDA: se reutilizó la sesión de la exportación anterior.")
        return session if session is not None else factory()

    def take(self, model, backend, factory):
        """Transfer ownership to export; no idle reference remains."""
        with self.lock:
            return self._take(self._key(model, backend), factory)

    def checkout_export(self, model, backend, factory, report):
        with self.lock:
            key = self._key(model, backend)
            session = self._take(key, factory, report)
            return session, (key, self.generation)

    def finish_export(self, ticket, session):
        """Retain a successful CUDA export only while its checkout is current."""
        key, generation = ticket
        with self.lock:
            if (key is not None and generation == self.generation
                    and key == self._key(*key[:2]) and _uses_cuda(session)
                    and _has_export_headroom()):
                self._remember(key, session, from_export=True)

    @contextmanager
    def lease(self, model, backend, factory):
        with self.lock:
            key = self._key(model, backend)
            session = self._take(key, factory)
            yield session
            # Only successful previews of unchanged files are cached.
            # Do not retain a CPU fallback for a GPU/auto request.
            if key is not None and key == self._key(model, backend) and (backend == "cpu" or _uses_cuda(session)):
                self._remember(key, session)
