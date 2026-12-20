"""Pruebas de selección RTX / fallback CPU sin hardware NVIDIA real."""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import gpu_backend as gpu


class FakeSession:
    def __init__(self, providers):
        self.inner_session = SimpleNamespace(
            get_providers=lambda: providers,
            disable_fallback=lambda: None,
        )

    def predict(self, image):
        return [image]


class BackendTests(unittest.TestCase):
    def test_cpu_is_forced_even_if_cuda_available(self):
        ort = SimpleNamespace(get_available_providers=lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"])
        calls = []
        with patch.dict(sys.modules, {"onnxruntime": ort}), patch.object(gpu.mm, "create_session", side_effect=lambda m, providers: (calls.append(providers), FakeSession(providers))[1]):
            s = gpu.create_session("isnet-anime", "cpu", report=lambda _: None)
        self.assertEqual(s.inner_session.get_providers(), ["CPUExecutionProvider"])
        self.assertEqual(calls, [["CPUExecutionProvider"]])

    def test_auto_falls_back_if_cpu_wheel(self):
        ort = SimpleNamespace(get_available_providers=lambda: ["CPUExecutionProvider"])
        with patch.dict(sys.modules, {"onnxruntime": ort}), patch.object(gpu.mm, "create_session", return_value=FakeSession(["CPUExecutionProvider"])) as create:
            gpu.create_session("isnet-anime", "auto", report=lambda _: None)
        create.assert_called_once_with("isnet-anime", providers=["CPUExecutionProvider"])

    def test_auto_falls_back_when_gpu_session_cannot_load(self):
        ort = SimpleNamespace(get_available_providers=lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"])
        calls = []
        def make_session(model, providers):
            calls.append(providers)
            if "CUDAExecutionProvider" in providers:
                raise RuntimeError("Cannot load CUDA DLL")
            return FakeSession(providers)
        with (patch.dict(sys.modules, {"onnxruntime": ort}), patch("studio_vram.query_vram", return_value=None),
              patch.object(gpu, "preload_cuda"), patch.object(gpu.mm, "create_session", side_effect=make_session)):
            s = gpu.create_session("isnet-anime", "gpu", report=lambda _: None)
        self.assertEqual(s.inner_session.get_providers(), ["CPUExecutionProvider"])
        self.assertEqual(len(calls), 2)

    def test_cuda_only_after_real_inference(self):
        ort = SimpleNamespace(get_available_providers=lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"])
        messages = []
        with (patch.dict(sys.modules, {"onnxruntime": ort}), patch("studio_vram.query_vram", return_value=None),
              patch.object(gpu, "preload_cuda"), patch.object(gpu.mm, "create_session", return_value=FakeSession(["CUDAExecutionProvider", "CPUExecutionProvider"]))):
            s = gpu.create_session("isnet-anime", "gpu", report=messages.append)
        self.assertIn("CUDAExecutionProvider", s.inner_session.get_providers())
        self.assertTrue(any("inferencia de prueba completada" in msg for msg in messages))

    def test_low_vram_skips_cuda_at_start_in_both_modes(self):
        active = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        ort = SimpleNamespace(get_available_providers=lambda: active)
        for backend in ("auto", "gpu"):
            messages = []
            with (self.subTest(backend=backend), patch.dict(sys.modules, {"onnxruntime": ort}),
                  patch("studio_vram.query_vram", return_value=(12282, 1000)),
                  patch.object(gpu, "preload_cuda") as preload,
                  patch.object(gpu.mm, "create_session", return_value=FakeSession(active[1:])) as create):
                gpu.create_session("isnet-anime", backend, report=messages.append)
                preload.assert_not_called()
                create.assert_called_once_with("isnet-anime", providers=active[1:])
                self.assertTrue(any("Memoria gráfica libre insuficiente" in msg for msg in messages))

    def test_reduced_cuda_workspace_only_applies_to_birefnet_general(self):
        active = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        ort = SimpleNamespace(get_available_providers=lambda: active)
        for model, backend, expected in (
            ("birefnet-general", "auto", [(active[0], {"cudnn_conv_use_max_workspace": "0"}), active[1]]),
            ("birefnet-general-lite", "gpu", active),
            ("isnet-anime", "gpu", active),
            ("birefnet-general", "cpu", [active[1]]),
        ):
            with (self.subTest(model=model, backend=backend),
                  patch.dict(sys.modules, {"onnxruntime": ort}),
                  patch("studio_vram.query_vram", return_value=None),
                  patch.object(gpu, "preload_cuda"),
                  patch.object(gpu.mm, "create_session", return_value=FakeSession(active)) as create):
                gpu.create_session(model, backend, report=lambda _: None)
                create.assert_called_once_with(model, providers=expected)

    def test_birefnet_general_caps_onnx_memory_on_12_gib_windows_gpus(self):
        for platform, total, limited in (("win32", 12282, True), ("win32", 16384, False),
                                         ("win32", 24576, False), ("linux", 12282, False)):
            with self.subTest(platform=platform, total=total):
                active = ["CUDAExecutionProvider", "CPUExecutionProvider"]
                ort = SimpleNamespace(get_available_providers=lambda: active)
                expected = {"cudnn_conv_use_max_workspace": "0"}
                if limited:
                    expected["gpu_mem_limit"] = str(10 * 1024**3)
                with (patch.dict(sys.modules, {"onnxruntime": ort}),
                      patch.object(gpu.sys, "platform", platform),
                      patch("studio_vram.query_vram", return_value=(total, total - 1024)),
                      patch.object(gpu, "preload_cuda"),
                      patch.object(gpu.mm, "create_session", return_value=FakeSession(active)) as create):
                    gpu.create_session("birefnet-general", "auto", report=lambda _: None)
                create.assert_called_once_with("birefnet-general", providers=[(active[0], expected), active[1]])

    def test_birefnet_general_tiles_interpolation_with_the_available_8_gib_budget(self):
        active = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        ort = SimpleNamespace(get_available_providers=lambda: active)
        settings = {"cudnn_conv_use_max_workspace": "0", "gpu_mem_limit": str(6319 * 1024**2)}
        for backend in ("auto", "gpu"):
            messages = []
            with (self.subTest(backend=backend), patch.dict(sys.modules, {"onnxruntime": ort}),
                  patch.object(gpu.sys, "platform", "win32"),
                  patch("studio_vram.query_vram", return_value=(8192, 7138)),
                  patch.object(gpu, "preload_cuda"),
                  patch.object(gpu.mm, "create_session", return_value=FakeSession(active)) as create):
                gpu.create_session("birefnet-general", backend, report=messages.append)
            create.assert_called_once_with("birefnet-general", providers=[(active[0], settings), active[1]],
                                           tiled_birefnet=True)
            self.assertTrue(any("interpolación por bloques" in text and "6319 MiB" in text for text in messages))

    def test_tiled_birefnet_failure_retries_original_model_with_cuda(self):
        active = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        ort = SimpleNamespace(get_available_providers=lambda: active)
        session = FakeSession(active)
        messages = []
        with (patch.dict(sys.modules, {"onnxruntime": ort}), patch.object(gpu.sys, "platform", "win32"),
              patch("studio_vram.query_vram", return_value=(8192, 7138)), patch.object(gpu, "preload_cuda"),
              patch.object(gpu.mm, "create_session", side_effect=[ValueError("no se pudo preparar ONNX"), session]) as create):
            result = gpu.create_session("birefnet-general", "auto", report=messages.append)
        self.assertIs(result, session)
        self.assertTrue(create.call_args_list[0].kwargs["tiled_birefnet"])
        self.assertEqual(create.call_args.kwargs, {"providers": [(active[0], {"cudnn_conv_use_max_workspace": "0"}), active[1]]})
        self.assertTrue(any("Reintentando con la configuración CUDA original" in text for text in messages))

    def test_capped_cuda_allocation_failure_retries_cuda_before_cpu(self):
        active = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        ort = SimpleNamespace(get_available_providers=lambda: active)
        session = FakeSession(active)
        messages = []
        with (patch.dict(sys.modules, {"onnxruntime": ort}),
              patch.object(gpu.sys, "platform", "win32"),
              patch("studio_vram.query_vram", return_value=(12282, 11000)),
              patch.object(gpu, "preload_cuda"),
              patch.object(gpu.mm, "create_session", side_effect=[RuntimeError("CUDA out of memory"), session]) as create):
            result = gpu.create_session("birefnet-general", "gpu", report=messages.append)

        self.assertIs(result, session)
        self.assertEqual(create.call_count, 2)
        first, retry = (call.kwargs["providers"] for call in create.call_args_list)
        self.assertEqual(first[0][1]["gpu_mem_limit"], str(10 * 1024**3))
        self.assertEqual(retry, [(active[0], {"cudnn_conv_use_max_workspace": "0"}), active[1]])
        self.assertTrue(any("Reintentando" in text for text in messages))

    def test_invalid_backend_fails(self):
        with self.assertRaises(ValueError):
            gpu.create_session("isnet-anime", "super-gpu", report=lambda _: None)


if __name__ == "__main__":
    unittest.main()
