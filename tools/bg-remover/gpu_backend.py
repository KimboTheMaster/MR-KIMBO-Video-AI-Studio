# -*- coding: utf-8 -*-
"""Selección segura de CPU / NVIDIA CUDA para inferencia ONNX. Sin descargas.
La exportación VP9 alfa la sigue haciendo FFmpeg/libvpx en CPU.
"""
from __future__ import annotations

import gc
import os
import sys
import time
import threading

import model_manager as mm

_PRELOAD_LOCK = threading.RLock()
_PRELOADED = set()
_DLL_HANDLES = []  # Mantener vivos los handles de AddDllDirectory en Windows.

BACKENDS = {
    "Automático (RTX / CPU)": "auto",
    "NVIDIA RTX (CUDA)": "gpu",
    "CPU (compatible)": "cpu",
}
BACKEND_NAMES = {v: k for k, v in BACKENDS.items()}


def preload_cuda(report=print):
    """Intenta cargar cuDNN 9 + CUDA 12 empaquetados junto al EXE, sin instalarlos."""
    import onnxruntime as ort

    folder = mm.app_dir() / "cuda_lib"
    bundled = folder.is_dir()
    key = (id(ort), str(folder.resolve()) if bundled else None)
    with _PRELOAD_LOCK:
        if key in _PRELOADED:
            return
        if bundled:
            report("Preparando CUDA/cuDNN integrados: " + str(folder))
            if not hasattr(ort, "preload_dlls"):
                raise RuntimeError("Esta versión de ONNX Runtime no soporta precarga de DLL.")
            if sys.platform == "win32":
                # Register each directory once, even if preload fails and is retried.
                directory = str(folder.resolve())
                if not any(p == directory for p, _ in _DLL_HANDLES):
                    handle = os.add_dll_directory(directory)
                    _DLL_HANDLES.append((directory, handle))
                paths = os.environ.get("PATH", "").split(os.pathsep)
                if directory not in paths:
                    os.environ["PATH"] = directory + os.pathsep + os.environ.get("PATH", "")
            ort.preload_dlls(cuda=True, cudnn=True, msvc=True, directory=str(folder))
        elif hasattr(ort, "preload_dlls"):
            report("Buscando dependencias CUDA/cuDNN existentes en el sistema...")
            ort.preload_dlls(cuda=True, cudnn=True, msvc=True)
        else:
            return
        # Failed preload is never cached; subsequent jobs can retry.
        _PRELOADED.add(key)


def _probe_cuda_session(model, options, *, tiled_birefnet=False):
    provider = ("CUDAExecutionProvider", options) if options else "CUDAExecutionProvider"
    session_options = {"tiled_birefnet": True} if tiled_birefnet else {}
    session = mm.create_session(model, providers=[provider, "CPUExecutionProvider"], **session_options)
    if "CUDAExecutionProvider" not in session.inner_session.get_providers():
        raise RuntimeError("CUDA figuraba como disponible, pero la sesión no pudo activarlo.")
    # Keep ONNX Runtime from silently switching to CPU during a failed Run.
    if hasattr(session.inner_session, "disable_fallback"):
        session.inner_session.disable_fallback()
    from PIL import Image
    started = time.monotonic()
    masks = session.predict(Image.new("RGB", (64, 64), (90, 130, 110)))
    if not masks:
        raise RuntimeError("No se recibió ninguna máscara en el test CUDA")
    return session, (time.monotonic() - started) * 1000


def create_session(model: str, backend: str = "auto", report=print):
    """Intenta CUDA real mediante inferencia de prueba. Si falla vuelve a CPU.

    Nunca confundir presencia de shim CUDA con que una GPU haya ejecutado el modelo.
    """
    if backend not in ("auto", "gpu", "cpu"):
        raise ValueError("Modo de procesamiento no válido.")
    import onnxruntime as ort

    def cpu(reason=None):
        if reason:
            report("CUDA no utilizable: " + str(reason).splitlines()[0][:380])
        report("Modo de procesamiento: CPUExecutionProvider")
        return mm.create_session(model, providers=["CPUExecutionProvider"])

    if backend == "cpu":
        return cpu()

    if "CUDAExecutionProvider" not in ort.get_available_providers():
        return cpu("Esta edición de ONNX Runtime no tiene proveedor CUDA.")

    from studio_vram import query_vram, vram_budget
    info = query_vram()
    if info is not None:
        total, free = info
        reserve, budget = vram_budget(total, free)
        report(f"Smart VRAM: {free} / {total} MiB libres; reserva objetivo {reserve} MiB.")
        if budget < 512:
            return cpu("Memoria gráfica libre insuficiente para iniciar CUDA con margen.")
    try:
        preload_cuda(report)
        options = {}
        tiled_birefnet = False
        if model == "birefnet-general":
            # Bound cuDNN convolution workspace for the full 1024 px model.
            options["cudnn_conv_use_max_workspace"] = "0"
            if sys.platform == "win32" and info is not None:
                if total <= 8 * 1024:
                    tiled_birefnet = True
                    options["gpu_mem_limit"] = str(budget * 1024**2)
                elif 12_000 <= total <= 12 * 1024:
                    # Leave headroom outside the ONNX allocator on 12 GiB Windows GPUs.
                    options["gpu_mem_limit"] = str(10 * 1024**3)
        retry_reason = None
        try:
            session, elapsed_ms = _probe_cuda_session(model, options, tiled_birefnet=tiled_birefnet)
        except Exception as exc:
            from studio_cuda_recovery import is_cuda_memory_error
            if tiled_birefnet:
                retry_reason = "BiRefNet por bloques no pudo iniciar CUDA: " + str(exc).partition("\n")[0][:240]
            elif "gpu_mem_limit" in options and (
                is_cuda_memory_error(exc) or "failed to allocate memory for requested buffer" in str(exc).lower()
            ):
                retry_reason = "El asignador CUDA superó el límite de 10 GiB."
            else:
                raise
        if retry_reason:
            # Release the failed probe and its traceback before retrying CUDA.
            gc.collect()
            report(retry_reason + " Reintentando con la configuración CUDA original.")
            options = {key: value for key, value in options.items() if key != "gpu_mem_limit"}
            session, elapsed_ms = _probe_cuda_session(model, options)
            tiled_birefnet = False
        report(f"RTX habilitada: inferencia de prueba completada con CUDA activo ({elapsed_ms:.0f} ms).")
        if model == "birefnet-general":
            report("BiRefNet General usa un espacio de trabajo cuDNN reducido.")
        if tiled_birefnet:
            report(f"BiRefNet General usa interpolación por bloques y una reserva ONNX de {budget} MiB.")
        elif "gpu_mem_limit" in options:
            report("Asignador CUDA limitado a 10 GiB para BiRefNet General.")
        return session
    except Exception as exc:
        return cpu(exc)


def capabilities():
    """Diagnóstico sin prometer uso real de GPU hasta haber ejecutado inferencia."""
    import onnxruntime as ort
    folder = mm.app_dir() / "cuda_lib"
    dlls = list(folder.glob("*.dll")) if folder.is_dir() else []
    return {
        "onnxruntime": ort.__version__,
        "providers": ort.get_available_providers(),
        "bundled_cuda_dlls": len(dlls),
        "cuda_included": folder.is_dir() and len(dlls) > 0,
    }
