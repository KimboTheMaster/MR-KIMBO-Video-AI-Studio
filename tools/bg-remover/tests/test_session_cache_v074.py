import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from studio_session_cache import PreviewSessionCache


class PreviewSessionCacheTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "verified.onnx"
        self.path.write_bytes(b"model")
        self.cache = PreviewSessionCache(lambda _: self.path)
        self.addCleanup(self.cache.clear)
        self.gpu = SimpleNamespace(inner_session=SimpleNamespace(get_providers=lambda: ["CUDAExecutionProvider"]))

    @patch("studio_session_cache.query_vram", return_value=(12282, 4096))
    def test_successful_export_reuses_session_with_exclusive_checkout(self, _):
        factory = Mock(return_value=self.gpu)
        report = Mock()
        session, ticket = self.cache.checkout_export("a", "gpu", factory, report)
        self.assertIsNone(self.cache.entry)
        self.cache.finish_export(ticket, session)
        reused, _ = self.cache.checkout_export("a", "gpu", factory, report)
        self.assertIs(reused, session)
        self.assertIsNone(self.cache.entry)
        factory.assert_called_once()
        self.assertIn("reutilizó", report.call_args.args[0])

    @patch("studio_session_cache.query_vram", return_value=(12282, 4096))
    def test_memory_pressure_drops_export_session_before_new_allocation(self, vram):
        session, ticket = self.cache.checkout_export("a", "auto", lambda: self.gpu, Mock())
        vram.return_value = None
        self.cache.finish_export(ticket, session)
        self.assertIsNone(self.cache.entry)
        vram.return_value = (12282, 4096)
        self.cache.finish_export(ticket, session)
        self.assertIsNotNone(self.cache.entry)
        vram.return_value = (12282, 1400)
        replacement = object()
        self.assertIs(self.cache.take("a", "auto", lambda: replacement), replacement)
        self.assertIsNone(self.cache.entry)

    @patch("studio_session_cache.query_vram", return_value=(12282, 4096))
    def test_superseded_or_changed_model_is_not_remembered(self, _):
        session, old_ticket = self.cache.checkout_export("a", "gpu", lambda: self.gpu, Mock())
        _, new_ticket = self.cache.checkout_export("b", "gpu", lambda: self.gpu, Mock())
        self.cache.finish_export(old_ticket, session)
        self.assertIsNone(self.cache.entry)
        self.path.write_bytes(b"updated model")
        self.cache.finish_export(new_ticket, session)
        self.assertIsNone(self.cache.entry)

    def test_reuse_transfer_and_expire(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "model.onnx"
            p.write_bytes(b"model")
            cache = PreviewSessionCache(lambda _: p)
            self.addCleanup(cache._clear)
            factory = Mock(return_value=object())
            with cache.lease("a", "cpu", factory) as first:
                pass
            with cache.lease("a", "cpu", factory) as second:
                self.assertIs(first, second)
            factory.assert_called_once()
            self.assertIs(cache.take("a", "cpu", factory), first)
            self.assertIsNone(cache.entry)
            with cache.lease("a", "cpu", factory):
                pass
            cache._expire(cache.generation)
            self.assertIsNone(cache.entry)

    def test_failure_and_fallback_not_retained(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "model.onnx"
            p.write_bytes(b"model")
            cache = PreviewSessionCache(lambda _: p)
            self.addCleanup(cache._clear)
            session = SimpleNamespace(inner_session=SimpleNamespace(get_providers=lambda: ["CPUExecutionProvider"]))
            with cache.lease("a", "auto", lambda: session):
                pass
            self.assertIsNone(cache.entry)
            with self.assertRaises(RuntimeError):
                with cache.lease("a", "cpu", lambda: session):
                    raise RuntimeError("failed")
            self.assertIsNone(cache.entry)
